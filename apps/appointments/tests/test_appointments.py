"""
The appointments of a contact: a member of the business creates them with a start, an end and a
note, and lists the ones of a contact.
"""

import uuid
from datetime import UTC, datetime

import pytest
from rest_framework.test import APIClient
from wanps.messaging.models import App

from apps.appointments.models import Appointment
from apps.channels.tests.test_manage_accounts import add_account
from apps.conversations.tests.test_inbox import add_message
from apps.crm.models import Contact
from apps.tenants.models import Membership, Tenant
from apps.tenants.tests.helpers import add_member, client_for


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


def appointments_url(contact):
    return f"/api/v1/crm/contacts/{contact.pk}/appointments/"


@pytest.mark.parametrize("role", Membership.Role.values)
def test_any_member_creates_an_appointment_and_the_answer_shows_it(tenant, contact, role):
    membership = add_member(tenant, "member@acme.test", role, first_name="Eva", last_name="Rojas")
    member = client_for(membership)

    response = member.post(
        appointments_url(contact),
        {
            "starts_at": "2030-05-06T15:00:00Z",
            "ends_at": "2030-05-06T15:45:00Z",
            "note": "Limpieza dental",
        },
        format="json",
    )

    assert response.status_code == 201
    appointment = response.data["data"]
    assert appointment["id"]
    assert datetime.fromisoformat(appointment["starts_at"]) == datetime(
        2030, 5, 6, 15, 0, tzinfo=UTC
    )
    assert datetime.fromisoformat(appointment["ends_at"]) == datetime(
        2030, 5, 6, 15, 45, tzinfo=UTC
    )
    assert appointment["note"] == "Limpieza dental"
    assert appointment["created_by"] == {"id": str(membership.user_id), "name": "Eva Rojas"}


def book(member, contact, **fields):
    body = {"starts_at": "2030-05-06T15:00:00Z", "ends_at": "2030-05-06T15:45:00Z", **fields}
    return member.post(appointments_url(contact), body, format="json")


def test_the_note_is_optional(member, contact):
    response = book(member, contact)

    assert response.status_code == 201
    assert response.data["data"]["note"] == ""


@pytest.mark.parametrize("ends_at", ["2030-05-06T15:00:00Z", "2030-05-06T14:59:00Z"])
def test_an_end_that_is_not_after_the_start_is_rejected_and_nothing_is_saved(
    member, contact, ends_at
):
    response = book(member, contact, ends_at=ends_at)

    assert response.status_code == 400
    assert "ends_at" in response.data["errors"]
    assert Appointment.objects.count() == 0


@pytest.mark.parametrize("missing", ["starts_at", "ends_at"])
def test_an_appointment_without_a_start_or_an_end_is_rejected(member, contact, missing):
    body = {"starts_at": "2030-05-06T15:00:00Z", "ends_at": "2030-05-06T15:45:00Z"}
    del body[missing]

    response = member.post(appointments_url(contact), body, format="json")

    assert response.status_code == 400
    assert missing in response.data["errors"]
    assert Appointment.objects.count() == 0


def test_a_contact_of_another_business_is_not_found_and_nothing_is_saved(meta_app, member):
    rival = Tenant.objects.create(name="Rival Clinic")
    add_message(add_account(rival, meta_app, "222"), "593990000009", "Hola", contact_name="Zoe")
    theirs = Contact.objects.get(tenant=rival)

    assert book(member, theirs).status_code == 404
    assert Appointment.objects.count() == 0


def test_a_contact_that_does_not_exist_or_is_deleted_is_not_found(member, contact):
    deleted = contact
    deleted.delete()
    nobody = type("Nobody", (), {"pk": uuid.uuid4()})

    assert book(member, deleted).status_code == 404
    assert book(member, nobody).status_code == 404
    assert Appointment.objects.count() == 0


def test_an_appointment_that_already_happened_is_saved(member, contact):
    response = book(
        member, contact, starts_at="2020-01-02T10:00:00Z", ends_at="2020-01-02T10:30:00Z"
    )

    assert response.status_code == 201


