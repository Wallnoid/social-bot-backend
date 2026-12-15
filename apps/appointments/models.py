from django.conf import settings
from django.db import models

from apps.core.models import BaseModel


class Appointment(BaseModel):
    """A time the team has set aside for a contact of a business."""

    tenant = models.ForeignKey(
        "tenants.Tenant", on_delete=models.PROTECT, related_name="appointments"
    )
    contact = models.ForeignKey(
        "crm.Contact", on_delete=models.PROTECT, related_name="appointments"
    )
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    note = models.TextField(blank=True)
    # Empty while the appointment is still on; a cancelled one stays in the agenda
    cancelled_at = models.DateTimeField(null=True, blank=True)
    # Who set it up; an appointment outlives the account of its creator
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )

    # The event of this appointment in the Google Calendar of the business, once it is there,
    # and the Google account whose calendar holds it (a business can connect another account)
    google_event_id = models.CharField(max_length=255, blank=True)
    google_account = models.EmailField(blank=True)

    def __str__(self):
        return f"{self.contact_id} — {self.starts_at}"


class BusinessCalendar(BaseModel):
    """The calendar a business connected, kept by `wanps.calendar`."""

    # Part of the business: it goes when the business is deleted for good
    tenant = models.OneToOneField(
        "tenants.Tenant", on_delete=models.CASCADE, related_name="calendar"
    )
    connection = models.OneToOneField(
        "wanps_calendar.CalendarConnection", on_delete=models.CASCADE, related_name="+"
    )

    def __str__(self):
        return f"Calendar of {self.tenant_id}"


class AppointmentSettings(BaseModel):
    """When a business takes appointments and how long one lasts."""

    # Part of the business: it goes when the business is deleted for good
    tenant = models.OneToOneField(
        "tenants.Tenant", on_delete=models.CASCADE, related_name="appointment_settings"
    )
    # The ranges of each day of the week, as "HH:MM" in the time zone of the business
    hours = models.JSONField()
    appointment_minutes = models.PositiveSmallIntegerField()

    def __str__(self):
        return f"Appointment settings of {self.tenant_id}"
