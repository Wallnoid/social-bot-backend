from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import Prefetch
from django.utils import timezone
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import generics, serializers, status
from rest_framework.exceptions import ErrorDetail, NotFound, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from wanps.calendar import google
from wanps.calendar.models import CalendarConnection

from apps.crm.models import Contact, lock_contact
from apps.crm.serializers import PageQuerySerializer
from apps.crm.views import channel_name_of_chat
from apps.tenants.models import Tenant
from apps.tenants.permissions import HasActiveTenant, IsTenantAdmin

from .models import Appointment, AppointmentSettings, BusinessCalendar
from .serializers import (
    WEEK_DAYS,
    AgendaAppointmentSerializer,
    AgendaQuerySerializer,
    AppointmentSerializer,
    AppointmentSettingsSerializer,
    CalendarSerializer,
    GoogleReturnSerializer,
)


class AgendaView(generics.GenericAPIView):
    """GET /api/v1/crm/appointments/ → the agenda of the active business."""

    permission_classes = [IsAuthenticated, HasActiveTenant]

    @extend_schema(
        operation_id="v1_agenda_list",
        parameters=[AgendaQuerySerializer],
        responses={
            200: inline_serializer(
                "AgendaResponse",
                {
                    "success": serializers.BooleanField(),
                    "data": inline_serializer(
                        "Agenda", {"appointments": AgendaAppointmentSerializer(many=True)}
                    ),
                },
            )
        },
    )
    def get(self, request):
        query = AgendaQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        since, until = query.validated_data["from"], query.validated_data["to"]
        contacts = Contact.all_objects.select_related("account").annotate(
            channel_name=channel_name_of_chat()
        )
        appointments = (
            # Overlaps the asked time: starts before it ends and ends after it starts
            Appointment.objects.filter(
                tenant=request.tenant, starts_at__lt=until, ends_at__gt=since
            )
            .select_related("created_by")
            .prefetch_related(Prefetch("contact", queryset=contacts))
            .order_by("starts_at", "id")
        )
        data = {"appointments": AgendaAppointmentSerializer(appointments, many=True).data}
        return Response({"success": True, "data": data})


SETTINGS_RESPONSE = inline_serializer(
    "AppointmentSettingsResponse",
    {"success": serializers.BooleanField(), "data": AppointmentSettingsSerializer()},
)


class AppointmentSettingsView(generics.GenericAPIView):
    """
    GET /api/v1/crm/appointments/settings/ → the working hours and appointment length.
    PUT /api/v1/crm/appointments/settings/ → an admin replaces them all.
    """

    permission_classes = [IsAuthenticated, HasActiveTenant]

    def get_permissions(self):
        permissions = super().get_permissions()
        if self.request.method == "PUT":
            permissions.append(IsTenantAdmin())
        return permissions

    def answer(self, saved):
        if saved is None:
            data = {"hours": {day: [] for day in WEEK_DAYS}, "appointment_minutes": None}
        else:
            data = AppointmentSettingsSerializer(saved).data
        return Response({"success": True, "data": data})

    @extend_schema(
        operation_id="v1_appointment_settings_retrieve", responses={200: SETTINGS_RESPONSE}
    )
    def get(self, request):
        return self.answer(AppointmentSettings.objects.filter(tenant=request.tenant).first())

    @extend_schema(
        operation_id="v1_appointment_settings_update",
        request=AppointmentSettingsSerializer,
        responses={200: SETTINGS_RESPONSE},
    )
    def put(self, request):
        body = AppointmentSettingsSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        saved, _ = AppointmentSettings.objects.update_or_create(
            tenant=request.tenant, defaults=body.validated_data
        )
        return self.answer(saved)


CALENDAR_RESPONSE = inline_serializer(
    "CalendarResponse",
    {"success": serializers.BooleanField(), "data": CalendarSerializer()},
)


def calendar_of(tenant):
    """What the API says of the calendar of a business: never its keys."""
    calendar = BusinessCalendar.objects.filter(tenant=tenant).select_related("connection").first()
    data = {
        "connected": calendar is not None,
        "email": calendar.connection.email if calendar else None,
    }
    return Response({"success": True, "data": data})


