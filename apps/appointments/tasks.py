"""
Background jobs of the appointments: keeping the Google Calendar of a business up to date.
"""

import logging

from celery import shared_task
from django.db import connection as database
from django.db import transaction
from wanps.calendar import google

from apps.conversations.names import display_name
from apps.crm.models import Contact
from apps.crm.views import channel_name_of_chat

from .models import Appointment, BusinessCalendar

logger = logging.getLogger(__name__)


def event_of(appointment):
    """What the calendar shows of the appointment: the name of the contact and the note."""
    contact = (
        Contact.all_objects.select_related("account")
        .annotate(channel_name=channel_name_of_chat())
        .get(pk=appointment.contact_id)
    )
    return google.Event(
        # Without any name, the phone or id the team sees in its list
        title=display_name(contact.account.channel, contact.name or contact.channel_name)
        or contact.external_id,
        description=appointment.note,
        starts_at=appointment.starts_at,
        ends_at=appointment.ends_at,
    )


@shared_task(bind=True, ignore_result=True, max_retries=5)
def send_to_google(self, appointment_id: str) -> None:
    """Make the event of the appointment in the Google Calendar of its business."""
    try:
        update_google(appointment_id)
    except google.GoogleError as error:
        # Google not answering is worth another try, later and later; a refusal is not
        if error.code == "unavailable" and self.request.retries < self.max_retries:
            raise self.retry(exc=error, countdown=60 * 2**self.request.retries) from error
        # Nobody is warned: the appointment is saved, only its event is missing
        logger.warning(
            "The appointment %s did not reach Google Calendar: %s", appointment_id, error.code
        )


@transaction.atomic
def update_google(appointment_id):
    # One job at a time for each appointment, until Google answers and the event is saved: a
    # second one then finds the event and changes it, instead of making another. Not a lock of
    # the row, which would make whoever edits the appointment wait for Google
    with database.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [appointment_id])
    # Read after the lock: what is saved when the turn comes, not when the job was queued
    appointment = Appointment.all_objects.filter(pk=appointment_id).first()
    if appointment is None:
        return
    calendar = (
        BusinessCalendar.objects.filter(tenant_id=appointment.tenant_id)
        .select_related("connection")
        .first()
    )
    if calendar is None:
        return
    connection = calendar.connection
    # In the calendar of another account, if the business connected a different one since
    in_this_calendar = (
        appointment.google_event_id
        and appointment.google_account.lower() == connection.email.lower()
    )
    if appointment.cancelled_at is not None:
        if in_this_calendar:
            google.delete_event(connection, appointment.google_event_id)
        remember(appointment, "", "")
    elif in_this_calendar:
        google.update_event(connection, appointment.google_event_id, event_of(appointment))
    else:
        event_id = google.create_event(connection, event_of(appointment))
        remember(appointment, event_id, connection.email)


def remember(appointment, event_id, account):
    # Not `save`: saving an appointment sends it to Google again
    Appointment.all_objects.filter(pk=appointment.pk).update(
        google_event_id=event_id, google_account=account
    )
