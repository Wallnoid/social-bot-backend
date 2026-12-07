from rest_framework import serializers

from apps.crm.serializers import NoteAuthorSerializer

from .models import Appointment


class AppointmentSerializer(serializers.ModelSerializer):
    created_by = NoteAuthorSerializer(read_only=True, allow_null=True)

    class Meta:
        model = Appointment
        fields = ["id", "starts_at", "ends_at", "note", "created_by", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]
        extra_kwargs = {"note": {"max_length": 5000}}

    def validate(self, data):
        if data["ends_at"] <= data["starts_at"]:
            raise serializers.ValidationError({"ends_at": "The end must be after the start."})
        return data
