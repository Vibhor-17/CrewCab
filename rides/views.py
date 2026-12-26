from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from datetime import datetime
from functools import wraps
import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.db.models import (Count,F,IntegerField, OuterRef, Prefetch, Q, Subquery, Sum, Value,)
from django.db.models.deletion import ProtectedError
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import Cab, Destination, RideRequest, StudentProfile, TimeSlot, Trip


COORDINATOR_GROUP = "Coordinator"
MONEY_PLACES = Decimal("0.01")



# shared helpers



def _render(request, template_name, context=None):
    #I use this helper to pass the role flag to the templates (so the navigation can change based on the logged-in user)
    page_context = {"is_coordinator": _is_coordinator(request.user)} if request.user.is_authenticated else {}
    if context:
        page_context.update(context)
    return render(request, template_name, page_context)


def _is_coordinator(user):
    #A user is a coordinator only if they belong to the Coordinator group (I am not checking usernames here). (these coordinator i edit form the admin)
    return user.is_authenticated and user.groups.filter(name=COORDINATOR_GROUP).exists()


def _admission_year_from_email(email):
    #The BITS email format starts with a letter followed by the batch year (so I extract the year from the beginning of the address).
    match = re.match(r"^[a-z](20\d{2})", (email or "").strip().lower())
    return int(match.group(1)) if match else None


def _get_student_profile(user):
    profile = StudentProfile.objects.filter(user=user).first()
    if profile:
        return profile, None

    admission_year = _admission_year_from_email(user.email)
    if admission_year is None:
        return None, (
            "Your admission year could not be read from your BITS email. "
            "Please contact a coordinator before requesting a ride."
        )

    profile, _ = StudentProfile.objects.get_or_create(
        user=user,
        defaults={"admission_year": admission_year},
    )
    return profile, None


def student_required(view_func):
    """I use this decorator on student pages (being logged in is not enough; the student must also have their phone and hostel details filled in)."""

    @login_required(login_url="login")
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        if _is_coordinator(request.user):
            return redirect("coordinator_dashboard")

        profile, error = _get_student_profile(request.user)
        if profile is None:
            messages.error(request, error)
            return redirect("profile_setup")

        if not profile.phone.strip() or not profile.hostel.strip():
            messages.info(request, "Complete your phone number and hostel before requesting a ride.")
            return redirect("profile_setup")

        request.student_profile = profile
        return view_func(request, *args, **kwargs)

    return wrapped


def coordinator_required(view_func):
    """This decorator is for coordinator pages (being logged in is not enough; the user must also be in the Coordinator group)."""

    @login_required(login_url="login")
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        if not _is_coordinator(request.user):
            raise PermissionDenied("This page is available to CrewCab coordinators only.")
        return view_func(request, *args, **kwargs)

    return wrapped


def _parse_trip_fields(post_data):
    """I have kept these checks in one place because both the student request form and the cab form use the same destination, date and time-slot fields."""
    errors = {}
    destination = None
    time_slot = None
    trip_date = None

    try:
        destination = Destination.objects.get(pk=post_data.get("destination"))
    except (Destination.DoesNotExist, TypeError, ValueError):
        errors["destination"] = "Choose a valid served destination."

    try:
        time_slot = TimeSlot.objects.get(pk=post_data.get("time_slot"))
    except (TimeSlot.DoesNotExist, TypeError, ValueError):
        errors["time_slot"] = "Choose a valid time slot."

    raw_date = (post_data.get("date") or "").strip()
    try:
        trip_date = datetime.strptime(raw_date, "%Y-%m-%d").date()
        if trip_date < timezone.localdate():
            errors["date"] = "Travel date cannot be in the past."
    except (TypeError, ValueError):
        errors["date"] = "Enter a valid travel date."

    return destination, trip_date, time_slot, errors


def _trip_form_context(destinations, slots, values=None, errors=None, page_title="New ride request"):
    values = values or {}
    return {
        "destinations": destinations,
        "time_slots": slots,
        "destination_id": str(values.get("destination", "")),
        "date_value": values.get("date", ""),
        "time_slot_id": str(values.get("time_slot", "")),
        "field_errors": errors or {},
        "page_title": page_title,
        "minimum_date": timezone.localdate().isoformat(),
    }


