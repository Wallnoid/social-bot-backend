from django.db.models.signals import post_delete
from django.dispatch import receiver
from wanps.calendar.models import CalendarConnection

from .models import BusinessCalendar


@receiver(post_delete, sender=BusinessCalendar)
def delete_its_connection(sender, instance, **kwargs):
    """The keys go with the calendar of a business: nothing else points to them."""
    CalendarConnection.objects.filter(pk=instance.connection_id).delete()
