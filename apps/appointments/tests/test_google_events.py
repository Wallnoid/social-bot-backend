"""
The appointments of a business show in its Google Calendar: an event for each one, made, changed
and deleted as the appointment is created, moved and cancelled.
"""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from wanps.calendar import google
from wanps.calendar.models import CalendarConnection
from wanps.messaging.models import App, Message

from apps.appointments.models import Appointment, BusinessCalendar
from apps.appointments.tasks import send_to_google
from apps.channels.tests.test_manage_accounts import add_account
from apps.conversations.tests.test_inbox import add_message
from apps.crm.models import Contact
from apps.crm.tests.test_races import at_the_same_time
from apps.tenants.models import Membership, Tenant
from apps.tenants.tests.helpers import add_member, client_for

TIMES = {"starts_at": "2030-05-06T15:00:00Z", "ends_at": "2030-05-06T15:45:00Z"}
EVENT = google.Event(
    title="Ana",
    description="Limpieza dental",
    starts_at=datetime(2030, 5, 6, 15, 0, tzinfo=UTC),
    ends_at=datetime(2030, 5, 6, 15, 45, tzinfo=UTC),
)


@pytest.fixture
def tenant(db):
    return Tenant.objects.create(name="Acme Dental")


@pytest.fixture
def contact(tenant):
    app = App.objects.create(name="Social Bot", app_secret="app-secret", verify_token="verify")
    add_message(add_account(tenant, app, "111"), "593990000001", "Hola", contact_name="Ana")
    return Contact.objects.get()


@pytest.fixture
def member(tenant):
    return client_for(add_member(tenant, "member@acme.test", Membership.Role.AGENT))


def connect_calendar(tenant, email="agenda@acme.test"):
    connection = CalendarConnection.objects.create(email=email, refresh_token="refresh-1")
    BusinessCalendar.objects.create(tenant=tenant, connection=connection)
    return connection


@pytest.fixture
def calendar(tenant):
    """The business has its Google Calendar connected."""
    return connect_calendar(tenant)


@pytest.fixture
def in_google():
    """Google, as the core talks to it: what it was asked to do with the events."""
    with (
        patch("wanps.calendar.google.create_event", return_value="event-1") as create,
        patch("wanps.calendar.google.update_event") as update,
        patch("wanps.calendar.google.delete_event") as delete,
    ):
        yield SimpleNamespace(create=create, update=update, delete=delete)


@pytest.fixture
def committed(django_capture_on_commit_callbacks):
    """Run what a request leaves for after its transaction commits, as the real one does."""
    return lambda: django_capture_on_commit_callbacks(execute=True)


def set_up(member, contact, note="Limpieza dental"):
    response = member.post(
        f"/api/v1/crm/contacts/{contact.pk}/appointments/", {**TIMES, "note": note}, format="json"
    )
    assert response.status_code == 201
    return response.data["data"]["id"]


def test_creating_an_appointment_creates_the_event_and_remembers_it(
    contact, member, calendar, in_google, committed
):
    with committed():
        appointment_id = set_up(member, contact)

    in_google.create.assert_called_once_with(calendar, EVENT)
    saved = Appointment.objects.get(pk=appointment_id)
    assert (saved.google_event_id, saved.google_account) == ("event-1", "agenda@acme.test")


@pytest.fixture
def sent(contact, member, calendar, in_google, committed):
    """An appointment already in Google, as `event-1`."""
    with committed():
        appointment_id = set_up(member, contact)
    in_google.create.reset_mock()
    return appointment_id


def appointment_url(contact, appointment_id):
    return f"/api/v1/crm/contacts/{contact.pk}/appointments/{appointment_id}/"


