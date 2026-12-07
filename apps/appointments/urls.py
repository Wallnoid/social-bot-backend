"""
URL configuration for the appointments app, mounted under the CRM prefix: an appointment is
worked from the contact it belongs to.
"""

from django.urls import path

from .views import AppointmentListView

app_name = "appointments"

urlpatterns = [
    path(
        "contacts/<uuid:contact_id>/appointments/",
        AppointmentListView.as_view(),
        name="appointment-list",
    ),
]
