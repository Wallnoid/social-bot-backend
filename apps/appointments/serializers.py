from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers

from apps.conversations.names import display_name
from apps.crm.serializers import NoteAuthorSerializer

from .models import Appointment

# The longest time the agenda gives at once, which keeps the answer small without pages
AGENDA_MAX = timedelta(days=31)


class MomentField(serializers.DateTimeField):
    """A date and time that says its time zone: without it, an hour of Ecuador would be taken
    as UTC and end up five hours away, with no error."""

    def enforce_timezone(self, value):
        if timezone.is_naive(value):
            raise serializers.ValidationError(
                "Send the time zone too, as in 2030-05-06T15:00:00-05:00."
            )
        return super().enforce_timezone(value)


class AppointmentSerializer(serializers.ModelSerializer):
    starts_at = MomentField()
    ends_at = MomentField()
    created_by = NoteAuthorSerializer(read_only=True, allow_null=True)

    class Meta:
        model = Appointment
        fields = [
            "id",
            "starts_at",
            "ends_at",
            "note",
            "cancelled_at",
            "created_by",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "cancelled_at", "created_at", "updated_at"]
        extra_kwargs = {"note": {"max_length": 5000}}

    def validate(self, data):
        # A change may send only one of the two: the other is the one already saved
        starts_at = data.get("starts_at", getattr(self.instance, "starts_at", None))
        ends_at = data.get("ends_at", getattr(self.instance, "ends_at", None))
        if ends_at <= starts_at:
            raise serializers.ValidationError({"ends_at": "The end must be after the start."})
        return data


class AgendaContactSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    name = serializers.SerializerMethodField(help_text="The name to show, as in the contact list.")

    def get_name(self, contact) -> str:
        return display_name(contact.account.channel, contact.name or contact.channel_name)


class AgendaAppointmentSerializer(AppointmentSerializer):
    contact = AgendaContactSerializer(read_only=True)

    class Meta(AppointmentSerializer.Meta):
        fields = [*AppointmentSerializer.Meta.fields, "contact"]


class AgendaQuerySerializer(serializers.Serializer):
    def get_fields(self):
        # `from` is a Python keyword, so the fields cannot be declared as attributes
        return {
            "from": MomentField(help_text="Start of the time to show."),
            "to": MomentField(
                help_text=f"End of the time to show, at most {AGENDA_MAX.days} days after `from`."
            ),
        }

    def validate(self, data):
        if data["to"] <= data["from"]:
            raise serializers.ValidationError({"to": "The end must be after the start."})
        if data["to"] - data["from"] > AGENDA_MAX:
            raise serializers.ValidationError(
                {"to": f"The agenda covers at most {AGENDA_MAX.days} days."}
            )
        return data