def test_moving_an_appointment_or_editing_its_note_changes_the_event(
    contact, member, sent, in_google, calendar, committed
):
    with committed():
        member.patch(
            appointment_url(contact, sent),
            {"starts_at": "2030-05-07T16:00:00Z", "ends_at": "2030-05-07T16:30:00Z"},
            format="json",
        )
    with committed():
        member.patch(appointment_url(contact, sent), {"note": "Control"}, format="json")

    moved, edited = in_google.update.call_args_list
    assert moved.args == (
        calendar,
        "event-1",
        google.Event(
            title="Ana",
            description="Limpieza dental",
            starts_at=datetime(2030, 5, 7, 16, 0, tzinfo=UTC),
            ends_at=datetime(2030, 5, 7, 16, 30, tzinfo=UTC),
        ),
    )
    assert edited.args[2].description == "Control"
    in_google.create.assert_not_called()


def test_cancelling_an_appointment_deletes_the_event(
    contact, member, sent, in_google, calendar, committed
):
    with committed():
        member.post(f"{appointment_url(contact, sent)}cancel/")

    in_google.delete.assert_called_once_with(calendar, "event-1")
    saved = Appointment.objects.get(pk=sent)
    assert saved.cancelled_at is not None
    assert (saved.google_event_id, saved.google_account) == ("", "")


def test_a_business_without_a_calendar_saves_its_appointments_and_sends_nothing(
    contact, member, in_google, committed
):
    with committed():
        appointment_id = set_up(member, contact)
    with committed():
        member.patch(appointment_url(contact, appointment_id), {"note": "Control"}, format="json")
    with committed():
        member.post(f"{appointment_url(contact, appointment_id)}cancel/")

    assert Appointment.objects.get(pk=appointment_id).cancelled_at is not None
    for call in (in_google.create, in_google.update, in_google.delete):
        call.assert_not_called()


def test_an_appointment_cancelled_before_it_reached_google_sends_nothing(
    contact, member, tenant, in_google, committed
):
    with committed():
        appointment_id = set_up(member, contact)
    # The business connects its calendar afterwards: the appointment never went there
    connect_calendar(tenant)

    with committed():
        member.post(f"{appointment_url(contact, appointment_id)}cancel/")

    for call in (in_google.create, in_google.update, in_google.delete):
        call.assert_not_called()


def test_with_another_account_connected_the_next_change_creates_the_event_in_its_calendar(
    contact, member, sent, in_google, calendar, committed
):
    # The business connects another account: the connection is replaced in place
    calendar.email = "new@acme.test"
    calendar.save()
    in_google.create.return_value = "event-2"

    with committed():
        member.patch(appointment_url(contact, sent), {"note": "Control"}, format="json")

    in_google.update.assert_not_called()
    in_google.create.assert_called_once()
    saved = Appointment.objects.get(pk=sent)
    assert (saved.google_event_id, saved.google_account) == ("event-2", "new@acme.test")


UNAVAILABLE = google.GoogleError("unavailable", "Google did not answer.")
REJECTED = google.GoogleError("rejected", "Google no longer accepts the permission.")


def test_with_google_down_the_appointment_is_saved_and_the_calendar_catches_up(
    contact, member, calendar, in_google, committed, settings
):
    # Where a job tries again at once instead of later, its notice of retry stays in Celery
    settings.CELERY_TASK_EAGER_PROPAGATES = False
    in_google.create.side_effect = [UNAVAILABLE, UNAVAILABLE, "event-1"]

    with committed():
        appointment_id = set_up(member, contact)

    assert in_google.create.call_count == 3
    assert Appointment.objects.get(pk=appointment_id).google_event_id == "event-1"


def test_with_google_down_for_good_the_appointment_stays_and_nothing_breaks(
    contact, member, calendar, in_google, committed, settings
):
    settings.CELERY_TASK_EAGER_PROPAGATES = False
    in_google.create.side_effect = UNAVAILABLE

    with committed():
        appointment_id = set_up(member, contact)

    # The first try and five more, and then it is only logged
    assert in_google.create.call_count == 6
    saved = Appointment.objects.get(pk=appointment_id)
    assert (saved.google_event_id, saved.cancelled_at) == ("", None)


