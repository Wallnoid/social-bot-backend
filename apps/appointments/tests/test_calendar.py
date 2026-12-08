"""
The Google Calendar of a business: an admin connects it, every member sees which one it is.
"""

import base64
import json
import time
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

import pytest
from wanps.calendar.models import CalendarConnection

from apps.crm.models import Stage
from apps.crm.tests.test_races import at_the_same_time
from apps.tenants.models import Membership, Tenant
from apps.tenants.tests.helpers import add_member, client_for

CALENDAR_URL = "/api/v1/crm/appointments/calendar/"
START_URL = f"{CALENDAR_URL}google/start/"
FINISH_URL = f"{CALENDAR_URL}google/finish/"
NOT_CONNECTED = {"connected": False, "email": None}


@pytest.fixture(autouse=True)
def google_client(settings):
    settings.WANPS_GOOGLE_CLIENT_ID = "client-id"
    settings.WANPS_GOOGLE_CLIENT_SECRET = "client-secret"
    settings.FRONTEND_URL = "https://app.example.test"


@pytest.fixture
def tenant(db):
    return Tenant.objects.create(name="Acme Dental")


@pytest.fixture
def admin(tenant):
    return client_for(add_member(tenant, "admin@acme.test", Membership.Role.ADMIN))


def seen_by(member):
    response = member.get(CALENDAR_URL)
    assert response.status_code == 200
    return response.data["data"]


@pytest.mark.parametrize("role", Membership.Role.values)
def test_any_member_sees_that_a_business_without_calendar_is_not_connected(tenant, role):
    member = client_for(add_member(tenant, "any@acme.test", role))

    assert seen_by(member) == NOT_CONNECTED


def asked_to_google(member):
    """Start a connection and give what the URL of Google asks for."""
    response = member.post(START_URL)
    assert response.status_code == 200
    url = urlsplit(response.data["data"]["authorization_url"])
    assert url.netloc == "accounts.google.com"
    return {name: values[0] for name, values in parse_qs(url.query).items()}


def test_an_admin_starts_and_gets_the_url_of_google_that_returns_to_the_frontend(admin):
    asked = asked_to_google(admin)

    assert asked["redirect_uri"] == "https://app.example.test/calendar/google/callback"
    assert asked["client_id"] == "client-id"
    assert asked["state"]


def test_a_frontend_url_ending_in_a_slash_gives_the_same_return_page(admin, settings):
    settings.FRONTEND_URL = "https://app.example.test/"

    asked = asked_to_google(admin)

    assert asked["redirect_uri"] == "https://app.example.test/calendar/google/callback"


@pytest.mark.parametrize("role", [Membership.Role.AGENT, Membership.Role.SUPERVISOR])
def test_only_an_admin_can_start_or_finish_a_connection(tenant, role):
    other = client_for(add_member(tenant, "other@acme.test", role))

    assert other.post(START_URL).status_code == 403
    body = {"state": "any", "code": "any"}
    assert other.post(FINISH_URL, body, format="json").status_code == 403
    assert seen_by(other) == NOT_CONNECTED


def google_answers(email="agenda@acme.test", refresh_token="secret-refresh", status=200, **changes):
    """What Google answers when the code it returned is exchanged."""
    data = base64.urlsafe_b64encode(json.dumps({"email": email}).encode()).decode().rstrip("=")
    body = {
        "access_token": "secret-access",
        "refresh_token": refresh_token,
        "id_token": f"header.{data}.signature",
        "scope": "openid https://www.googleapis.com/auth/userinfo.email "
        "https://www.googleapis.com/auth/calendar.events.owned "
        "https://www.googleapis.com/auth/calendar.freebusy",
        **changes,
    }
    response = MagicMock(status_code=status, ok=status < 400)
    response.json.return_value = body
    return response


def finish(member, state, answer=None, **returned):
    """Send back what Google returned to the frontend, with Google answering `answer`."""
    body = {"state": state, **(returned or {"code": "the-code"})}
    with patch("requests.post", return_value=answer or google_answers()):
        return member.post(FINISH_URL, body, format="json")


