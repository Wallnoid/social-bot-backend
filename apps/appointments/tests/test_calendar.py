"""
The Google Calendar of a business: an admin connects it, every member sees which one it is.
"""

import base64
import json
import time
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from wanps.calendar.models import CalendarConnection

from apps.appointments.models import BusinessCalendar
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


REVOKE_URL = "https://oauth2.googleapis.com/revoke"


def withdrawn(status=200):
    return MagicMock(status_code=status, ok=status < 400)


def test_an_admin_disconnects_and_nothing_of_the_calendar_is_left(tenant, admin):
    connect(admin)
    member = client_for(add_member(tenant, "reader@acme.test", Membership.Role.AGENT))

    with patch("requests.post", return_value=withdrawn()) as google:
        response = admin.delete(CALENDAR_URL)

    assert response.status_code == 200
    assert response.data["data"] == NOT_CONNECTED
    assert seen_by(member) == NOT_CONNECTED
    # Google was told to withdraw the permission of the saved key
    assert google.call_args.args == (REVOKE_URL,)
    assert google.call_args.kwargs["data"] == {"token": "secret-refresh"}
    # Deleted for good, not only marked as deleted: neither the link nor the key stay
    assert not CalendarConnection.objects.exists()
    assert not BusinessCalendar.all_objects.exists()


@pytest.mark.parametrize("account", ["agenda@acme.test", "new@acme.test"])
def test_after_disconnecting_the_admin_connects_again_with_the_same_account_or_another(
    admin, account
):
    connect(admin)
    with patch("requests.post", return_value=withdrawn()):
        assert admin.delete(CALENDAR_URL).status_code == 200
    assert seen_by(admin) == NOT_CONNECTED

    connect(admin, email=account)

    assert seen_by(admin) == {"connected": True, "email": account}
    assert CalendarConnection.objects.count() == 1


@pytest.mark.parametrize("role", [Membership.Role.AGENT, Membership.Role.SUPERVISOR])
def test_only_an_admin_can_disconnect_it(tenant, admin, role):
    connect(admin)
    other = client_for(add_member(tenant, "other@acme.test", role))

    with patch("requests.post") as google:
        response = other.delete(CALENDAR_URL)

    assert response.status_code == 403
    google.assert_not_called()
    assert seen_by(other) == CONNECTED


@pytest.mark.parametrize(
    "result",
    [withdrawn(status=503), withdrawn(status=403), requests.Timeout(), ValueError("unexpected")],
)
def test_with_google_failing_it_is_disconnected_all_the_same(admin, result):
    connect(admin)
    kwargs = {"side_effect": result} if isinstance(result, Exception) else {"return_value": result}

    with patch("requests.post", **kwargs):
        response = admin.delete(CALENDAR_URL)

    assert response.status_code == 200
    assert response.data["data"] == NOT_CONNECTED
    assert not CalendarConnection.objects.exists()
    assert not BusinessCalendar.all_objects.exists()


def test_disconnecting_a_business_without_a_calendar_says_not_connected(admin):
    with patch("requests.post") as google:
        response = admin.delete(CALENDAR_URL)

    assert response.status_code == 200
    assert response.data["data"] == NOT_CONNECTED
    google.assert_not_called()


def google_for(answer=None):
    """Google for a whole flow: it gives `answer` to a code and accepts every withdrawal."""

    def post(url, **kwargs):
        return withdrawn() if url == REVOKE_URL else answer or google_answers()

    return patch("requests.post", side_effect=post)


def keys_withdrawn(google):
    return [one.kwargs["data"]["token"] for one in google.call_args_list if one.args == (REVOKE_URL,)]


def another_business_admin():
    rival = Tenant.objects.create(name="Rival Clinic")
    return client_for(add_member(rival, "admin@rival.test", Membership.Role.ADMIN))


def test_an_account_another_business_uses_keeps_its_permission_until_the_last_one_leaves(admin):
    rival_admin = another_business_admin()
    connect(admin)
    # The same account, however Google writes it
    connect(rival_admin, email="Agenda@acme.test", refresh_token="secret-rival")

    with google_for() as google:
        assert admin.delete(CALENDAR_URL).status_code == 200
    assert keys_withdrawn(google) == []
    assert seen_by(admin) == NOT_CONNECTED
    assert seen_by(rival_admin)["connected"]

    with google_for() as google:
        assert rival_admin.delete(CALENDAR_URL).status_code == 200
    assert keys_withdrawn(google) == ["secret-rival"]


def connect_new_account(admin):
    state = asked_to_google(admin)["state"]
    with google_for(google_answers(email="new@acme.test", refresh_token="secret-new")) as google:
        response = admin.post(FINISH_URL, {"state": state, "code": "the-code"}, format="json")
    assert response.status_code == 200
    return google


def test_changing_the_account_withdraws_the_permission_of_the_previous_one(admin):
    connect(admin)

    google = connect_new_account(admin)

    assert keys_withdrawn(google) == ["secret-refresh"]
    assert seen_by(admin) == {"connected": True, "email": "new@acme.test"}


def test_connecting_the_same_account_again_withdraws_nothing(admin):
    connect(admin)
    state = asked_to_google(admin)["state"]

    with google_for(google_answers(refresh_token="secret-new")) as google:
        admin.post(FINISH_URL, {"state": state, "code": "the-code"}, format="json")

    assert keys_withdrawn(google) == []


def test_changing_an_account_another_business_uses_withdraws_nothing(admin):
    connect(another_business_admin(), refresh_token="secret-rival")
    connect(admin)

    google = connect_new_account(admin)

    assert keys_withdrawn(google) == []


def test_the_account_changes_even_if_the_previous_permission_cannot_be_withdrawn(admin):
    connect(admin)
    state = asked_to_google(admin)["state"]
    answer = google_answers(email="new@acme.test")

    def post(url, **kwargs):
        if url == REVOKE_URL:
            raise requests.Timeout()
        return answer

    with patch("requests.post", side_effect=post):
        response = admin.post(FINISH_URL, {"state": state, "code": "the-code"}, format="json")

    assert response.status_code == 200
    assert seen_by(admin) == {"connected": True, "email": "new@acme.test"}


@pytest.mark.django_db(transaction=True)
def test_disconnecting_while_the_calendar_is_being_connected_withdraws_the_new_permission(admin):
    connect(admin)
    state = asked_to_google(admin)["state"]

    with google_for(google_answers(email="new@acme.test", refresh_token="secret-new")) as google:
        connected, disconnected = at_the_same_time(
            lambda: admin.post(FINISH_URL, {"state": state, "code": "the-code"}, format="json"),
            lambda: admin.delete(CALENDAR_URL),
        )

    assert (connected.status_code, disconnected.status_code) == (200, 200)
    assert "secret-new" in keys_withdrawn(google)
    assert seen_by(admin) == NOT_CONNECTED
