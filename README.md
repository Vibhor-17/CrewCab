### Model relationships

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
