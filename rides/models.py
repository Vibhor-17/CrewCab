from django.db import models

# 1. Destination

class Destination(models.Model):
    name = models.CharField(max_length=100, unique=True)

    base_fare = models.DecimalField(max_digits=10,decimal_places=2)
    
    def __str__(self):
        return self.name



from django.conf import settings
from django.utils import timezone
# 2. Student Profile 

class StudentProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="student_profile"
    )
    phone = models.CharField(max_length=15, blank=True)
    hostel = models.CharField(max_length=50, blank=True)
    admission_year = models.IntegerField()

    @property
    def current_year(self):
        today = timezone.localdate()
        academic_year = (
            today.year if today.month>=8 else today.year - 1    #August
        )
        return academic_year - self.admission_year + 1  # ex 2026-2026 +1 = 1

    
    def __str__(self):
        return self.user.email


# 3. Time Slot

class TimeSlot(models.Model):

    class SlotChoices(models.TextChoices):
        MORNING = "MORNING", "Morning"
        AFTERNOON = "AFTERNOON", "Afternoon"
        EVENING = "EVENING", "Evening"
        NIGHT = "NIGHT", "Night"

    name = models.CharField(
        max_length=20,
        choices=SlotChoices.choices,
        unique=True
    )

    excess_multiplier = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        )

    def __str__(self):
        return self.get_name_display()





# 4. Trip
from django.core.exceptions import ValidationError

def validate_future_date(value):
    if value < timezone.localdate():
        raise ValidationError("Travel date cannot be in the past.")


class Trip(models.Model):
    destination = models.ForeignKey(
        Destination,
        on_delete=models.PROTECT,
        related_name="trips"
    )

    date = models.DateField(
        validators=[validate_future_date]        #no future datees
    )

    time_slot = models.ForeignKey(
        TimeSlot,
        on_delete=models.PROTECT,
        related_name="trips"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["destination", "date", "time_slot"],
                name="unique_destination_date_timeslot"
            )
        ]

    def __str__(self):
        return f"{self.destination} - {self.date} - {self.time_slot}"


# 5. Cab
from django.core.validators import MinValueValidator
from django.db.models import Q
class Cab(models.Model):

    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        DISPATCHED = "DISPATCHED", "Dispatched"

    trip = models.ForeignKey(
        Trip,
        on_delete=models.PROTECT,
        related_name="cabs"
    )

    driver_name = models.CharField(max_length=100)
    driver_phone = models.CharField(max_length=15)

    capacity = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)]
    )

    status = models.CharField(
        max_length=15,
        choices=Status.choices,
        default=Status.OPEN
    )

    # Captured when the cab is dispatched
    total_fare = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True
    )

    dispatched_at = models.DateTimeField(
        null=True,
        blank=True
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(capacity__gte=1),
                name="cab_capacity_at_least_one"
            ),
            models.UniqueConstraint(
                        fields=["trip", "driver_phone"],
                        name="unique_driver_per_trip"
                    )
        ]

    def __str__(self):
        return f"Cab {self.id} - {self.trip}"





# 6. Ride Request

class RideRequest(models.Model):

    class Status(models.TextChoices):
        WAITING = "WAITING", "Waiting"
        ASSIGNED = "ASSIGNED", "Assigned"
        CANCELLED = "CANCELLED", "Cancelled"
        EXPIRED = "EXPIRED", "Expired"

    student = models.ForeignKey(
        StudentProfile,
        on_delete=models.PROTECT,
        related_name="ride_requests"
    )

    trip = models.ForeignKey(
        Trip,
        on_delete=models.PROTECT,
        related_name="requests"
    )

    cab = models.ForeignKey(
        Cab,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ride_requests"
    )

    status = models.CharField(
        max_length=15,
        choices=Status.choices,
        default=Status.WAITING
    )

    submitted_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Historical individual fare share
    fare_share = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True
    )

    def clean(self):
        super().clean()

        errors = {}

        if self.cab_id and self.trip_id:
            if self.cab.trip_id != self.trip_id:
                errors["cab"] = "Cab and request must belong to the same trip."

        if self.status == self.Status.ASSIGNED and not self.cab_id:
            errors["cab"] = "An assigned request must have a cab."

        if self.status != self.Status.ASSIGNED and self.cab_id:
            errors["cab"] = "Only assigned requests can have a cab."

        if errors:
            raise ValidationError(errors)

    class Meta:
        constraints = [
            # A student can have only one WAITING request per trip.
            models.UniqueConstraint(
                fields=["student", "trip"],
                condition=Q(status="WAITING"),
                name="one_waiting_request_per_student_trip"
            ),

            # An assigned request must have a cab.
            models.CheckConstraint(
                condition=(
                    Q(status="ASSIGNED", cab__isnull=False)
                    |
                    (~Q(status="ASSIGNED") & Q(cab__isnull=True))
                ),
                name="assigned_request_requires_cab"
            )
        ]

    def __str__(self):
        return f"{self.student} - {self.trip} - {self.status}"