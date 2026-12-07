"""
Admin for the appointments app: the Social Bot team sees the appointments, read only.
"""

from django.contrib import admin

from .models import Appointment


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = ["contact", "tenant", "starts_at", "ends_at", "cancelled_at"]
    search_fields = ["contact__external_id", "tenant__name"]
    list_select_related = ["tenant", "contact__account"]

    # The businesses work their appointments from the app
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