class CalendarView(generics.GenericAPIView):
    """GET /api/v1/crm/appointments/calendar/ → the calendar the business connected."""

    permission_classes = [IsAuthenticated, HasActiveTenant]

    @extend_schema(operation_id="v1_calendar_retrieve", responses={200: CALENDAR_RESPONSE})
    def get(self, request):
        return calendar_of(request.tenant)


# Separates the signed attempts of this flow from any other signed value
CONNECTION_SALT = "appointments.google-calendar"
# The time an admin has to give the permission in Google
CONNECTION_SECONDS = 10 * 60


def google_redirect_uri():
    """The page of the frontend Google brings the admin back to."""
    # Google compares it letter by letter with the one registered: no double slash
    return f"{settings.FRONTEND_URL.rstrip('/')}/calendar/google/callback"


class GoogleCalendarStartView(generics.GenericAPIView):
    """POST /api/v1/crm/appointments/calendar/google/start/ → where to give the permission."""

    permission_classes = [IsAuthenticated, HasActiveTenant, IsTenantAdmin]

    @extend_schema(
        operation_id="v1_calendar_google_start",
        request=None,
        responses={
            200: inline_serializer(
                "CalendarStartResponse",
                {
                    "success": serializers.BooleanField(),
                    "data": inline_serializer(
                        "CalendarStart", {"authorization_url": serializers.URLField()}
                    ),
                },
            )
        },
    )
    def post(self, request):
        # Google returns it as sent: it ties the attempt to this business
        state = signing.dumps({"tenant": str(request.tenant.pk)}, salt=CONNECTION_SALT)
        try:
            url = google.authorization_url(google_redirect_uri(), state)
        except google.GoogleError as error:
            raise refusal(error.code, str(error)) from error
        return Response({"success": True, "data": {"authorization_url": url}})


@transaction.atomic
def save_calendar(tenant, grant):
    """Connect the calendar of the permission, in place of the one the business had."""
    # Two connections of one business happen one after another: it has one calendar
    Tenant.objects.select_for_update(no_key=True).get(pk=tenant.pk)
    calendar = BusinessCalendar.objects.filter(tenant=tenant).select_related("connection").first()
    connection = calendar.connection if calendar else CalendarConnection()
    connection.email, connection.refresh_token = grant.email, grant.refresh_token
    connection.save()
    if calendar is None:
        BusinessCalendar.objects.create(tenant=tenant, connection=connection)


def refusal(code, message):
    """A connection that did not happen, with a stable code for the frontend."""
    return ValidationError({"non_field_errors": [ErrorDetail(message, code=code)]})


class GoogleCalendarFinishView(generics.GenericAPIView):
    """POST /api/v1/crm/appointments/calendar/google/finish/ → connect what Google returned."""

    permission_classes = [IsAuthenticated, HasActiveTenant, IsTenantAdmin]

    @extend_schema(
        operation_id="v1_calendar_google_finish",
        request=GoogleReturnSerializer,
        responses={200: CALENDAR_RESPONSE},
    )
    def post(self, request):
        body = GoogleReturnSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        returned = body.validated_data
        invalid = refusal(
            "expired_attempt", "This connection attempt is no longer valid. Start it again."
        )
        try:
            attempt = signing.loads(
                returned["state"], salt=CONNECTION_SALT, max_age=CONNECTION_SECONDS
            )
        except signing.BadSignature as error:
            raise invalid from error
        if attempt["tenant"] != str(request.tenant.pk):
            raise invalid
        if "code" not in returned:
            raise refusal("cancelled", "The permission was not given in Google.")
        try:
            grant = google.exchange_code(returned["code"], google_redirect_uri())
        except google.GoogleError as error:
            raise refusal(error.code, str(error)) from error
        save_calendar(request.tenant, grant)
        return calendar_of(request.tenant)


class ContactAppointmentsView(generics.GenericAPIView):
    """What the views of the appointments of a contact of the active business share."""

    permission_classes = [IsAuthenticated, HasActiveTenant]
    serializer_class = AppointmentSerializer

    def contact(self):
        contact = Contact.objects.filter(
            tenant=self.request.tenant, pk=self.kwargs["contact_id"]
        ).first()
        if contact is None:
            raise NotFound("Contact not found.")
        return contact

    def contact_to_write(self):
        """The contact, locked for a write on what hangs from it (see `lock_contact`)."""
        contact = lock_contact(self.request.tenant, self.kwargs["contact_id"])
        if contact is None:
            raise NotFound("Contact not found.")
        return contact


