from rest_framework import serializers

from apps.crm.serializers import NoteAuthorSerializer

from .models import Appointment


class AppointmentSerializer(serializers.ModelSerializer):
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