def _waiting_queue(trip_id, lock=False):
    queryset = RideRequest.objects.filter(
        trip_id=trip_id,
        status=RideRequest.Status.WAITING,
    ).select_related("student__user", "trip__destination", "trip__time_slot")

    if lock:
        queryset = queryset.select_for_update()

    # I sort admission_year in ascending order (the earlier batch gets priority).
    # updated_at comes next because editing a waiting request changes its place in the queue.
    # pk is the final tie-breaker (so requests with the same year and timestamp still have a fixed order).
    return queryset.order_by("student__admission_year", "updated_at", "pk")


def _my_requests_with_queue_positions(profile):
    """I use two subqueries to get the total waiting count and how many requests are ahead (the database returns these with the request list)."""
    waiting_on_same_trip = RideRequest.objects.filter(
        trip_id=OuterRef("trip_id"),
        status=RideRequest.Status.WAITING,
    ).order_by()

    queue_size = (
        waiting_on_same_trip.values("trip_id")
        .annotate(total=Count("pk"))
        .values("total")[:1]
    )

    ahead_of_request = waiting_on_same_trip.filter(
        Q(student__admission_year__lt=OuterRef("student__admission_year"))
        | Q(
            student__admission_year=OuterRef("student__admission_year"),
            updated_at__lt=OuterRef("updated_at"),
        )
        | Q(
            student__admission_year=OuterRef("student__admission_year"),
            updated_at=OuterRef("updated_at"),
            pk__lt=OuterRef("pk"),
        )
    ).values("trip_id").annotate(total=Count("pk")).values("total")[:1]

    return (
        RideRequest.objects.filter(student=profile)
        .select_related("trip__destination", "trip__time_slot", "cab")
        .annotate(
            queue_ahead=Coalesce(
                Subquery(ahead_of_request, output_field=IntegerField()),
                Value(0),
            ),
            queue_total=Coalesce(
                Subquery(queue_size, output_field=IntegerField()),
                Value(0),
            ),
        )
        .order_by("-submitted_at", "-pk")
    )


def _phone_is_valid(phone):
    digits = re.sub(r"\D", "", phone or "")
    return 10 <= len(digits) <= 15 and len(phone or "") <= 15 and bool(re.fullmatch(r"[+0-9()\-\s]+", phone or ""))


def _parse_money(value):
    try:
        amount = Decimal(value)
        if not amount.is_finite() or amount < 0:
            return None
        amount = amount.quantize(MONEY_PLACES)
    except (InvalidOperation, TypeError, ValueError):
        return None
    if amount > Decimal("99999999.99"):
        return None
    return amount


def _fare_shares(total_fare, passenger_count):
    """I split the fare into paise first, then distribute any remaining paise one by one (so all the shares add up to the exact total fare)."""
    total_paise = int((total_fare * 100).quantize(Decimal("1")))
    base_paise, remainder = divmod(total_paise, passenger_count)
    return [
        (Decimal(base_paise + (1 if index < remainder else 0)) / Decimal("100")).quantize(MONEY_PLACES)
        for index in range(passenger_count)
    ]


def _send_dispatch_emails(email_payloads):
    for payload in email_payloads:
        try:
            send_mail(
                subject=payload["subject"],
                message=payload["message"],
                from_email=None,
                recipient_list=[payload["recipient"]],
                fail_silently=True,
            )
        except Exception:
            # If an email fails, I do not want that to undo the dispatch (the cab and passenger assignments have already been saved).
            continue


# ---------------------------------------------------------------------------
# Authentication, profile setup, and student pages
# ---------------------------------------------------------------------------


def login_view(request):
    if request.user.is_authenticated:
        return redirect("home")
    return _render(request, "rides/login.html", {"next_url": request.GET.get("next", "")})


def home(request):
    if not request.user.is_authenticated:
        return redirect("login")
    if _is_coordinator(request.user):
        return redirect("coordinator_dashboard")

    profile, error = _get_student_profile(request.user)
    if profile is None:
        messages.error(request, error)
        return redirect("profile_setup")
    if not profile.phone.strip() or not profile.hostel.strip():
        return redirect("profile_setup")
    return redirect("trip_board")


