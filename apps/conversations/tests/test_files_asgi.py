"""
A saved file through the server that is really used (ASGI): it is sent while it is read, never
loaded whole first.
"""

from unittest.mock import patch

import pytest
from asgiref.sync import async_to_sync
from asgiref.testing import ApplicationCommunicator
from django.core.files.storage import default_storage
from wanps.messaging.models import App

from apps.channels.tests.test_manage_accounts import add_account
from apps.conversations.tests.test_files import (
    add_file_message,
    file_url,
    meta_gives,
    open_file,
    whatsapp_file,
)
from apps.tenants.models import Membership, Tenant
from apps.tenants.tests.helpers import add_member, client_for
from config.asgi import application

# The request runs in another thread, as in test_realtime.py
pytestmark = pytest.mark.django_db(transaction=True)

# Several times the 64 KB the ASGI server reads at once
CONTENT = bytes(range(256)) * 1024


class RecordedFile:
    """The file of the storage, writing down every read and when it is closed."""

    def __init__(self, file, events):
        self.file, self.events = file, events

    def read(self, *args):
        data = self.file.read(*args)
        self.events.append("read" if data else "end")
        return data

    def close(self):
        self.events.append("closed")
        self.file.close()

    def __getattr__(self, name):
        return getattr(self.file, name)


@pytest.fixture(autouse=True)
def saved_files_go_to_a_temporary_folder(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


def test_a_saved_file_is_sent_while_it_is_read_and_then_closed():
    meta_app = App.objects.create(name="Social Bot", app_secret="s", verify_token="v")
    tenant = Tenant.objects.create(name="Acme Dental")
    member = client_for(add_member(tenant, "member@acme.test", Membership.Role.AGENT))
    link = add_account(tenant, meta_app, "111")
    message = add_file_message(link, whatsapp_file("video", mime_type="video/mp4"))
    with patch("requests.get", side_effect=meta_gives(CONTENT, "video/mp4")):
        open_file(member, link, message)
    events, sent = [], []
    real_open = default_storage.open
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "GET",
        "path": file_url("whatsapp", message),
        "query_string": f"account={link.id}".encode(),
        "headers": [
            (b"host", b"testserver"),
            (b"authorization", member._credentials["HTTP_AUTHORIZATION"].encode()),
            (b"x-tenant-id", str(tenant.pk).encode()),
        ],
    }

    async def request():
        connection = ApplicationCommunicator(application, scope)
        await connection.send_input({"type": "http.request", "body": b""})
        start = await connection.receive_output(timeout=10)
        more = True
        while more:
            part = await connection.receive_output(timeout=10)
            more = part.get("more_body", False)
            if part.get("body"):
                events.append("sent")
                sent.append(part["body"])
        await connection.wait(timeout=10)
        return start

    with patch.object(default_storage, "open", lambda path: RecordedFile(real_open(path), events)):
        start = async_to_sync(request)()

    assert start["status"] == 200
    assert b"".join(sent) == CONTENT
    assert (b"Content-Length", str(len(CONTENT)).encode()) in start["headers"]
    assert events.index("sent") < events.index("end")
    assert "closed" in events
