from django.db import models


class Timeslot(models.Model):
    slot = models.CharField(max_length=100, unique=True)           #model feild 1
    
    excess_m = models.DecimalField(                               #model feild 2
        max_digits=4,
        decimal_places=2,
        default=1.00)
    
    def __str__(self):
        return self.slot


class Destination(models.Model):
    dest = models.CharField(max_length=100, unique=True)            #model feild 1
    
    fare = models.PositiveIntegerField()                            #model feild 2
    
    def __str__(self):
        return self.dest


class Student(models.Model):
    name = models.CharField(max_length=200)
    user = models.OneToOneField('auth.User', on_delete=models.CASCADE)
    email = models.EmailField()

class Coordinator(models.Model):
    name = models.CharField(max_length=200)
    user = models.OneToOneField('auth.User', on_delete=models.CASCADE)
    email = models.EmailField()

class Cab(models.Model):
    final_fare = models.PositiveIntegerField() #1    
    
    Id = models.AutoField(primary_key=True)   #2
    
    driver = models.CharField(max_length=200) #3
    
    seats = models.PositiveIntegerField()   #4
    
    date = models.DateField()  #5
    
    destination = models.ForeignKey(    #6
        Destination,
        on_delete=models.PROTECT,
    )
    
    time_slot = models.ForeignKey(     #7
        Timeslot,
        on_delete=models.PROTECT,
    )
    
    has_left = models.BooleanField(default=False)  #8
    
    passengers = models.ManyToManyField(       #9
        Student,
        blank=True,
    )

    def __str__(self):
        return f"{self.driver} ({self.destination} - {self.time_slot})"

class RideRequest(models.Model):
    name = models.CharField(max_length=200)
    
    destination = models.ForeignKey(
        Destination,
        on_delete=models.PROTECT,
    )
    
    time_slot = models.ForeignKey(
        Timeslot,
        on_delete=models.PROTECT,
    )
    
    year = models.PositiveBigIntegerField()
    
    submitted_at = models.DateTimeField(auto_now_add=True) #not manually addition

    Id = models.AutoField(primary_key=True)

    def __str__(self):
        return f"{self.name} ({self.destination} - {self.time_slot})"

