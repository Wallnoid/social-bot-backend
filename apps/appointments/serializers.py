from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers

from apps.conversations.names import display_name
from apps.crm.serializers import NoteAuthorSerializer

from .models import Appointment

# The longest time the agenda gives at once, which keeps the answer small without pages
AGENDA_MAX = timedelta(days=31)

WEEK_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


class MomentField(serializers.DateTimeField):
    """A date and time that says its time zone: without it, an hour of Ecuador would be taken
    as UTC and end up five hours away, with no error."""

    def enforce_timezone(self, value):
        if timezone.is_naive(value):
            raise serializers.ValidationError(
                "Send the time zone too, as in 2030-05-06T15:00:00-05:00."
            )
        return super().enforce_timezone(value)


class CalendarSerializer(serializers.Serializer):
    connected = serializers.BooleanField()
    email = serializers.EmailField(allow_null=True, help_text="Empty while not connected.")


class GoogleReturnSerializer(serializers.Serializer):
    """What Google added to the address of the frontend page, as it came."""

    state = serializers.CharField()
    code = serializers.CharField(required=False)
    error = serializers.CharField(required=False)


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


class SlotSerializer(serializers.Serializer):
    starts_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField()


class FreeHoursSerializer(serializers.Serializer):
    slots = SlotSerializer(many=True)
    google_failed = serializers.BooleanField(
        help_text="Google could not say when it is busy: the slots only count the appointments."
    )


# The end of a day, which a time of Python cannot hold
MIDNIGHT = "24:00"


class HourField(serializers.TimeField):
    """A time of a day as "HH:MM" text, which is how it is kept and compares in order."""

    def __init__(self, **kwargs):
        super().__init__(format="%H:%M", input_formats=["%H:%M"], **kwargs)

    def to_internal_value(self, value):
        return super().to_internal_value(value).strftime("%H:%M")


class EndHourField(HourField):
    def to_internal_value(self, value):
        return value if value == MIDNIGHT else super().to_internal_value(value)


class TimeRangeSerializer(serializers.Serializer):
    """Hours of one day, in the time zone of the business."""

    start = HourField()
    end = EndHourField(help_text=f"`{MIDNIGHT}` is the midnight that ends the day.")

    def validate(self, data):
        if data["end"] <= data["start"]:
            raise serializers.ValidationError({"end": "The end must be after the start."})
        return data


class WeekHoursSerializer(serializers.Serializer):
    def get_fields(self):
        return {day: TimeRangeSerializer(many=True) for day in WEEK_DAYS}


class AppointmentSettingsSerializer(serializers.Serializer):
    hours = WeekHoursSerializer(help_text="The working hours of each day; empty is closed.")
    appointment_minutes = serializers.IntegerField(
        allow_null=True,
        min_value=5,
        max_value=480,
        help_text="How long an appointment lasts; empty until it is set.",
    )

    def validate(self, data):
        # Empty is only what a business that never saved them reads: saving needs a length
        if data["appointment_minutes"] is None:
            raise serializers.ValidationError({"appointment_minutes": "This field is required."})
        return data

    def validate_hours(self, hours):
        for day, ranges in hours.items():
            ranges = sorted(ranges, key=lambda one: one["start"])
            for before, after in zip(ranges, ranges[1:], strict=False):
                if after["start"] < before["end"]:
                    raise serializers.ValidationError({day: "The ranges of a day cannot overlap."})
        return hours
