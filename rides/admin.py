from django.contrib import admin
from .models import Timeslot, Destination, Cab, RideRequest, Student

admin.site.register(Timeslot)
admin.site.register(Destination)
admin.site.register(Cab)
admin.site.register(RideRequest)
admin.site.register(Student)