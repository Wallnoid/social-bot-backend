"""
The free hours of a business: the slots of its working hours that no appointment and no busy time
of its Google Calendar takes.
"""

from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from rest_framework.test import APIClient
from wanps.calendar import google
from wanps.calendar.models import CalendarConnection
from wanps.messaging.models import App

from apps.appointments.models import Appointment, AppointmentSettings, BusinessCalendar
from apps.channels.tests.test_manage_accounts import add_account
from apps.conversations.tests.test_inbox import add_message
from apps.crm.models import Contact
from apps.tenants.models import Membership, Tenant
from apps.tenants.tests.helpers import add_member, client_for

URL = "/api/v1/crm/appointments/free-hours/"
NO_HOURS = {
    day: []
    for day in ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
}
# Two ranges on Monday; the last minutes of Tuesday, up to its midnight
HOURS = {
    **NO_HOURS,
    "monday": [{"start": "09:00", "end": "11:00"}, {"start": "15:00", "end": "16:00"}],
    "tuesday": [{"start": "22:00", "end": "24:00"}],
}
# Ecuador is five hours behind UTC all year, so a Monday of 2030 starts at 05:00 UTC
MONDAY = "2030-05-06T00:00:00-05:00"
TUESDAY = "2030-05-07T00:00:00-05:00"
WEDNESDAY = "2030-05-08T00:00:00-05:00"


def utc(day, hour, minute=0):
    return datetime(2030, 5, day, hour, minute, tzinfo=UTC)


# Monday 09:00, 09:45 and 15:00 in Ecuador
MONDAY_SLOTS = [
    (utc(6, 14, 0), utc(6, 14, 45)),
    (utc(6, 14, 45), utc(6, 15, 30)),
    (utc(6, 20, 0), utc(6, 20, 45)),
]


@pytest.fixture(autouse=True)
def zone(settings):
    settings.BUSINESS_TIME_ZONE = "America/Guayaquil"


@pytest.fixture
def tenant(db):
    return Tenant.objects.create(name="Acme Dental")


@pytest.fixture
def hours(tenant):
    return AppointmentSettings.objects.create(tenant=tenant, hours=HOURS, appointment_minutes=45)


@pytest.fixture
def member(tenant):
    return client_for(add_member(tenant, "member@acme.test", Membership.Role.AGENT))


@pytest.fixture
def busy_in_google():
    with patch("wanps.calendar.google.busy_times", return_value=[]) as busy_times:
        yield busy_times


def contact_of(tenant, phone="593990000001"):
    app, _ = App.objects.get_or_create(
        name="Social Bot", defaults={"app_secret": "app-secret", "verify_token": "verify"}
    )
    add_message(add_account(tenant, app, phone[-3:]), phone, "Hola", contact_name="Ana")
    return Contact.objects.get(tenant=tenant)


@pytest.fixture
def contact(tenant):
    return contact_of(tenant)


def book(tenant, contact, starts_at, ends_at, **kwargs):
    return Appointment.objects.create(
        tenant=tenant, contact=contact, starts_at=starts_at, ends_at=ends_at, **kwargs
    )


def connect_calendar(tenant):
    connection = CalendarConnection.objects.create(
        email="agenda@acme.test", refresh_token="refresh-1"
    )
    BusinessCalendar.objects.create(tenant=tenant, connection=connection)
    return connection


def ask(member, since=MONDAY, until=TUESDAY):
    return member.get(URL, {"from": since, "to": until})


def free(response):
    assert response.status_code == 200
    return [
        (datetime.fromisoformat(one["starts_at"]), datetime.fromisoformat(one["ends_at"]))
        for one in response.data["data"]["slots"]
    ]


def test_the_slots_run_from_the_start_of_each_working_range_in_the_time_zone_of_the_business(
    hours, member
):
    # The last slot of Monday does not fit in its range; Tuesday ends at its midnight
    assert free(ask(member, MONDAY, WEDNESDAY)) == [
        *MONDAY_SLOTS,
        (utc(8, 3, 0), utc(8, 3, 45)),
        (utc(8, 3, 45), utc(8, 4, 30)),
    ]