class AppointmentListView(ContactAppointmentsView):
    """
    GET /api/v1/crm/contacts/<id>/appointments/ → the appointments of a contact, by start.
    POST /api/v1/crm/contacts/<id>/appointments/ → set up an appointment for a contact.
    """

    @extend_schema(
        operation_id="v1_appointments_list",
        parameters=[PageQuerySerializer],
        responses={
            200: inline_serializer(
                "AppointmentListResponse",
                {
                    "success": serializers.BooleanField(),
                    "data": inline_serializer(
                        "AppointmentList",
                        {
                            "appointments": AppointmentSerializer(many=True),
                            "has_more": serializers.BooleanField(),
                        },
                    ),
                },
            )
        },
    )
    def get(self, request, contact_id):
        query = PageQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        limit, offset = query.validated_data["limit"], query.validated_data["offset"]
        # The id breaks the ties, so a page never repeats or skips an appointment
        appointments = (
            Appointment.objects.filter(contact=self.contact())
            .select_related("created_by")
            .order_by("starts_at", "id")
        )
        page = list(appointments[offset : offset + limit + 1])
        data = {
            "appointments": AppointmentSerializer(page[:limit], many=True).data,
            "has_more": len(page) > limit,
        }
        return Response({"success": True, "data": data})

    @extend_schema(
        request=AppointmentSerializer,
        responses={
            201: inline_serializer(
                "AppointmentCreatedResponse",
                {"success": serializers.BooleanField(), "data": AppointmentSerializer()},
            )
        },
    )
    @transaction.atomic
    def post(self, request, contact_id):
        body = AppointmentSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        contact = self.contact_to_write()
        appointment = body.save(tenant=contact.tenant, contact=contact, created_by=request.user)
        return Response(
            {"success": True, "data": AppointmentSerializer(appointment).data},
            status=status.HTTP_201_CREATED,
        )


class OneAppointmentView(ContactAppointmentsView):
    """What the views that change one appointment share."""

    def appointment(self):
        """The appointment, locked until the transaction ends so no other change overwrites it."""
        appointment = (
            Appointment.objects.select_for_update(of=("self",))
            .select_related("created_by")
            .filter(contact=self.contact_to_write(), pk=self.kwargs["appointment_id"])
            .first()
        )
        if appointment is None:
            raise NotFound("Appointment not found.")
        if appointment.cancelled_at is not None:
            raise ValidationError("This appointment is cancelled and cannot be changed.")
        return appointment


class AppointmentDetailView(OneAppointmentView):
    """PATCH /api/v1/crm/contacts/<id>/appointments/<appointment>/ → move it or edit its note."""

    @extend_schema(
        request=AppointmentSerializer,
        responses={
            200: inline_serializer(
                "AppointmentUpdatedResponse",
                {"success": serializers.BooleanField(), "data": AppointmentSerializer()},
            )
        },
    )
    @transaction.atomic
    def patch(self, request, contact_id, appointment_id):
        body = AppointmentSerializer(self.appointment(), data=request.data, partial=True)
        body.is_valid(raise_exception=True)
        appointment = body.save()
        return Response({"success": True, "data": AppointmentSerializer(appointment).data})


class AppointmentCancelView(OneAppointmentView):
    """POST /api/v1/crm/contacts/<id>/appointments/<appointment>/cancel/ → cancel it."""

    @extend_schema(
        request=None,
        responses={
            200: inline_serializer(
                "AppointmentCancelledResponse",
                {"success": serializers.BooleanField(), "data": AppointmentSerializer()},
            )
        },
    )
    @transaction.atomic
    def post(self, request, contact_id, appointment_id):
        appointment = self.appointment()
        appointment.cancelled_at = timezone.now()
        appointment.save(update_fields=["cancelled_at", "updated_at"])
        return Response({"success": True, "data": AppointmentSerializer(appointment).data})
