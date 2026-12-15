"""
URL configuration for the appointments app, mounted under the CRM prefix: an appointment is
worked from the contact it belongs to, and the agenda gives the ones of the whole business.
"""

from django.urls import path

from .views import (
    AgendaView,
    AppointmentCancelView,
    AppointmentDetailView,
    AppointmentListView,
    AppointmentSettingsView,
    CalendarView,
    FreeHoursView,
    GoogleCalendarFinishView,
    GoogleCalendarStartView,
)

app_name = "appointments"

urlpatterns = [
    path("appointments/", AgendaView.as_view(), name="agenda"),
    path("appointments/settings/", AppointmentSettingsView.as_view(), name="settings"),
    path("appointments/free-hours/", FreeHoursView.as_view(), name="free-hours"),
    path("appointments/calendar/", CalendarView.as_view(), name="calendar"),
    path(
        "appointments/calendar/google/start/",
        GoogleCalendarStartView.as_view(),
        name="calendar-google-start",
    ),
    path(
        "appointments/calendar/google/finish/",
        GoogleCalendarFinishView.as_view(),
        name="calendar-google-finish",
    ),
    path(
        "contacts/<uuid:contact_id>/appointments/",
        AppointmentListView.as_view(),
        name="appointment-list",
    ),
    path(
        "contacts/<uuid:contact_id>/appointments/<uuid:appointment_id>/",
        AppointmentDetailView.as_view(),
        name="appointment-detail",
    ),
    path(
        "contacts/<uuid:contact_id>/appointments/<uuid:appointment_id>/cancel/",
        AppointmentCancelView.as_view(),
        name="appointment-cancel",
    ),
]
