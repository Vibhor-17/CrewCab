from django.urls import path

from . import views

urlpatterns = [
    # Authentication and landing
    path("", views.home, name="home"),
    path("accounts/login/", views.login_view, name="login"),
    path("profile/setup/", views.profile_setup, name="profile_setup"),

    # Student pages
    path("trips/", views.trip_board, name="trip_board"),
    path("requests/new/", views.new_request, name="new_request"),
    path("requests/", views.my_requests, name="my_requests"),
    path("requests/<int:request_id>/edit/", views.edit_request, name="edit_request"),
    path("requests/<int:request_id>/cancel/", views.cancel_request, name="cancel_request"),
    path("my-cab/", views.my_cab, name="my_cab"),

    # Coordinator pages
    path("coordinator/", views.coordinator_dashboard, name="coordinator_dashboard"),
    path("coordinator/cabs/", views.coordinator_cabs, name="coordinator_cabs"),
    path("coordinator/cabs/new/", views.cab_create, name="cab_create"),
    path("coordinator/cabs/<int:cab_id>/edit/", views.cab_edit, name="cab_edit"),
    path("coordinator/cabs/<int:cab_id>/delete/", views.cab_delete, name="cab_delete"),
    path("coordinator/destinations/", views.coordinator_destinations, name="coordinator_destinations"),
    path("coordinator/destinations/new/", views.destination_create, name="destination_create"),
    path(
        "coordinator/destinations/<int:destination_id>/edit/",
        views.destination_edit,
        name="destination_edit",
    ),
    path(
        "coordinator/destinations/<int:destination_id>/delete/",
        views.destination_delete,
        name="destination_delete",
    ),
    path("coordinator/matches/", views.coordinator_matches, name="coordinator_matches"),
    path("coordinator/cabs/<int:cab_id>/dispatch/", views.dispatch_cab, name="dispatch_cab"),
]
