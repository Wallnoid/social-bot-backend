from django.apps import AppConfig


class AppointmentsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.appointments"
    verbose_name = "Appointments"

    def ready(self):
        # The Google keys of a business go with it (see signals.py)
        from . import signals  # noqa: F401