@login_required(login_url="login")
def profile_setup(request):
    if _is_coordinator(request.user):
        return redirect("coordinator_dashboard")

    profile, profile_error = _get_student_profile(request.user)
    if profile is None:
        return _render(request, "rides/profile_setup.html", {"profile_error": profile_error})

    errors = {}
    phone_value = profile.phone
    hostel_value = profile.hostel

    if request.method == "POST":
        phone_value = (request.POST.get("phone") or "").strip()
        hostel_value = (request.POST.get("hostel") or "").strip()

        if not _phone_is_valid(phone_value):
            errors["phone"] = "Enter a valid phone number (10–15 digits)."
        if not hostel_value:
            errors["hostel"] = "Enter your hostel."
        elif len(hostel_value) > 50:
            errors["hostel"] = "Hostel name must be 50 characters or fewer."

        if not errors:
            profile.phone = phone_value
            profile.hostel = hostel_value
            profile.save(update_fields=["phone", "hostel"])
            messages.success(request, "Your student profile has been saved.")
            return redirect("trip_board")

    return _render(
        request,
        "rides/profile_setup.html",
        {
            "profile": profile,
            "profile_error": profile_error,
            "phone_value": phone_value,
            "hostel_value": hostel_value,
            "field_errors": errors,
        },
    )


@student_required
def trip_board(request):
    cab_queryset = (
        Cab.objects.annotate(
            assigned_count=Count(
                "ride_requests",
                filter=Q(ride_requests__status=RideRequest.Status.ASSIGNED),
                distinct=True,
            )
        )
        .annotate(free_seats=F("capacity") - F("assigned_count"))
        .order_by("id")
    )

    trips = (
        Trip.objects.filter(date__gte=timezone.localdate())
        .select_related("destination", "time_slot")
        .annotate(
            waiting_count=Count(
                "requests",
                filter=Q(requests__status=RideRequest.Status.WAITING),
                distinct=True,
            )
        )
        .prefetch_related(Prefetch("cabs", queryset=cab_queryset, to_attr="board_cabs"))
        .order_by("date", "time_slot__name", "destination__name")
    )

    return _render(request, "rides/trip_board.html", {"trips": trips})


@student_required
def new_request(request):
    destinations = Destination.objects.order_by("name")
    slots = TimeSlot.objects.order_by("id")
    errors = {}
    values = {}

    if request.method == "POST":
        values = {
            "destination": request.POST.get("destination", ""),
            "date": request.POST.get("date", ""),
            "time_slot": request.POST.get("time_slot", ""),
        }
        destination, trip_date, time_slot, errors = _parse_trip_fields(request.POST)

        if not errors:
            try:
                with transaction.atomic():
                    trip, _ = Trip.objects.get_or_create(
                        destination=destination,
                        date=trip_date,
                        time_slot=time_slot,
                    )
                    RideRequest.objects.create(student=request.student_profile, trip=trip)
            except IntegrityError:
                messages.error(request, "You already have a waiting request for this trip.")
                return redirect("my_requests")

            messages.success(request, "Your ride request has been added to the queue.")
            return redirect("my_requests")

    context = _trip_form_context(destinations, slots, values, errors, "Request a ride")
    return _render(request, "rides/request_form.html", context)


@student_required
def my_requests(request):
    requests = _my_requests_with_queue_positions(request.student_profile)
    return _render(request, "rides/my_requests.html", {"ride_requests": requests})


@student_required
def edit_request(request, request_id):
    ride_request = get_object_or_404(
        RideRequest.objects.select_related("trip__destination", "trip__time_slot"),
        pk=request_id,
        student=request.student_profile,
    )
    if ride_request.status != RideRequest.Status.WAITING:
        messages.error(request, "Only waiting requests can be edited.")
        return redirect("my_requests")

    destinations = Destination.objects.order_by("name")
    slots = TimeSlot.objects.order_by("id")
    values = {
        "destination": ride_request.trip.destination_id,
        "date": ride_request.trip.date.isoformat(),
        "time_slot": ride_request.trip.time_slot_id,
    }
    errors = {}

    if request.method == "POST":
        values = {
            "destination": request.POST.get("destination", ""),
            "date": request.POST.get("date", ""),
            "time_slot": request.POST.get("time_slot", ""),
        }
        destination, trip_date, time_slot, errors = _parse_trip_fields(request.POST)

        if not errors:
            try:
                with transaction.atomic():
                    # I lock the Trip first and then the RideRequest (same order as dispatch, so both operations follow the same locking sequence).
                    current_trip_id = RideRequest.objects.values_list("trip_id", flat=True).get(
                        pk=request_id,
                        student=request.student_profile,
                    )
                    Trip.objects.select_for_update().get(pk=current_trip_id)
                    locked_request = RideRequest.objects.select_for_update().get(
                        pk=request_id,
                        student=request.student_profile,
                    )
                    if locked_request.status != RideRequest.Status.WAITING:
                        outcome = "already_processed"
                    else:
                        trip, _ = Trip.objects.get_or_create(
                            destination=destination,
                            date=trip_date,
                            time_slot=time_slot,
                        )
                        locked_request.trip = trip
                        locked_request.save(update_fields=["trip", "updated_at"])
                        outcome = "updated"
            except IntegrityError:
                errors["destination"] = "You already have a waiting request for that trip."
            else:
                if outcome == "updated":
                    messages.success(request, "Your waiting request has been updated.")
                else:
                    messages.error(request, "This request was already assigned or cancelled and can no longer be edited.")
                return redirect("my_requests")

    context = _trip_form_context(destinations, slots, values, errors, "Edit waiting request")
    context["ride_request"] = ride_request
    return _render(request, "rides/request_form.html", context)


