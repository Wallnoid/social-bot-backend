from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import generics, serializers, status
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.crm.models import Contact
from apps.crm.serializers import PageQuerySerializer
from apps.tenants.permissions import HasActiveTenant

from .models import Appointment
from .serializers import AppointmentSerializer


class AppointmentListView(generics.GenericAPIView):
    """POST /api/v1/crm/contacts/<id>/appointments/ → set up an appointment for a contact."""

    permission_classes = [IsAuthenticated, HasActiveTenant]
    serializer_class = AppointmentSerializer

    def contact(self):
        contact = Contact.objects.filter(
            tenant=self.request.tenant, pk=self.kwargs["contact_id"]
        ).first()
        if contact is None:
            raise NotFound("Contact not found.")
        return contact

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
    def post(self, request, contact_id):
        body = AppointmentSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        contact = self.contact()
        appointment = body.save(tenant=contact.tenant, contact=contact, created_by=request.user)
        return Response(
            {"success": True, "data": AppointmentSerializer(appointment).data},
            status=status.HTTP_201_CREATED,
        )
