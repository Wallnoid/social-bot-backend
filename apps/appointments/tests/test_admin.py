"""
The Social Bot team sees the appointments of the businesses in the Django admin, without changing
them.
"""

from datetime import UTC, datetime

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from wanps.messaging.models import App

from apps.appointments.models import Appointment, AppointmentSettings
from apps.channels.tests.test_manage_accounts import add_account
from apps.conversations.tests.test_inbox import add_message
from apps.crm.models import Contact
from apps.tenants.models import Tenant

User = get_user_model()


@pytest.fixture
def staff_client(client, db):
    superuser = User.objects.create_superuser(
        email="staff@example.com", password="staffpass123", first_name="Staff", last_name="User"
    )
    client.force_login(superuser)
    return client


@pytest.fixture
def appointment(db):
    meta_app = App.objects.create(name="Social Bot", app_secret="s", verify_token="v")
    link = add_account(Tenant.objects.create(name="Acme Dental"), meta_app, "111")
    add_message(link, "593990000001", "Hola")
    contact = Contact.objects.get()
    return Appointment.objects.create(
        tenant=contact.tenant,
        contact=contact,
        starts_at=datetime(2030, 5, 6, 15, 0, tzinfo=UTC),
        ends_at=datetime(2030, 5, 6, 16, 0, tzinfo=UTC),
    )


def test_the_team_sees_the_appointments_of_the_businesses(staff_client, appointment):
    response = staff_client.get(reverse("admin:appointments_appointment_changelist"))

    assert response.status_code == 200
    assert "593990000001" in response.content.decode()
    assert "Acme Dental" in response.content.decode()


def test_the_team_cannot_add_change_or_delete_appointments(staff_client, appointment):
    change = reverse("admin:appointments_appointment_change", args=[appointment.pk])
    delete = reverse("admin:appointments_appointment_delete", args=[appointment.pk])

    assert staff_client.get(reverse("admin:appointments_appointment_add")).status_code == 403
    assert staff_client.post(change, {"note": "Changed"}).status_code == 403
    assert staff_client.post(delete, {"post": "yes"}).status_code == 403


def test_the_team_sees_which_appointments_are_cancelled(staff_client, appointment):
    url = reverse("admin:appointments_appointment_changelist")
    assert "column-cancelled_at" in staff_client.get(url).content.decode()
    appointment.cancelled_at = datetime(2030, 5, 1, 12, 0, tzinfo=UTC)
    appointment.save()

    page = staff_client.get(url).content.decode()

    assert "May 1, 2030" in page


def test_the_team_sees_the_appointment_settings_without_changing_them(staff_client):
    tenant = Tenant.objects.create(name="Acme Dental")
    saved = AppointmentSettings.objects.create(tenant=tenant, hours={}, appointment_minutes=45)
    change = reverse("admin:appointments_appointmentsettings_change", args=[saved.pk])
    delete = reverse("admin:appointments_appointmentsettings_delete", args=[saved.pk])

    page = staff_client.get(reverse("admin:appointments_appointmentsettings_changelist"))

    assert "Acme Dental" in page.content.decode()
    assert "45" in page.content.decode()
    add = reverse("admin:appointments_appointmentsettings_add")
    assert staff_client.get(add).status_code == 403
    assert staff_client.post(change, {"appointment_minutes": 10}).status_code == 403
    assert staff_client.post(delete, {"post": "yes"}).status_code == 403