@student_required
@require_POST
def cancel_request(request, request_id):
    outcome = "not_waiting"
    request_reference = get_object_or_404(
        RideRequest.objects.filter(student=request.student_profile),
        pk=request_id,
    )
    with transaction.atomic():
        # I lock the Trip here as well (so cancellation and dispatch for the same trip have to take turns).
        Trip.objects.select_for_update().get(pk=request_reference.trip_id)
        ride_request = get_object_or_404(
            RideRequest.objects.select_for_update(),
            pk=request_id,
            student=request.student_profile,
        )
        if ride_request.status == RideRequest.Status.WAITING:
            ride_request.status = RideRequest.Status.CANCELLED
            ride_request.save(update_fields=["status", "updated_at"])
            outcome = "cancelled"

    if outcome == "cancelled":
        messages.success(request, "Your waiting request has been cancelled.")
    else:
        messages.error(request, "Only waiting requests can be cancelled.")
    return redirect("my_requests")


@student_required
def my_cab(request):
    assigned_request = (
        RideRequest.objects.filter(
            student=request.student_profile,
            status=RideRequest.Status.ASSIGNED,
        )
        .select_related("trip__destination", "trip__time_slot", "cab")
        .order_by("-updated_at", "-pk")
        .first()
    )

    cabmates = []
    if assigned_request and assigned_request.cab_id:
        cabmates = list(
            RideRequest.objects.filter(
                cab_id=assigned_request.cab_id,
                status=RideRequest.Status.ASSIGNED,
            )
            .exclude(pk=assigned_request.pk)
            .select_related("student__user")
            .order_by("student__admission_year", "updated_at", "pk")
        )

    return _render(
        request,
        "rides/my_cab.html",
        {"assigned_request": assigned_request, "cab": assigned_request.cab if assigned_request else None, "cabmates": cabmates},
    )


# ---------------------------------------------------------------------------
# Coordinator dashboard, cab/destination management, and dispatch
# ---------------------------------------------------------------------------


@coordinator_required
def coordinator_dashboard(request):
    today = timezone.localdate()

    waiting_by_trip = (
        Trip.objects.filter(date__gte=today, requests__status=RideRequest.Status.WAITING)
        .select_related("destination", "time_slot")
        .annotate(
            waiting_count=Count(
                "requests",
                filter=Q(requests__status=RideRequest.Status.WAITING),
                distinct=True,
            ),
            open_cab_count=Count(
                "cabs",
                filter=Q(cabs__status=Cab.Status.OPEN),
                distinct=True,
            ),
        )
        .order_by("date", "time_slot__name", "destination__name")
    )

    free_seats = (
        Cab.objects.filter(status=Cab.Status.OPEN)
        .annotate(
            assigned_count=Count(
                "ride_requests",
                filter=Q(ride_requests__status=RideRequest.Status.ASSIGNED),
                distinct=True,
            )
        )
        .annotate(free_seats=F("capacity") - F("assigned_count"))
        .aggregate(total=Coalesce(Sum("free_seats"), Value(0)))
    )["total"]

    trips_without_open_cab = (
        Trip.objects.filter(date__gte=today, requests__status=RideRequest.Status.WAITING)
        .annotate(
            open_cab_count=Count(
                "cabs",
                filter=Q(cabs__status=Cab.Status.OPEN),
                distinct=True,
            )
        )
        .filter(open_cab_count=0)
        .distinct()
        .count()
    )

    context = {
        "waiting_by_trip": waiting_by_trip,
        "total_waiting": RideRequest.objects.filter(
            status=RideRequest.Status.WAITING,
            trip__date__gte=today,
        ).count(),
        "dispatched_today": Cab.objects.filter(
            status=Cab.Status.DISPATCHED,
            dispatched_at__date=today,
        ).count(),
        "free_seats": free_seats,
        "trips_without_open_cab": trips_without_open_cab,
    }
    return _render(request, "rides/coordinator_dashboard.html", context)