def test_two_appointments_at_the_same_time_are_both_saved(member, contact):
    first = book(member, contact)
    second = book(member, contact, note="Otra persona")

    assert (first.status_code, second.status_code) == (201, 201)
    assert Appointment.objects.count() == 2


def test_somebody_who_is_not_logged_in_or_not_in_the_business_cannot_create_one(tenant, contact):
    outsider = add_member(Tenant.objects.create(name="Rival Clinic"), "y@rival.test", "agent")
    not_a_member = client_for(outsider)
    # Asking to work in a business that is not theirs
    not_a_member.credentials(
        HTTP_AUTHORIZATION=not_a_member._credentials["HTTP_AUTHORIZATION"],
        HTTP_X_TENANT_ID=str(tenant.pk),
    )

    assert APIClient().post(appointments_url(contact), {}, format="json").status_code == 401
    assert book(not_a_member, contact).status_code == 404
    assert Appointment.objects.count() == 0


def listed(member, contact, query=""):
    response = member.get(f"{appointments_url(contact)}{query}")
    assert response.status_code == 200
    return response.data["data"]


def test_the_appointments_of_a_contact_come_ordered_by_start_and_only_its_own(
    meta_app, tenant, member, contact
):
    add_message(add_account(tenant, meta_app, "333"), "593990000002", "Hola", contact_name="Beto")
    someone_else = Contact.objects.exclude(pk=contact.pk).get()
    book(
        member, contact, starts_at="2030-05-08T10:00:00Z", ends_at="2030-05-08T11:00:00Z", note="C"
    )
    book(
        member, contact, starts_at="2030-05-06T10:00:00Z", ends_at="2030-05-06T11:00:00Z", note="A"
    )
    book(
        member, contact, starts_at="2030-05-07T10:00:00Z", ends_at="2030-05-07T11:00:00Z", note="B"
    )
    book(member, someone_else, note="Not for Ana")

    appointments = listed(member, contact)["appointments"]

    assert [appointment["note"] for appointment in appointments] == ["A", "B", "C"]
    assert listed(member, someone_else)["appointments"][0]["note"] == "Not for Ana"


def test_the_appointments_are_paged_and_say_when_there_are_more(member, contact):
    for day in (6, 7, 8):
        book(
            member,
            contact,
            starts_at=f"2030-05-0{day}T10:00:00Z",
            ends_at=f"2030-05-0{day}T11:00:00Z",
            note=str(day),
        )

    first = listed(member, contact, "?limit=2")
    second = listed(member, contact, "?limit=2&offset=2")

    assert [a["note"] for a in first["appointments"]] == ["6", "7"]
    assert first["has_more"] is True
    assert [a["note"] for a in second["appointments"]] == ["8"]
    assert second["has_more"] is False


def test_the_appointments_of_a_contact_of_another_business_are_not_found(meta_app, member):
    rival = Tenant.objects.create(name="Rival Clinic")
    add_message(add_account(rival, meta_app, "222"), "593990000009", "Hola", contact_name="Zoe")
    theirs = Contact.objects.get(tenant=rival)
    their_admin = client_for(add_member(rival, "boss@rival.test", Membership.Role.ADMIN))
    book(their_admin, theirs, note="Secreto del rival")

    assert member.get(appointments_url(theirs)).status_code == 404


def test_the_appointments_pass_to_the_contact_that_stays_when_two_are_merged(
    meta_app, tenant, member, contact
):
    add_message(add_account(tenant, meta_app, "333"), "593990000002", "Hola", contact_name="Ana P")
    absorbed = Contact.objects.exclude(pk=contact.pk).get()
    book(member, contact, note="De la que queda")
    book(
        member,
        absorbed,
        starts_at="2030-05-07T10:00:00Z",
        ends_at="2030-05-07T11:00:00Z",
        note="De la que se va",
    )

    merged = member.post(
        f"/api/v1/crm/contacts/{contact.pk}/merge/", {"contact": str(absorbed.pk)}, format="json"
    )

    assert merged.status_code == 200
    notes = [a["note"] for a in listed(member, contact)["appointments"]]
    assert notes == ["De la que queda", "De la que se va"]


