"""
Two requests that change the same thing at the same instant, each on its own database connection.
"""

import threading
import time
from uuid import UUID

import pytest
from django.db import connection, transaction
from wanps.messaging.models import App

from apps.appointments.models import Appointment
from apps.channels.tests.test_manage_accounts import add_account
from apps.conversations.tests.test_inbox import add_message
from apps.crm.models import Contact, Note, Stage, lock_contact
from apps.tenants.models import Membership, Tenant
from apps.tenants.tests.helpers import add_member, client_for

pytestmark = pytest.mark.django_db(transaction=True)

CONTACTS_URL = "/api/v1/crm/contacts/"
STAGES_URL = "/api/v1/crm/stages/"


def waiting_for_a_lock():
    """How many connections are waiting for a lock."""
    with connection.cursor() as cursor:
        # The activity is cached for the whole transaction unless it is cleared
        cursor.execute("SELECT pg_stat_clear_snapshot()")
        cursor.execute(
            "SELECT count(*) FROM pg_stat_activity "
            "WHERE datname = current_database() AND wait_event_type = 'Lock'"
        )
        return cursor.fetchone()[0]


def at_the_same_time(first, second):
    """
    Run `first` and, before it commits, `second` on another connection until it ends or has to
    wait for `first`. Then `first` commits. Returns what each one answered.
    """
    outcome = {}

    def run():
        try:
            outcome["answer"] = second()
        except BaseException as error:
            outcome["error"] = error
        finally:
            connection.close()

    thread = threading.Thread(target=run)
    with transaction.atomic():
        first_answer = first()
        thread.start()
        deadline = time.monotonic() + 15
        while thread.is_alive() and not waiting_for_a_lock():
            assert time.monotonic() < deadline, "The second request neither ended nor waited"
            time.sleep(0.05)
    thread.join(15)
    assert not thread.is_alive()
    if "error" in outcome:
        raise outcome["error"]
    return first_answer, outcome["answer"]


def queued_behind(hold, *requests):
    """
    Take a lock with `hold`, send each of the `requests` on its own connection once the one before
    is waiting, and release the lock. Returns what each one answered.
    """
    outcomes = [{} for _ in requests]

    def run(request, outcome):
        try:
            outcome["answer"] = request()
        except BaseException as error:
            outcome["error"] = error
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=pair) for pair in zip(requests, outcomes, strict=True)]
    with transaction.atomic():
        hold()
        for waiting, thread in enumerate(threads, start=1):
            thread.start()
            deadline = time.monotonic() + 15
            while waiting_for_a_lock() < waiting:
                assert time.monotonic() < deadline, "A request did not wait"
                time.sleep(0.05)
    for thread, outcome in zip(threads, outcomes, strict=True):
        thread.join(15)
        assert not thread.is_alive()
        if "error" in outcome:
            raise outcome["error"]
    return [outcome["answer"] for outcome in outcomes]


@pytest.fixture
def tenant():
    return Tenant.objects.create(name="Acme Dental")


@pytest.fixture
def account(tenant):
    app = App.objects.create(name="Social Bot", app_secret="secret", verify_token="verify")
    return add_account(tenant, app, "111")


@pytest.fixture
def admin(tenant):
    return client_for(add_member(tenant, "admin@acme.test", Membership.Role.ADMIN))


@pytest.fixture
def member(tenant):
    return client_for(add_member(tenant, "member@acme.test", Membership.Role.AGENT))


def new_client(account, phone="593990000001", name="Ana"):
    add_message(account, phone, "Hola", contact_name=name)
    return Contact.objects.get(external_id=phone)


def stage_called(tenant, name):
    return Stage.all_objects.get(tenant=tenant, name=name)


def move(member, contact, stage):
    return member.patch(f"{CONTACTS_URL}{contact.pk}/", {"stage": str(stage.pk)}, format="json")


