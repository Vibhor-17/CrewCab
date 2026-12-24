## Model relationships

```mermaid
erDiagram
    USER ||--|| STUDENT_PROFILE : has
    DESTINATION ||--o{ TRIP : serves
    TIMESLOT ||--o{ TRIP : schedules
    TRIP ||--o{ CAB : has
    TRIP ||--o{ RIDE_REQUEST : receives
    STUDENT_PROFILE ||--o{ RIDE_REQUEST : submits
    CAB o|--o{ RIDE_REQUEST : assigned_to
```

## Process

A student (who is also a `User`) books a trip through a `RideRequest`. So, the `RideRequest` model has a student who made the request and a trip for which it was booked.

It also has a `cab` field (which belongs to that particular trip), but this field can be null initially. A cab is assigned only when the coordinator dispatches it, after processing the priority queue.

Based on this procedure, I designed the models in this manner.

### Destination

A destination has a `name` field and a `base_fare` field. I also added a `__str__()` method to return the destination's name.

### StudentProfile

This model has a `User` relationship along with `phone`, `hostel` and `admission_year` fields.

I have used the `@property` decorator to calculate the student's `current_year` instead of storing it separately. I also added a `__str__()` method to return the user's email.

### TimeSlot

This model uses a `TextChoices` field (`name`), as there can only be four available time slots: Morning, Afternoon, Evening and Night.

I also added an `excess_multiplier` field for the fare calculation (depending on the time slot).

### Trip

This model represents the actual trip that a student books, rather than an individual cab. It has `destination`, `date` and `time_slot` fields.

I also added a constraint to ensure that this combination is unique (so the same trip isn't created more than once), along with a `__str__()` method to return the formatted trip details.

### Cab

This model is associated with a `Trip`. It has `driver_name`, `driver_phone`, `capacity` and `status` fields.

The combination of `trip` and `driver_phone` has a unique constraint (based on the assumption that one driver can operate at most one cab for a particular trip). Since the phone number is used to identify the driver, it is mandatory.

The `capacity` field has a constraint to ensure that it cannot be less than 1. The `status` field has two possible choices: `OPEN` and `DISPATCHED`.

It also has `total_fare` (intended to be calculated as `base_fare * excess_multiplier`) and `dispatched_at`, which are captured when the cab is dispatched.

### RideRequest

This is the most important model in my view.

A student creates a `RideRequest` for a particular trip. It also has a `cab` field, but this can be null and blank initially (because a cab is allocated only when the request is assigned during dispatch).

I have also added `submitted_at` and `updated_at` fields. A student might edit their request at a later time, which can change their position in the priority queue. That's why I have kept track of both timestamps.

There is also a `fare_share` field, which is null and blank initially (because it is calculated only after the student is assigned a cab).

The `status` field has four possible choices: `WAITING`, `ASSIGNED`, `CANCELLED` and `EXPIRED` (when the travel date has passed).

I also added a `clean()` method to validate the cab and trip relationship, and to ensure that only assigned requests have a cab.

There are two database constraints:
1. A student can have only one `WAITING` request per trip.
2. An `ASSIGNED` request must have a cab, while other requests cannot have one.

Finally, I added a `__str__()` method to return the student, trip and request status.