def test_a_note_longer_than_5000_characters_is_rejected_and_one_of_5000_is_saved(member, contact):
    too_long = book(member, contact, note="a" * 5001)
    just_fits = book(member, contact, note="a" * 5000)

    assert too_long.status_code == 400
    assert "note" in too_long.data["errors"]
    assert just_fits.status_code == 201
    assert Appointment.objects.count() == 1


def appointment_url(contact, appointment_id):
    return f"{appointments_url(contact)}{appointment_id}/"


def booked(member, contact, **fields):
    response = book(member, contact, note="Limpieza", **fields)
    assert response.status_code == 201
    return response.data["data"]["id"]


def only_appointment(member, contact):
    [appointment] = listed(member, contact)["appointments"]
    return appointment


def when(appointment, field):
    return datetime.fromisoformat(appointment[field])


@pytest.mark.parametrize("role", Membership.Role.values)
def test_any_member_moves_an_appointment_and_the_list_shows_the_new_values(
    tenant, member, contact, role
):
    appointment_id = booked(member, contact)
    other = client_for(add_member(tenant, "other@acme.test", role))

    response = other.patch(
        appointment_url(contact, appointment_id),
        {
            "starts_at": "2030-06-01T09:00:00Z",
            "ends_at": "2030-06-01T09:30:00Z",
            "note": "Control",
        },
        format="json",
    )

    assert response.status_code == 200
    appointment = only_appointment(member, contact)
    assert when(appointment, "starts_at") == datetime(2030, 6, 1, 9, 0, tzinfo=UTC)
    assert when(appointment, "ends_at") == datetime(2030, 6, 1, 9, 30, tzinfo=UTC)
    assert appointment["note"] == "Control"


def test_only_what_is_sent_changes(member, contact):
    appointment_id = booked(member, contact)

    response = member.patch(
        appointment_url(contact, appointment_id), {"note": "Control"}, format="json"
    )

    assert response.status_code == 200
    appointment = only_appointment(member, contact)
    assert appointment["note"] == "Control"
    assert when(appointment, "starts_at") == datetime(2030, 5, 6, 15, 0, tzinfo=UTC)
    assert when(appointment, "ends_at") == datetime(2030, 5, 6, 15, 45, tzinfo=UTC)


@pytest.mark.parametrize(
    "change",
    [
        {"starts_at": "2030-05-06T15:45:00Z"},
        {"ends_at": "2030-05-06T15:00:00Z"},
        {"starts_at": "2030-05-07T10:00:00Z", "ends_at": "2030-05-07T09:00:00Z"},
    ],
)
def test_a_change_that_leaves_the_end_not_after_the_start_changes_nothing(member, contact, change):
    appointment_id = booked(member, contact)

    response = member.patch(appointment_url(contact, appointment_id), change, format="json")

    assert response.status_code == 400
    assert "ends_at" in response.data["errors"]
    appointment = only_appointment(member, contact)
    assert when(appointment, "starts_at") == datetime(2030, 5, 6, 15, 0, tzinfo=UTC)
    assert when(appointment, "ends_at") == datetime(2030, 5, 6, 15, 45, tzinfo=UTC)


def cancel(member, contact, appointment_id):
    return member.post(f"{appointment_url(contact, appointment_id)}cancel/")


@pytest.mark.parametrize("role", Membership.Role.values)
def test_any_member_cancels_an_appointment_and_it_stays_marked_in_the_list(
    tenant, member, contact, role
):
    appointment_id = booked(member, contact)
    assert only_appointment(member, contact)["cancelled_at"] is None
    other = client_for(add_member(tenant, "other@acme.test", role))
    before = datetime.now(UTC).replace(microsecond=0)

    response = cancel(other, contact, appointment_id)

    assert response.status_code == 200
    appointment = only_appointment(member, contact)
    assert appointment["id"] == appointment_id
    assert before <= when(appointment, "cancelled_at") <= datetime.now(UTC)