@coordinator_required
def coordinator_cabs(request):
    cabs = (
        Cab.objects.select_related("trip__destination", "trip__time_slot")
        .annotate(
            assigned_count=Count(
                "ride_requests",
                filter=Q(ride_requests__status=RideRequest.Status.ASSIGNED),
                distinct=True,
            )
        )
        .order_by("trip__date", "trip__time_slot__name", "id")
    )
    return _render(request, "rides/coordinator_cabs.html", {"cabs": cabs})


@coordinator_required
def cab_create(request):
    return _cab_form_view(request)


@coordinator_required
def cab_edit(request, cab_id):
    cab = get_object_or_404(
        Cab.objects.select_related("trip__destination", "trip__time_slot"),
        pk=cab_id,
    )
    if cab.status != Cab.Status.OPEN:
        messages.error(request, "A dispatched cab is locked and cannot be edited.")
        return redirect("coordinator_cabs")
    return _cab_form_view(request, cab)


def _cab_form_view(request, cab=None):
    destinations = Destination.objects.order_by("name")
    slots = TimeSlot.objects.order_by("id")
    errors = {}

    values = {
        "destination": cab.trip.destination_id if cab else "",
        "date": cab.trip.date.isoformat() if cab else "",
        "time_slot": cab.trip.time_slot_id if cab else "",
        "driver_name": cab.driver_name if cab else "",
        "driver_phone": cab.driver_phone if cab else "",
        "capacity": cab.capacity if cab else 4,
    }

    if request.method == "POST":
        values = {
            "destination": request.POST.get("destination", ""),
            "date": request.POST.get("date", ""),
            "time_slot": request.POST.get("time_slot", ""),
            "driver_name": (request.POST.get("driver_name") or "").strip(),
            "driver_phone": (request.POST.get("driver_phone") or "").strip(),
            "capacity": request.POST.get("capacity", ""),
        }
        destination, trip_date, time_slot, errors = _parse_trip_fields(request.POST)

        if not values["driver_name"]:
            errors["driver_name"] = "Enter the driver's name."
        elif len(values["driver_name"]) > 100:
            errors["driver_name"] = "Driver name must be 100 characters or fewer."

        if not _phone_is_valid(values["driver_phone"]):
            errors["driver_phone"] = "Enter a valid driver phone number."

        try:
            capacity = int(values["capacity"])
            if capacity < 1 or capacity > 32767:
                raise ValueError
        except (TypeError, ValueError):
            capacity = None
            errors["capacity"] = "Capacity must be a whole number between 1 and 32767."

        if not errors:
            try:
                with transaction.atomic():
                    trip, _ = Trip.objects.get_or_create(
                        destination=destination,
                        date=trip_date,
                        time_slot=time_slot,
                    )
                    if cab is None:
                        Cab.objects.create(
                            trip=trip,
                            driver_name=values["driver_name"],
                            driver_phone=values["driver_phone"],
                            capacity=capacity,
                        )
                    else:
                        # I follow the same lock order as dispatch (Trip first, then Cab),
                        # so a cab is not edited while its dispatch is being processed.
                        current_trip_id = Cab.objects.values_list("trip_id", flat=True).get(pk=cab.pk)
                        Trip.objects.select_for_update().get(pk=current_trip_id)
                        locked_cab = Cab.objects.select_for_update().get(pk=cab.pk)
                        if locked_cab.status != Cab.Status.OPEN:
                            raise ValueError("A dispatched cab is locked and cannot be edited.")
                        locked_cab.trip = trip
                        locked_cab.driver_name = values["driver_name"]
                        locked_cab.driver_phone = values["driver_phone"]
                        locked_cab.capacity = capacity
                        locked_cab.save(update_fields=["trip", "driver_name", "driver_phone", "capacity"])
            except IntegrityError:
                errors["driver_phone"] = "This driver phone number is already used for a cab on that trip."
            except ValueError as exc:
                messages.error(request, str(exc))
                return redirect("coordinator_cabs")
            else:
                messages.success(request, "Cab details saved.")
                return redirect("coordinator_cabs")

    context = {
        **_trip_form_context(destinations, slots, values, errors, "Edit cab" if cab else "Add a cab"),
        "cab": cab,
        "driver_name": values["driver_name"],
        "driver_phone": values["driver_phone"],
        "capacity": values["capacity"],
    }
    return _render(request, "rides/cab_form.html", context)


