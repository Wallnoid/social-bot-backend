"""
Admin for the appointments app: the Social Bot team sees the appointments and the appointment
settings of the businesses, read only.
"""

from django.contrib import admin

from .models import Appointment, AppointmentSettings


class ReadOnlyAdmin(admin.ModelAdmin):
    """The businesses work these from the app."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Appointment)
class AppointmentAdmin(ReadOnlyAdmin):
    list_display = ["contact", "tenant", "starts_at", "ends_at", "cancelled_at"]
    search_fields = ["contact__external_id", "tenant__name"]
    list_select_related = ["tenant", "contact__account"]


@admin.register(AppointmentSettings)
class AppointmentSettingsAdmin(ReadOnlyAdmin):
    list_display = ["tenant", "appointment_minutes", "updated_at"]
    search_fields = ["tenant__name"]
    list_select_related = ["tenant"]
