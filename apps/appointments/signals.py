from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from wanps.calendar.models import CalendarConnection

from .models import Appointment, BusinessCalendar
from .tasks import send_to_google


@receiver(post_delete, sender=BusinessCalendar)
def delete_its_connection(sender, instance, **kwargs):
    """The keys go with the calendar of a business: nothing else points to them."""
    CalendarConnection.objects.filter(pk=instance.connection_id).delete()


@receiver(post_save, sender=Appointment)
def appointment_saved(sender, instance, **kwargs):
    # Nothing to send to if the business has no calendar
    if not BusinessCalendar.objects.filter(tenant_id=instance.tenant_id).exists():
        return
    # After the request commits: the job reads the appointment as saved, never a half-made one.
    # `robust`: a queue that is down is logged, and the request still answers what it saved
    transaction.on_commit(lambda: send_to_google.delay(str(instance.pk)), robust=True)