@coordinator_required
@require_POST
def cab_delete(request, cab_id):
    outcome = "deleted"
    try:
        with transaction.atomic():
            current_trip_id = Cab.objects.values_list("trip_id", flat=True).get(pk=cab_id)
            Trip.objects.select_for_update().get(pk=current_trip_id)
            cab = Cab.objects.select_for_update().get(pk=cab_id)
            if cab.status == Cab.Status.DISPATCHED:
                outcome = "dispatched"
            else:
                cab.delete()
    except Cab.DoesNotExist:
        messages.error(request, "That cab is no longer available.")
        return redirect("coordinator_cabs")
    except ProtectedError:
        outcome = "protected"

    if outcome == "deleted":
        messages.success(request, "Cab removed.")
    elif outcome == "dispatched":
        messages.error(request, "A dispatched cab cannot be deleted because it is part of the ride history.")
    else:
        messages.error(request, "This cab is linked to ride history and cannot be deleted.")
    return redirect("coordinator_cabs")


@coordinator_required
def coordinator_destinations(request):
    destinations = Destination.objects.annotate(trip_count=Count("trips", distinct=True)).order_by("name")
    return _render(request, "rides/coordinator_destinations.html", {"destinations": destinations})


@coordinator_required
def destination_create(request):
    return _destination_form_view(request)


@coordinator_required
def destination_edit(request, destination_id):
    destination = get_object_or_404(Destination, pk=destination_id)
    return _destination_form_view(request, destination)


def _destination_form_view(request, destination=None):
    name = destination.name if destination else ""
    base_fare = str(destination.base_fare) if destination else ""
    errors = {}

    if request.method == "POST":
        name = (request.POST.get("name") or "").strip()
        base_fare = (request.POST.get("base_fare") or "").strip()
        fare = _parse_money(base_fare)

        if not name:
            errors["name"] = "Enter a destination name."
        elif len(name) > 100:
            errors["name"] = "Destination name must be 100 characters or fewer."
        else:
            duplicate_names = Destination.objects.filter(name__iexact=name)
            if destination is not None:
                duplicate_names = duplicate_names.exclude(pk=destination.pk)
            if duplicate_names.exists():
                errors["name"] = "A destination with this name already exists."

        if fare is None:
            errors["base_fare"] = "Enter a valid non-negative fare."

        if not errors:
            if destination is None:
                Destination.objects.create(name=name, base_fare=fare)
            else:
                destination.name = name
                destination.base_fare = fare
                destination.save(update_fields=["name", "base_fare"])
            messages.success(request, "Destination saved.")
            return redirect("coordinator_destinations")

    return _render(
        request,
        "rides/destination_form.html",
        {
            "destination": destination,
            "name_value": name,
            "fare_value": base_fare,
            "field_errors": errors,
        },
    )


@coordinator_required
@require_POST
def destination_delete(request, destination_id):
    destination = get_object_or_404(Destination, pk=destination_id)
    try:
        destination.delete()
    except ProtectedError:
        messages.error(
            request,
            "This destination is used by existing trips. Keep it so past and waiting ride records remain valid.",
        )
    else:
        messages.success(request, "Destination removed.")
    return redirect("coordinator_destinations")


