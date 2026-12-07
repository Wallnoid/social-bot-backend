"""
The agenda of a business: every appointment of its contacts between two moments.
"""

import pytest
from wanps.messaging.models import App

from apps.appointments.tests.test_appointments import appointments_url, book
from apps.channels.tests.test_manage_accounts import add_account
from apps.conversations.tests.test_inbox import add_message
from apps.crm.models import Contact
from apps.tenants.models import Membership, Tenant
from apps.tenants.tests.helpers import add_member, client_for

AGENDA_URL = "/api/v1/crm/appointments/"
WEEK = {"from": "2030-05-06T00:00:00Z", "to": "2030-05-13T00:00:00Z"}


@pytest.fixture
def tenant(db):
    return Tenant.objects.create(name="Acme Dental")


@pytest.fixture
def meta_app(db):
    return App.objects.create(name="Social Bot", app_secret="app-secret", verify_token="verify")


@pytest.fixture
def contact(tenant, meta_app):
    add_message(add_account(tenant, meta_app, "111"), "593990000001", "Hola", contact_name="Ana")
    return Contact.objects.get()


@pytest.fixture
def member(tenant):
    return client_for(add_member(tenant, "member@acme.test", Membership.Role.AGENT))


def other_contact(tenant, meta_app, phone="593990000002", name="Luis"):
    add_message(add_account(tenant, meta_app, "222"), phone, "Hola", contact_name=name)
    return Contact.objects.get(external_id=phone)


def agenda(member, **query):
    response = member.get(AGENDA_URL, {**WEEK, **query})
    assert response.status_code == 200
    return response.data["data"]["appointments"]


@pytest.mark.parametrize("role", Membership.Role.values)
def test_any_member_sees_the_agenda_ordered_by_start_with_each_contact(
    tenant, meta_app, contact, role
):
    member = client_for(add_member(tenant, "member@acme.test", role))
    luis = other_contact(tenant, meta_app)
    later = book(
        member, contact, starts_at="2030-05-08T10:00:00Z", ends_at="2030-05-08T11:00:00Z"
    ).data["data"]
    sooner = book(
        member, luis, starts_at="2030-05-07T09:00:00Z", ends_at="2030-05-07T09:30:00Z"
    ).data["data"]

    appointments = agenda(member)

    assert appointments == [
        {**sooner, "contact": {"id": str(luis.pk), "name": "Luis"}},
        {**later, "contact": {"id": str(contact.pk), "name": "Ana"}},
    ]


def test_only_the_appointments_that_overlap_the_asked_time_appear(member, contact):
    for note, starts_at, ends_at in [
        ("ends before", "2030-05-05T22:00:00Z", "2030-05-05T23:00:00Z"),
        ("ends at the start", "2030-05-05T23:00:00Z", "2030-05-06T00:00:00Z"),
        ("crosses the start", "2030-05-05T23:30:00Z", "2030-05-06T00:30:00Z"),
        ("inside", "2030-05-08T10:00:00Z", "2030-05-08T11:00:00Z"),
        ("crosses the end", "2030-05-12T23:30:00Z", "2030-05-13T00:30:00Z"),
        ("starts at the end", "2030-05-13T00:00:00Z", "2030-05-13T01:00:00Z"),
        ("starts after", "2030-05-14T10:00:00Z", "2030-05-14T11:00:00Z"),
    ]:
        book(member, contact, note=note, starts_at=starts_at, ends_at=ends_at)

    notes = [appointment["note"] for appointment in agenda(member)]

    assert notes == ["crosses the start", "inside", "crosses the end"]


def test_a_cancelled_appointment_appears_marked(member, contact):
    appointment = book(member, contact).data["data"]
    member.post(f"{appointments_url(contact)}{appointment['id']}/cancel/")

    (shown,) = agenda(member)

    assert shown["id"] == appointment["id"]
    assert shown["cancelled_at"] is not None


def test_the_name_the_team_wrote_is_the_one_shown(member, contact):
    member.patch(f"/api/v1/crm/contacts/{contact.pk}/", {"name": "Ana Torres"}, format="json")
    book(member, contact)

    (shown,) = agenda(member)

    assert shown["contact"] == {"id": str(contact.pk), "name": "Ana Torres"}


def test_appointments_of_another_business_never_appear(meta_app, member, contact):
    rival = Tenant.objects.create(name="Rival Clinic")
    rival_member = client_for(add_member(rival, "member@rival.test", Membership.Role.ADMIN))
    book(rival_member, other_contact(rival, meta_app), note="of the rival")
    book(member, contact, note="ours")

    assert [appointment["note"] for appointment in agenda(member)] == ["ours"]
    assert [appointment["note"] for appointment in agenda(rival_member)] == ["of the rival"]


@pytest.mark.parametrize("missing", ["from", "to"])
def test_a_request_without_both_moments_is_rejected(member, missing):
    query = {key: value for key, value in WEEK.items() if key != missing}

    response = member.get(AGENDA_URL, query)

    assert response.status_code == 400
    assert missing in response.data["errors"]


@pytest.mark.parametrize("to", ["2030-05-06T00:00:00Z", "2030-05-05T00:00:00Z"])
def test_an_end_that_is_not_after_the_start_is_rejected(member, to):
    response = member.get(AGENDA_URL, {**WEEK, "to": to})

    assert response.status_code == 400
    assert "to" in response.data["errors"]


def test_more_than_31_days_is_rejected_and_31_are_accepted(member):
    # From 2030-05-06, 31 days later is 2030-06-06
    accepted = member.get(AGENDA_URL, {**WEEK, "to": "2030-06-06T00:00:00Z"})
    rejected = member.get(AGENDA_URL, {**WEEK, "to": "2030-06-06T00:00:01Z"})

    assert accepted.status_code == 200
    assert rejected.status_code == 400
    assert "to" in rejected.data["errors"]


@pytest.mark.parametrize("field", ["from", "to"])
def test_a_moment_of_the_agenda_without_its_time_zone_is_rejected(member, field):
    response = member.get(AGENDA_URL, {**WEEK, field: "2030-05-08T10:00:00"})

    assert response.status_code == 400
    assert field in response.data["errors"]
