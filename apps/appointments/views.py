from django.db import transaction
from django.db.models import Prefetch
from django.utils import timezone
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import generics, serializers, status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.crm.models import Contact, lock_contact
from apps.crm.serializers import PageQuerySerializer
from apps.crm.views import channel_name_of_chat
from apps.tenants.permissions import HasActiveTenant, IsTenantAdmin

from .models import Appointment, AppointmentSettings
from .serializers import (
    WEEK_DAYS,
    AgendaAppointmentSerializer,
    AgendaQuerySerializer,
    AppointmentSerializer,
    AppointmentSettingsSerializer,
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
