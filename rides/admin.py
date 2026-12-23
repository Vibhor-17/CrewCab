from django.contrib import admin
from .models import TimeSlot, Destination, Cab, RideRequest, StudentProfile

admin.site.register(TimeSlot)
admin.site.register(Destination)
admin.site.register(Cab)
admin.site.register(RideRequest)
admin.site.register(StudentProfile)