def test_a_cancelled_appointment_cannot_be_changed_or_cancelled_again(member, contact):
    appointment_id = booked(member, contact)
    assert cancel(member, contact, appointment_id).status_code == 200
    cancelled = only_appointment(member, contact)

    changed = member.patch(
        appointment_url(contact, appointment_id), {"note": "Control"}, format="json"
    )
    again = cancel(member, contact, appointment_id)

    assert (changed.status_code, again.status_code) == (400, 400)
    assert "cancelled" in str(changed.data["errors"])
    assert "cancelled" in str(again.data["errors"])
    assert only_appointment(member, contact) == cancelled


def test_the_appointment_of_another_business_is_not_found_and_does_not_change(
    meta_app, member, contact
):
    rival = Tenant.objects.create(name="Rival Clinic")
    add_message(add_account(rival, meta_app, "222"), "593990000009", "Hola", contact_name="Zoe")
    theirs = Contact.objects.get(tenant=rival)
    their_admin = client_for(add_member(rival, "boss@rival.test", Membership.Role.ADMIN))
    appointment_id = booked(their_admin, theirs)
    untouched = only_appointment(their_admin, theirs)

    for url_contact in (theirs, contact):
        url = appointment_url(url_contact, appointment_id)
        assert member.patch(url, {"note": "Mine"}, format="json").status_code == 404
        assert cancel(member, url_contact, appointment_id).status_code == 404
    assert only_appointment(their_admin, theirs) == untouched


def test_the_appointment_of_another_contact_is_not_found_and_does_not_change(
    meta_app, tenant, member, contact
):
    add_message(add_account(tenant, meta_app, "333"), "593990000002", "Hola", contact_name="Beto")
    someone_else = Contact.objects.exclude(pk=contact.pk).get()
    appointment_id = booked(member, someone_else)
    untouched = only_appointment(member, someone_else)

    url = appointment_url(contact, appointment_id)
    assert member.patch(url, {"note": "Wrong contact"}, format="json").status_code == 404
    assert cancel(member, contact, appointment_id).status_code == 404
    assert only_appointment(member, someone_else) == untouched


def test_an_appointment_that_already_happened_can_be_moved_and_cancelled(member, contact):
    appointment_id = booked(
        member, contact, starts_at="2020-01-02T10:00:00Z", ends_at="2020-01-02T10:30:00Z"
    )

    moved = member.patch(
        appointment_url(contact, appointment_id),
        {"starts_at": "2020-01-03T10:00:00Z", "ends_at": "2020-01-03T10:30:00Z"},
        format="json",
    )

    assert moved.status_code == 200
    assert cancel(member, contact, appointment_id).status_code == 200


@pytest.mark.parametrize("field", ["starts_at", "ends_at"])
def test_a_new_appointment_with_a_moment_without_its_time_zone_is_rejected(member, contact, field):
    response = book(member, contact, **{field: "2030-05-06T15:30:00"})

    assert response.status_code == 400
    assert field in response.data["errors"]
    assert Appointment.objects.count() == 0


@pytest.mark.parametrize("field", ["starts_at", "ends_at"])
def test_moving_to_a_moment_without_its_time_zone_is_rejected_and_nothing_changes(
    member, contact, field
):
    appointment = book(member, contact).data["data"]

    response = member.patch(
        f"{appointments_url(contact)}{appointment['id']}/",
        {field: "2030-05-06T15:30:00"},
        format="json",
    )

    assert response.status_code == 400
    assert field in response.data["errors"]
    saved = Appointment.objects.get()
    assert saved.starts_at == datetime(2030, 5, 6, 15, 0, tzinfo=UTC)
    assert saved.ends_at == datetime(2030, 5, 6, 15, 45, tzinfo=UTC)


def test_a_moment_with_the_time_zone_of_the_business_is_saved_as_that_instant(member, contact):
    book(member, contact, starts_at="2030-05-06T10:00:00-05:00", ends_at="2030-05-06T11:00:00-0500")

    saved = Appointment.objects.get()
    assert saved.starts_at == datetime(2030, 5, 6, 15, 0, tzinfo=UTC)
    assert saved.ends_at == datetime(2030, 5, 6, 16, 0, tzinfo=UTC)
