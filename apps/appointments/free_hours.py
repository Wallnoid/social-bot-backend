"""
The free hours of a business: the slots of its working hours that nothing takes.
"""

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings as django_settings

from .models import Appointment
from .serializers import MIDNIGHT, WEEK_DAYS


def moment(day, hour, zone):
    """A "HH:MM" hour of a day, in the time zone of the business, as a moment in UTC."""
    if hour == MIDNIGHT:
        return moment(day + timedelta(days=1), "00:00", zone)
    return datetime.combine(day, time.fromisoformat(hour), tzinfo=zone).astimezone(UTC)


def working_slots(hours, minutes, since, until, now):
    """
    The slots between the two moments, from the start of each working range and one length at
    a time; the ones that do not fit in their range, or that already started, are left out.
    """
    zone = ZoneInfo(django_settings.BUSINESS_TIME_ZONE)
    length = timedelta(minutes=minutes)
    day = since.astimezone(zone).date()
    last = until.astimezone(zone).date()
    slots = []
    while day <= last:
        for one in hours[WEEK_DAYS[day.weekday()]]:
            start, end = moment(day, one["start"], zone), moment(day, one["end"], zone)
            while start + length <= end:
                if start >= max(since, now) and start + length <= until:
                    slots.append((start, start + length))
                start += length
        day += timedelta(days=1)
    return slots


def taken_by_appointments(tenant, since, until):
    """The moments the active appointments of the business hold in that time."""
    return list(
        Appointment.objects.filter(
            tenant=tenant, cancelled_at__isnull=True, starts_at__lt=until, ends_at__gt=since
        ).values_list("starts_at", "ends_at")
    )


def without_taken(slots, taken):
    """The slots that overlap none of the taken moments; touching one is not overlapping."""
    return [
        (start, end)
        for start, end in slots
        if not any(start < taken_end and end > taken_start for taken_start, taken_end in taken)
    ]