def test_a_permission_google_rejected_is_not_tried_again(
    contact, member, calendar, in_google, committed, settings
):
    settings.CELERY_TASK_EAGER_PROPAGATES = False
    in_google.create.side_effect = REJECTED

    with committed():
        appointment_id = set_up(member, contact)

    in_google.create.assert_called_once()
    assert Appointment.objects.filter(pk=appointment_id).exists()


def test_two_changes_in_a_row_leave_the_calendar_with_the_last_one(
    contact, member, calendar, in_google, committed
):
    # Both jobs run after the two requests: each one sends what is saved, not what it was when
    # the job was queued
    with committed():
        appointment_id = set_up(member, contact, note="First")
        member.patch(appointment_url(contact, appointment_id), {"note": "Last"}, format="json")

    sent_notes = [call.args[-1].description for call in in_google.create.call_args_list]
    sent_notes += [call.args[-1].description for call in in_google.update.call_args_list]
    assert sent_notes == ["Last", "Last"]
    assert Appointment.objects.get(pk=appointment_id).google_event_id == "event-1"


@pytest.mark.django_db(transaction=True)
def test_two_jobs_at_once_for_one_appointment_make_one_event(tenant, contact, member, in_google):
    # Before the calendar is connected, so the request does not send it
    appointment_id = set_up(member, contact)
    connect_calendar(tenant)

    at_the_same_time(lambda: send_to_google(appointment_id), lambda: send_to_google(appointment_id))

    # The second one waited for the first and found its event: it changed it, did not make another
    in_google.create.assert_called_once()
    in_google.update.assert_called_once()


def test_a_client_without_a_name_shows_with_their_phone(
    contact, member, calendar, in_google, committed
):
    Contact.objects.filter(pk=contact.pk).update(name="")
    contact.refresh_from_db()
    # A WhatsApp client with no profile name either
    Message.objects.update(contact_name="")

    with committed():
        set_up(member, contact)

    assert in_google.create.call_args.args[1].title == "593990000001"


def test_with_the_queue_down_the_appointment_is_still_saved(
    contact, member, calendar, in_google, committed
):
    with (
        patch("apps.appointments.signals.send_to_google.delay", side_effect=OSError("no Redis")),
        committed(),
    ):
        response = member.post(
            f"/api/v1/crm/contacts/{contact.pk}/appointments/", TIMES, format="json"
        )

    assert response.status_code == 201
    assert Appointment.objects.count() == 1


def test_a_job_for_an_appointment_that_is_gone_ends_quietly(tenant, calendar, in_google):
    send_to_google("00000000-0000-0000-0000-000000000000")

    in_google.create.assert_not_called()


def test_a_business_without_a_calendar_queues_nothing(contact, member, in_google, committed):
    with patch("apps.appointments.signals.send_to_google.delay") as queue, committed():
        set_up(member, contact)

    queue.assert_not_called()


def test_the_same_account_in_other_capitals_is_the_same_calendar(
    contact, member, sent, in_google, calendar, committed
):
    calendar.email = "Agenda@Acme.test"
    calendar.save()

    with committed():
        member.patch(appointment_url(contact, sent), {"note": "Control"}, format="json")

    in_google.create.assert_not_called()
    in_google.update.assert_called_once()


def test_a_job_queued_before_disconnecting_the_calendar_sends_nothing(
    tenant, contact, member, calendar, in_google
):
    # Saved but not committed yet: the job is still to run
    appointment_id = set_up(member, contact)
    admin = client_for(add_member(tenant, "admin@acme.test", Membership.Role.ADMIN))
    with patch("requests.post"):
        assert admin.delete("/api/v1/crm/appointments/calendar/").status_code == 200

    send_to_google(appointment_id)

    for call in (in_google.create, in_google.update, in_google.delete):
        call.assert_not_called()