def delete_stage(admin, stage, move_to):
    return admin.delete(f"{STAGES_URL}{stage.pk}/?move_to={move_to.pk}")


def test_moving_a_contact_into_a_stage_being_deleted_is_refused(tenant, account, admin, member):
    contact = new_client(account)
    old, nuevo = stage_called(tenant, "Interesado"), stage_called(tenant, "Nuevo")

    deleted, moved = at_the_same_time(
        lambda: delete_stage(admin, old, nuevo), lambda: move(member, contact, old)
    )

    assert deleted.status_code == 200
    assert moved.status_code == 400
    assert "stage" in moved.data["errors"]
    contact.refresh_from_db()
    assert contact.stage == nuevo


def test_deleting_a_stage_while_a_contact_moves_into_it_takes_the_contact_along(
    tenant, account, admin, member
):
    contact = new_client(account)
    old, nuevo = stage_called(tenant, "Interesado"), stage_called(tenant, "Nuevo")

    moved, deleted = at_the_same_time(
        lambda: move(member, contact, old), lambda: delete_stage(admin, old, nuevo)
    )

    assert moved.status_code == 200
    assert deleted.status_code == 200
    contact.refresh_from_db()
    assert contact.stage == nuevo


def test_a_new_client_arriving_while_the_first_stage_is_deleted_enters_the_next_one(
    tenant, account, admin
):
    first, second = stage_called(tenant, "Nuevo"), stage_called(tenant, "En conversación")

    deleted, contact = at_the_same_time(
        lambda: delete_stage(admin, first, second), lambda: new_client(account)
    )

    assert deleted.status_code == 200
    contact.refresh_from_db()
    assert contact.stage == second


def test_two_stages_created_at_once_get_their_own_positions(tenant, admin):
    def create(name):
        return admin.post(STAGES_URL, {"name": name}, format="json")

    one, other = at_the_same_time(lambda: create("Visita"), lambda: create("Garantía"))

    assert (one.status_code, other.status_code) == (201, 201)
    # The API orders by position without showing it, so two equal ones only show here
    positions = list(Stage.objects.filter(tenant=tenant).values_list("position", flat=True))
    assert len(set(positions)) == len(positions) == 7


TIMES = {"starts_at": "2030-05-06T15:00:00Z", "ends_at": "2030-05-06T15:45:00Z"}


@pytest.fixture
def two_contacts(account, member):
    """The contact that stays and the one that goes, with a note, a tag and an appointment."""
    kept = new_client(account)
    gone = new_client(account, "593990000002", "Luis")
    url = f"{CONTACTS_URL}{gone.pk}/"
    things = {
        "note": member.post(f"{url}notes/", {"text": "Old note"}, format="json").data["data"],
        "tag": member.post(f"{url}tags/", {"name": "VIP"}, format="json").data["data"],
        "appointment": member.post(f"{url}appointments/", TIMES, format="json").data["data"],
    }
    return kept, gone, things


def merge(member, kept, gone):
    return member.post(f"{CONTACTS_URL}{kept.pk}/merge/", {"contact": str(gone.pk)}, format="json")


def write(member, url, things, what):
    note = f"{url}notes/{things['note']['id']}/"
    appointment = f"{url}appointments/{things['appointment']['id']}/"
    requests = {
        "edit the contact": lambda: member.patch(url, {"company": "Acme"}, format="json"),
        "add a note": lambda: member.post(f"{url}notes/", {"text": "New"}, format="json"),
        "edit a note": lambda: member.patch(note, {"text": "Edited"}, format="json"),
        "delete a note": lambda: member.delete(note),
        "add a tag": lambda: member.post(f"{url}tags/", {"name": "New"}, format="json"),
        "remove a tag": lambda: member.delete(f"{url}tags/{things['tag']['id']}/"),
        "add an appointment": lambda: member.post(f"{url}appointments/", TIMES, format="json"),
        "move an appointment": lambda: member.patch(appointment, {"note": "Moved"}, format="json"),
        "cancel an appointment": lambda: member.post(f"{appointment}cancel/"),
    }
    return requests[what]()