def connect(member, **account):
    response = finish(member, asked_to_google(member)["state"], google_answers(**account))
    assert response.status_code == 200
    return response


@pytest.mark.parametrize("role", Membership.Role.values)
def test_an_admin_connects_and_every_member_sees_which_account_but_no_keys(tenant, admin, role):
    response = connect(admin)

    connected = {"connected": True, "email": "agenda@acme.test"}
    assert response.data["data"] == connected
    member = client_for(add_member(tenant, "reader@acme.test", role))
    assert seen_by(member) == connected
    for answer in (response, member.get(CALENDAR_URL)):
        assert "secret" not in answer.content.decode()


def test_connecting_again_replaces_the_account(admin):
    connect(admin)

    connect(admin, email="new@acme.test", refresh_token="secret-new")

    assert seen_by(admin) == {"connected": True, "email": "new@acme.test"}
    # Nothing of the previous account is left behind
    saved = CalendarConnection.objects.get()
    assert (saved.email, saved.refresh_token) == ("new@acme.test", "secret-new")


def assert_refused(response, code):
    assert response.status_code == 400
    assert response.data["error_codes"] == {"non_field_errors": [code]}
    assert response.data["errors"]["non_field_errors"][0]


CONNECTED = {"connected": True, "email": "agenda@acme.test"}


def test_cancelling_in_google_says_why_and_changes_nothing(admin):
    connect(admin)

    response = finish(admin, asked_to_google(admin)["state"], error="access_denied")

    assert_refused(response, "cancelled")
    assert seen_by(admin) == CONNECTED


@pytest.mark.parametrize(
    "answer, code",
    [
        (google_answers(email="new@acme.test", scope="openid"), "missing_permissions"),
        (google_answers(status=400, error="invalid_grant"), "rejected"),
        (google_answers(status=503), "unavailable"),
    ],
)
def test_a_permission_that_fails_says_why_and_keeps_the_previous_calendar(admin, answer, code):
    connect(admin)

    response = finish(admin, asked_to_google(admin)["state"], answer)

    assert_refused(response, code)
    assert seen_by(admin) == CONNECTED


def test_an_attempt_that_expired_is_refused(admin):
    # Started eleven minutes ago: the signature of the attempt carries its time
    with patch("django.core.signing.time.time", return_value=time.time() - 11 * 60):
        state = asked_to_google(admin)["state"]

    assert_refused(finish(admin, state), "expired_attempt")
    assert seen_by(admin) == NOT_CONNECTED


def test_an_attempt_of_another_business_is_refused(admin):
    rival = Tenant.objects.create(name="Rival Clinic")
    rival_admin = client_for(add_member(rival, "admin@rival.test", Membership.Role.ADMIN))
    state = asked_to_google(rival_admin)["state"]

    assert_refused(finish(admin, state), "expired_attempt")
    assert seen_by(admin) == NOT_CONNECTED
    assert seen_by(rival_admin) == NOT_CONNECTED


def test_without_a_google_client_starting_says_it_is_not_set_up(admin, settings):
    settings.WANPS_GOOGLE_CLIENT_ID = ""

    assert_refused(admin.post(START_URL), "not_configured")


@pytest.mark.django_db(transaction=True)
def test_two_connections_that_finish_at_once_leave_one(admin):
    states = [asked_to_google(admin)["state"] for _ in range(2)]

    def send(state):
        return admin.post(FINISH_URL, {"state": state, "code": "the-code"}, format="json")

    # Patched around both: patching in each thread at once would leave Google half patched
    with patch("requests.post", return_value=google_answers()):
        one, other = at_the_same_time(lambda: send(states[0]), lambda: send(states[1]))

    assert (one.status_code, other.status_code) == (200, 200)
    assert CalendarConnection.objects.count() == 1
    assert seen_by(admin) == CONNECTED


def test_deleting_a_business_for_good_leaves_none_of_its_google_keys(tenant, admin):
    connect(admin)

    # The stages every business has keep it from being deleted
    Stage.all_objects.filter(tenant=tenant).delete()
    Tenant.all_objects.filter(pk=tenant.pk).delete()

    assert not CalendarConnection.objects.exists()
