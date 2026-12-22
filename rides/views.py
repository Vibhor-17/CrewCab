from django.shortcuts import redirect, render

def home(request):
    return render(request, "rides/home.html")

def login_view(request):
    if request.user.is_authenticated:
        return redirect("home")
    return render(request, "rides/login.html")