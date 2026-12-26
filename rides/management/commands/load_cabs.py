import json
from datetime import date
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction
from django.utils import timezone

from rides.models import Cab, Destination, TimeSlot, Trip


class Command(BaseCommand):

    help = "Load cabs from a JSON file"

    def add_arguments(self, parser):
        parser.add_argument(
            "--file",
            default="rides/data/cabs.json"
        )

    def handle(self, *args, **options):

        file_path = Path(options["file"])

        if not file_path.is_absolute():
            file_path = settings.BASE_DIR / file_path

        try:
            with open(file_path, "r", encoding="utf-8") as file:
                data = json.load(file)

        except FileNotFoundError:
            raise CommandError(f"File not found: {file_path}")

        except json.JSONDecodeError as error:
            raise CommandError(f"Invalid JSON: {error}")

        if not isinstance(data, list):
            raise CommandError("JSON must contain a list of cabs.")

        created = 0
        skipped = 0
        failed = 0

        for index, row in enumerate(data, start=1):

            try:
                result = self.import_cab(row)

                if result == "created":
                    created += 1
                    self.stdout.write(
                        self.style.SUCCESS(
                            f"Row {index}: Cab created."
                        )
                    )

                elif result == "duplicate":
                    skipped += 1
                    self.stdout.write(
                        self.style.WARNING(
                            f"Row {index}: Cab already exists. Skipping."
                        )
                    )

            except (
                ValueError,
                TypeError,
                KeyError,
                ValidationError,
                IntegrityError
            ) as error:

                failed += 1

                self.stderr.write(
                    self.style.ERROR(
                        f"Row {index}: {error}"
                    )
                )

        self.stdout.write("\nImport completed.")
        self.stdout.write(f"Created: {created}")
        self.stdout.write(f"Skipped: {skipped}")
        self.stdout.write(f"Failed: {failed}")

    def import_cab(self, row):

        if not isinstance(row, dict):
            raise ValueError("Each entry must be a JSON object.")

        required_fields = [
            "destination",
            "date",
            "time_slot",
            "driver_name",
            "driver_phone",
            "capacity"
        ]

        for field in required_fields:
            if field not in row or row[field] is None or str(row[field]).strip() == "":
                raise ValueError(f"Missing field: {field}")

        destination_name = row["destination"].strip()
        driver_name = row["driver_name"].strip()
        driver_phone = row["driver_phone"].strip()
        slot_name = row["time_slot"].strip().upper()

        if len(driver_phone) > 15:
            raise ValueError("Driver phone cannot exceed 15 characters.")

        if slot_name not in TimeSlot.SlotChoices.values:
            raise ValueError(f"Invalid time slot: {slot_name}")

        raw_capacity = row["capacity"]

        if isinstance(raw_capacity, bool):
            raise ValueError("Capacity must be a positive integer.")

        try:
            capacity = int(raw_capacity)
        except (ValueError, TypeError):
            raise ValueError("Capacity must be an integer.")

        if isinstance(raw_capacity, float) and not raw_capacity.is_integer():
            raise ValueError("Capacity cannot be fractional.")

        if capacity < 1:
            raise ValueError("Capacity must be at least 1.")

        try:
            travel_date = date.fromisoformat(row["date"])
        except (ValueError, TypeError):
            raise ValueError("Date must be in YYYY-MM-DD format.")

        if travel_date < timezone.localdate():
            raise ValueError("Cannot create a cab for a past date.")

        with transaction.atomic():

            try:
                destination = Destination.objects.get(
                    name=destination_name
                )
            except Destination.DoesNotExist:
                raise ValueError(
                    f"Unknown destination: {destination_name}"
                )

            try:
                time_slot = TimeSlot.objects.get(
                    name=slot_name
                )
            except TimeSlot.DoesNotExist:
                raise ValueError(
                    f"Unknown time slot: {slot_name}"
                )

            trip, trip_created = Trip.objects.get_or_create(
                destination=destination,
                date=travel_date,
                time_slot=time_slot
            )

            trip.full_clean()

            existing_cab = Cab.objects.filter(
                trip=trip,
                driver_phone=driver_phone
            ).first()

            if existing_cab:

                same_details = (
                    existing_cab.driver_name == driver_name
                    and existing_cab.capacity == capacity
                )

                if same_details:
                    return "duplicate"

                raise ValueError(
                    "This driver already has a cab for this trip "
                    "with different details."
                )

            cab = Cab(
                trip=trip,
                driver_name=driver_name,
                driver_phone=driver_phone,
                capacity=capacity,
                status=Cab.Status.OPEN
            )

            cab.full_clean()
            cab.save()

        return "created"