def test_slots_that_already_started_are_not_free(hours, member):
    # Monday 09:30 in Ecuador
    with patch("django.utils.timezone.now", return_value=utc(6, 14, 30)):
        response = ask(member)

    assert free(response) == MONDAY_SLOTS[1:]


def test_an_active_appointment_takes_its_slots_but_a_cancelled_one_or_another_business_does_not(
    tenant, hours, member, contact
):
    book(tenant, contact, utc(6, 14, 15), utc(6, 14, 45))
    # Cancelled: free again
    book(tenant, contact, utc(6, 20, 0), utc(6, 20, 45), cancelled_at=utc(1, 0))
    other = Tenant.objects.create(name="Other")
    book(other, contact_of(other, "593990000002"), utc(6, 15, 0), utc(6, 15, 30))

    # The one that ends where a slot starts leaves that slot free
    assert free(ask(member)) == MONDAY_SLOTS[1:]


@pytest.mark.parametrize("role", Membership.Role.values)
def test_any_member_reads_the_free_hours(tenant, hours, role):
    member = client_for(add_member(tenant, f"{role}@acme.test", role))

    assert free(ask(member)) == MONDAY_SLOTS


def test_without_signing_in_nobody_reads_them(hours):
    assert APIClient().get(URL, {"from": MONDAY, "to": TUESDAY}).status_code == 401


def test_the_busy_times_of_google_take_their_slots_too(tenant, hours, member, busy_in_google):
    connection = connect_calendar(tenant)
    # A meeting put in Google by hand, which Social Bot does not know
    busy_in_google.return_value = [google.Busy(utc(6, 14, 30), utc(6, 14, 50))]

    response = ask(member)

    assert free(response) == MONDAY_SLOTS[2:]
    assert response.data["data"]["google_failed"] is False
    since, until = busy_in_google.call_args.args[1:]
    assert busy_in_google.call_args.args[0] == connection
    assert (since, until) == (utc(6, 5), utc(7, 5))


def test_without_a_calendar_it_is_worked_out_without_google(
    tenant, hours, member, busy_in_google, contact
):
    book(tenant, contact, utc(6, 14, 0), utc(6, 14, 45))

    response = ask(member)

    assert free(response) == MONDAY_SLOTS[1:]
    assert response.data["data"]["google_failed"] is False
    busy_in_google.assert_not_called()


@pytest.mark.parametrize("code", ["unavailable", "rejected"])
def test_with_google_failing_it_answers_with_the_appointments_and_says_google_failed(
    tenant, hours, member, busy_in_google, contact, code
):
    connect_calendar(tenant)
    busy_in_google.side_effect = google.GoogleError(code, "Google failed.")
    book(tenant, contact, utc(6, 14, 0), utc(6, 14, 45))

    response = ask(member)

    assert free(response) == MONDAY_SLOTS[1:]
    assert response.data["data"]["google_failed"] is True


def test_with_google_failing_in_any_way_it_still_answers(
    tenant, hours, member, busy_in_google, contact
):
    connect_calendar(tenant)
    # Not a `GoogleError`: a token that cannot be read, for one
    busy_in_google.side_effect = ValueError("cannot decrypt")

    response = ask(member)

    assert free(response) == MONDAY_SLOTS
    assert response.data["data"]["google_failed"] is True


def test_a_business_that_never_set_its_hours_has_no_free_hours(tenant, member):
    response = ask(member)

    assert free(response) == []
    assert response.data["data"]["google_failed"] is False


@pytest.mark.parametrize(
    "since, until",
    [
        # No time zone
        ("2030-05-06T00:00:00", "2030-05-07T00:00:00"),
        # More than the 31 days of the agenda
        ("2030-05-06T00:00:00-05:00", "2030-06-08T00:00:00-05:00"),
        # Ends before it starts
        (TUESDAY, MONDAY),
    ],
)
def test_a_wrong_range_is_rejected(hours, member, since, until):
    assert ask(member, since, until).status_code == 400