@coordinator_required
def coordinator_matches(request):
    today = timezone.localdate()
    waiting_queryset = _waiting_queue_queryset()
    open_cab_queryset = Cab.objects.filter(status=Cab.Status.OPEN).order_by("id")

    trips = (
        Trip.objects.filter(date__gte=today, cabs__status=Cab.Status.OPEN)
        .distinct()
        .select_related("destination", "time_slot")
        .prefetch_related(
            Prefetch("cabs", queryset=open_cab_queryset, to_attr="open_cabs"),
            Prefetch("requests", queryset=waiting_queryset, to_attr="waiting_requests"),
        )
        .order_by("date", "time_slot__name", "destination__name")
    )

    for trip in trips:
        waiting = trip.waiting_requests
        trip.match_cards = [
            {"cab": cab, "passengers": waiting[: cab.capacity], "remaining": max(len(waiting) - cab.capacity, 0)}
            for cab in trip.open_cabs
        ]

    return _render(request, "rides/coordinator_matches.html", {"trips": trips})


def _waiting_queue_queryset():
    return (
        RideRequest.objects.filter(status=RideRequest.Status.WAITING)
        .select_related("student__user")
        .order_by("student__admission_year", "updated_at", "pk")
    )


@coordinator_required
@require_POST
def dispatch_cab(request, cab_id):
    email_payloads = []
    outcome = ""

    try:
        with transaction.atomic():
            # I lock the Trip before the Cab (so two coordinators dispatching different cabs
            # for the same trip have to take turns on PostgreSQL).
            trip_id = Cab.objects.values_list("trip_id", flat=True).get(pk=cab_id)
            trip = (
                Trip.objects.select_for_update()
                .select_related("destination", "time_slot")
                .get(pk=trip_id)
            )
            cab = Cab.objects.select_for_update().get(pk=cab_id, trip=trip)

            if cab.status != Cab.Status.OPEN:
                outcome = "already_dispatched"
            else:
                passengers = list(_waiting_queue(trip.pk, lock=True)[: cab.capacity])
                if not passengers:
                    outcome = "empty_queue"
                else:
                    total_fare = (trip.destination.base_fare * trip.time_slot.excess_multiplier).quantize(
                        MONEY_PLACES, rounding=ROUND_HALF_UP
                    )
                    shares = _fare_shares(total_fare, len(passengers))
                    dispatched_at = timezone.now()

                    passenger_lines = []
                    for ride_request, share in zip(passengers, shares):
                        ride_request.status = RideRequest.Status.ASSIGNED
                        ride_request.cab = cab
                        ride_request.fare_share = share
                        ride_request.updated_at = dispatched_at
                        display_name = ride_request.student.user.get_full_name() or ride_request.student.user.email
                        passenger_lines.append(f"{display_name} — {ride_request.student.phone}")

                    RideRequest.objects.bulk_update(
                        passengers,
                        ["status", "cab", "fare_share", "updated_at"],
                    )

                    cab.status = Cab.Status.DISPATCHED
                    cab.total_fare = total_fare
                    cab.dispatched_at = dispatched_at
                    cab.save(update_fields=["status", "total_fare", "dispatched_at"])

                    passenger_roster = "\n".join(passenger_lines)
                    for ride_request in passengers:
                        email = ride_request.student.user.email
                        if not email:
                            continue
                        display_name = ride_request.student.user.get_full_name() or "there"
                        email_payloads.append(
                            {
                                "recipient": email,
                                "subject": f"CrewCab dispatched — {trip.destination.name}",
                                "message": (
                                    f"Hi {display_name},\n\n"
                                    f"Your CrewCab has been dispatched.\n\n"
                                    f"Destination: {trip.destination.name}\n"
                                    f"Date: {trip.date}\n"
                                    f"Time slot: {trip.time_slot.get_name_display()}\n"
                                    f"Driver: {cab.driver_name}\n"
                                    f"Driver phone: {cab.driver_phone}\n"
                                    f"Your fare share: ₹{ride_request.fare_share}\n\n"
                                    f"Cabmates:\n{passenger_roster}\n\n"
                                    "Please coordinate with your driver and fellow passengers.\n"
                                ),
                            }
                        )

                    if email_payloads:
                        transaction.on_commit(lambda payloads=email_payloads: _send_dispatch_emails(payloads))
                    outcome = "dispatched"

    except Cab.DoesNotExist:
        messages.error(request, "That cab no longer exists.")
        return redirect("coordinator_matches")

    if outcome == "dispatched":
        messages.success(request, "Cab dispatched. Passengers have been assigned and email notifications were attempted.")
    elif outcome == "empty_queue":
        messages.warning(request, "No students are waiting for this trip. Nothing was changed.")
    else:
        messages.warning(request, "This cab has already been dispatched. Nothing was changed.")

    return redirect("coordinator_matches")