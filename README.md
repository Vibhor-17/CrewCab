trip.requests.filter(
    status=RideRequest.Status.WAITING
).select_related(
    "student"
).order_by(
    "student__admission_year",
    "submitted_at",
    "id"
)

### Data models

The `rides` application currently contains six domain models:

| Model | Responsibility |
|---|---|
| `Destination` | A served destination and its base cab fare. |
| `StudentProfile` | Student-specific details linked one-to-one with Django's configured user model. |
| `TimeSlot` | A reusable travel slot (`MORNING`, `AFTERNOON`, `EVENING`, `NIGHT`) and its fare multiplier. |
| `Trip` | A journey identified by destination, travel date, and time slot. |
| `Cab` | A vehicle serving one trip, with driver details, capacity, dispatch status, and final fare. |
| `RideRequest` | A student's request for a trip, which may be assigned to a cab when that cab is dispatched. |

### Model relationships



A student requests a **Trip**, not an individual Cab. Multiple cabs can serve the same trip, and multiple ride requests can wait for that trip. The `RideRequest.cab` relationship remains empty until a coordinator assigns the request during dispatch.

The waiting queue is not stored as a separate Python list or database field. It is obtained by querying the requests for a trip whose status is `WAITING`, ordered by student seniority and then request submission time.

### Important model rules

- A trip is unique for a given combination of destination, date, and time slot.
- A driver phone number can identify only one cab for a particular trip. The database enforces uniqueness on `(trip, driver_phone)`.
- Cab capacity must be at least one seat.
- A student can have at most one `WAITING` request for the same trip. This is enforced with a conditional unique constraint.
- An `ASSIGNED` ride request must have a cab; non-assigned requests must not have one.
- Model validation checks that an assigned cab belongs to the same trip as the ride request. Code paths that save requests directly should call `full_clean()` or enforce the same rule in their service/dispatch logic; `save()` does not automatically call `clean()`.
- Past travel dates are rejected by the trip date validator. Forms and service code should run model validation on every write path.
- Relationships use `on_delete=models.PROTECT` where preserving related trip and booking history is important. This prevents accidental deletion of records that are still referenced.

### Statuses

**Cab**

- `OPEN`: available for dispatch.
- `DISPATCHED`: has been dispatched.

**RideRequest**

- `WAITING`: remains in the trip's queue.
- `ASSIGNED`: allocated to a cab.
- `CANCELLED`: cancelled by the student.
- `EXPIRED`: the travel opportunity passed without assignment.

A lack of currently open cabs does not by itself expire a request. It remains `WAITING` while another cab could still be added for that trip.

### Fare calculation

The current pricing design uses:

```text
Trip destination base fare × Trip time-slot multiplier = Cab total fare
Cab total fare ÷ number of assigned passengers = individual fare share
```

`Cab.total_fare` is intended to store the fare snapshot at dispatch. `RideRequest.fare_share` is intended to store the passenger's historical share so that later changes to destination fares or time-slot multipliers do not rewrite past fares. The dispatch-time calculation and allocation logic are not yet implemented.

## Cab data import

Cabs are loaded from a JSON file using a custom Django management command. Each JSON object describes one cab and includes its destination, travel date, time slot, driver details, and capacity. The command looks up existing `Destination` and `TimeSlot` records, creates the corresponding `Trip` if necessary, and then creates the cab.

The importer validates each row, reports invalid rows, and skips already-imported cabs. The `(trip, driver_phone)` uniqueness rule is used to identify a cab for a trip. If that identifier already exists with conflicting cab details, the importer should report the conflict rather than overwrite the record.

The destinations currently used for the sample data are **Delhi** and **Jaipur**. Destination records and the four time-slot records must exist before importing cabs; the importer does not invent destination fares or time-slot multipliers.

Expected command:

```bash
uv run python manage.py load_cabs
```

To use another JSON file:

```bash
uv run python manage.py load_cabs --file path/to/cabs.json
```

Expected JSON shape:

```json
[
  {
    "destination": "Delhi",
    "date": "2027-01-05",
    "time_slot": "MORNING",
    "driver_name": "Driver Name",
    "driver_phone": "9876543210",
    "capacity": 4
  }
]
```

The date in the example is illustrative and must be in the future when the command is run. Use an ISO date in `YYYY-MM-DD` format.

