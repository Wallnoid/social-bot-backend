"""
The appointment settings of a business: its working hours and the length of an appointment.
"""

import pytest

from apps.tenants.models import Membership, Tenant
from apps.tenants.tests.helpers import add_member, client_for

SETTINGS_URL = "/api/v1/crm/appointments/settings/"
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
NO_HOURS = {day: [] for day in DAYS}


@pytest.fixture
def tenant(db):
    return Tenant.objects.create(name="Acme Dental")


@pytest.fixture
def admin(tenant):
    return client_for(add_member(tenant, "admin@acme.test", Membership.Role.ADMIN))


@pytest.fixture
def agent(tenant):
    return client_for(add_member(tenant, "agent@acme.test", Membership.Role.AGENT))


def read(member):
    response = member.get(SETTINGS_URL)
    assert response.status_code == 200
    return response.data["data"]


def test_a_business_that_never_set_them_gets_every_day_empty_and_no_length(agent):
    assert read(agent) == {"hours": NO_HOURS, "appointment_minutes": None}


# A lunch break on Monday, a morning on Saturday, closed the rest
WEEK = {
    **NO_HOURS,
    "monday": [{"start": "09:00", "end": "13:00"}, {"start": "15:00", "end": "18:00"}],
    "saturday": [{"start": "08:30", "end": "12:00"}],
}


def save(member, hours=WEEK, appointment_minutes=30):
    body = {"hours": hours, "appointment_minutes": appointment_minutes}
    return member.put(SETTINGS_URL, body, format="json")


@pytest.mark.parametrize("role", Membership.Role.values)
def test_an_admin_saves_them_and_any_member_reads_them_back(tenant, admin, role):
    response = save(admin)

    assert response.status_code == 200
    saved = {"hours": WEEK, "appointment_minutes": 30}
    assert response.data["data"] == saved
    assert read(client_for(add_member(tenant, "reader@acme.test", role))) == saved


def test_saving_again_replaces_everything(admin):
    save(admin)
    tuesday = {**NO_HOURS, "tuesday": [{"start": "10:00", "end": "11:00"}]}

    save(admin, hours=tuesday, appointment_minutes=45)

    assert read(admin) == {"hours": tuesday, "appointment_minutes": 45}


def test_each_business_has_its_own_settings(admin):
    rival = Tenant.objects.create(name="Rival Clinic")
    rival_admin = client_for(add_member(rival, "admin@rival.test", Membership.Role.ADMIN))
    save(admin)

    assert read(rival_admin) == {"hours": NO_HOURS, "appointment_minutes": None}
    save(rival_admin, hours=NO_HOURS, appointment_minutes=60)
    assert read(admin) == {"hours": WEEK, "appointment_minutes": 30}


def assert_rejected_and_nothing_changes(admin, field, **change):
    save(admin)

    response = save(admin, **change)

    assert response.status_code == 400
    assert field in response.data["errors"]
    assert read(admin) == {"hours": WEEK, "appointment_minutes": 30}


@pytest.mark.parametrize(
    "ranges",
    [
        # One starts before the other ends, in both orders, inside it, and twice the same
        [("09:00", "13:00"), ("12:59", "18:00")],
        [("12:59", "18:00"), ("09:00", "13:00")],
        [("09:00", "18:00"), ("10:00", "11:00")],
        [("09:00", "13:00"), ("09:00", "13:00")],
    ],
)
def test_overlapping_ranges_are_rejected_and_nothing_changes(admin, ranges):
    friday = [{"start": start, "end": end} for start, end in ranges]

    assert_rejected_and_nothing_changes(admin, "hours", hours={**NO_HOURS, "friday": friday})


def test_ranges_that_only_touch_are_accepted(admin):
    friday = [{"start": "13:00", "end": "18:00"}, {"start": "09:00", "end": "13:00"}]

    assert save(admin, hours={**NO_HOURS, "friday": friday}).status_code == 200
    assert read(admin)["hours"]["friday"] == friday


@pytest.mark.parametrize("start, end", [("09:00", "09:00"), ("18:00", "09:00")])
def test_a_range_that_does_not_end_after_it_starts_is_rejected(admin, start, end):
    friday = [{"start": start, "end": end}]

    assert_rejected_and_nothing_changes(admin, "hours", hours={**NO_HOURS, "friday": friday})


@pytest.mark.parametrize("minutes, status", [(4, 400), (5, 200), (480, 200), (481, 400)])
def test_the_length_goes_from_5_to_480_minutes(admin, minutes, status):
    save(admin)

    response = save(admin, appointment_minutes=minutes)

    assert response.status_code == status
    assert read(admin)["appointment_minutes"] == (minutes if status == 200 else 30)


@pytest.mark.parametrize("role", [Membership.Role.AGENT, Membership.Role.SUPERVISOR])
def test_a_member_who_is_not_an_admin_cannot_save(tenant, admin, role):
    other = client_for(add_member(tenant, "other@acme.test", role))
    save(admin)

    response = save(other, hours=NO_HOURS, appointment_minutes=60)

    assert response.status_code == 403
    assert read(admin) == {"hours": WEEK, "appointment_minutes": 30}


@pytest.mark.parametrize(
    "field, body",
    [
        ("hours", {"appointment_minutes": 60}),
        ("hours", {"hours": {"monday": []}, "appointment_minutes": 60}),
        ("appointment_minutes", {"hours": NO_HOURS}),
        ("appointment_minutes", {"hours": NO_HOURS, "appointment_minutes": None}),
    ],
)
def test_a_body_without_a_day_or_the_length_is_rejected(admin, field, body):
    save(admin)

    response = admin.put(SETTINGS_URL, body, format="json")

    assert response.status_code == 400
    assert field in response.data["errors"]
    assert read(admin) == {"hours": WEEK, "appointment_minutes": 30}


def test_a_range_can_end_at_midnight(admin):
    friday = [{"start": "00:00", "end": "09:00"}, {"start": "18:00", "end": "24:00"}]

    assert save(admin, hours={**NO_HOURS, "friday": friday}).status_code == 200
    assert read(admin)["hours"]["friday"] == friday


@pytest.mark.parametrize(
    "ranges",
    [
        # Midnight only ends a day, and the range that reaches it overlaps like any other
        [("24:00", "24:00")],
        [("18:00", "00:00")],
        [("18:00", "24:00"), ("23:00", "23:30")],
    ],
)
def test_a_wrong_range_around_midnight_is_rejected(admin, ranges):
    friday = [{"start": start, "end": end} for start, end in ranges]

    assert_rejected_and_nothing_changes(admin, "hours", hours={**NO_HOURS, "friday": friday})
