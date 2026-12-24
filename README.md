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
### Process
a student (which is a user) books a trip through a riderequest. So the riderequest class has a student(class) who booked it and a trip for which it was booked . In addition to it, it also has a cab(which in turn is of that trip) but this cab eild could also be null. 
based on this procedure I designed the models in this manner
### Destination
a destination has a name feild and a base_fare feild and a method to find its name 

### StudentProfile 
this class/model has a user and phone,hosteland admission_year. further i have used decorator "@property" in which i calculate the current year . i also have a method for finding email of user.

#TimeSlot
this Model has a textchoices feild(name) as there could no more timeslots than these four choices. I also added a excess_multiplier feild which is for obvious reasons.

### Trip
this model is responible as the student always books a trip insteadof cab .it has destination, date and time_sot feild . also a connstriant for these to be unique and a method to return my desired f string

###cab
this a model which is associated with a trip. it has driver_name and driver_phone(unique constraint and also this is the decider so coordinator and admin should keep in mind that this is valid only if one driver can operate at most one cab for a particular trip. Make driver_phone mandatory if we're using it as the identifier.) and capacity(necessarially greater than 1:constraint) and a status. status could only be within choices: OPEN and DISPATCHED.
it also has total_fare (calculated as: base_fare * excess_multplier) and a dispatched_at.  

#RideRequest
this is the most important Model in my view.
 a student creates a riderequest for a trip. it also has a cab but null and blank = true (cause it alloted only when dispatched and within the priority queue proper position)
 it also has a submitted_at and a updated_at as a student might edit at a different time and so his position in the priority queue may change so that's why.
 is a a fare_share which is also null and blank = ture cause only when alloted
 it has a status choice out of wiating assigned cancelled and expired(when the date has passed)
 there i also added a clean method just in case
 there are also 2 constraints of 1. only one waiting request per student trip and obviously an assigned request requires cab.
 there is also a method to get the desired f string.