def everything_of(contact):
    """What hangs from a contact, as saved."""
    contact = Contact.all_objects.get(pk=contact.pk)
    return {
        "company": contact.company,
        "notes": sorted(note.text for note in Note.objects.filter(contact=contact)),
        "tags": sorted(tag.name for tag in contact.tags.all()),
        "appointments": [
            (appointment.note, appointment.cancelled_at is None)
            for appointment in Appointment.objects.filter(contact=contact)
        ],
    }


# What the contact that goes has before anything is written on it
BEFORE = {"company": "", "notes": ["Old note"], "tags": ["VIP"], "appointments": [("", True)]}


@pytest.mark.parametrize(
    "what",
    [
        "edit the contact",
        "add a note",
        "edit a note",
        "delete a note",
        "add a tag",
        "remove a tag",
        "add an appointment",
        "move an appointment",
        "cancel an appointment",
    ],
)
def test_a_write_on_a_contact_being_merged_away_is_refused(member, two_contacts, what):
    kept, gone, things = two_contacts

    merged, written = at_the_same_time(
        lambda: merge(member, kept, gone),
        lambda: write(member, f"{CONTACTS_URL}{gone.pk}/", things, what),
    )

    assert merged.status_code == 200
    assert written.status_code == 404
    assert everything_of(kept) == BEFORE
    assert everything_of(gone) == {"company": "", "notes": [], "tags": ["VIP"], "appointments": []}


@pytest.mark.parametrize(
    "what, change",
    [
        ("edit the contact", {"company": "Acme"}),
        ("add a note", {"notes": ["New", "Old note"]}),
        ("add a tag", {"tags": ["New", "VIP"]}),
        ("add an appointment", {"appointments": [("", True), ("", True)]}),
    ],
)
def test_a_merge_waits_for_a_write_in_progress_and_takes_it_along(
    member, two_contacts, what, change
):
    kept, gone, things = two_contacts

    written, merged = at_the_same_time(
        lambda: write(member, f"{CONTACTS_URL}{gone.pk}/", things, what),
        lambda: merge(member, kept, gone),
    )

    assert written.status_code in (200, 201)
    assert merged.status_code == 200
    assert everything_of(kept) == {**BEFORE, **change}


def test_merging_while_the_stage_of_the_contact_that_goes_is_deleted_works(
    tenant, admin, member, two_contacts
):
    kept, gone, _ = two_contacts
    old, nuevo = stage_called(tenant, "Interesado"), stage_called(tenant, "Nuevo")
    move(member, gone, old)

    merged, deleted = at_the_same_time(
        lambda: merge(member, kept, gone), lambda: delete_stage(admin, old, nuevo)
    )

    assert (merged.status_code, deleted.status_code) == (200, 200)
    assert not Contact.objects.filter(pk=gone.pk).exists()
    assert Stage.all_objects.get(pk=old.pk).is_deleted


def test_merging_two_contacts_of_a_stage_being_deleted_does_not_deadlock(
    tenant, account, admin, member
):
    old, nuevo = stage_called(tenant, "Interesado"), stage_called(tenant, "Nuevo")
    # A merge locks them by id and a delete of the stage as it finds them: saved the other way round
    second, first = [
        Contact.objects.create(
            id=UUID(int=number),
            tenant=tenant,
            account=account.account,
            external_id=f"59399000000{number}",
            stage=old,
        )
        for number in (2, 1)
    ]
    for contact in (first, second):
        add_message(account, contact.external_id, "Hola")

    merged, deleted = queued_behind(
        lambda: lock_contact(tenant, first.pk),
        lambda: merge(member, first, second),
        lambda: delete_stage(admin, old, nuevo),
    )

    assert (merged.status_code, deleted.status_code) == (200, 200)
    assert Contact.objects.get().stage == nuevo
