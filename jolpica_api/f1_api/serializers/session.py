from __future__ import annotations

from rest_framework import serializers

from jolpica.formula_one import models as f1
from jolpica_schemas.f1_api.alpha.core.session import SessionRound, SessionSummary

from .base_serializer import BaseAPISerializer


class SessionRoundSerializer(BaseAPISerializer):
    """
    Serializer for Round information in Session context.

    Required prefetches: None
    """

    pydantic_schema_class = SessionRound
    view_name = "core-rounds-detail"

    class Meta:
        model = f1.Round


class SessionSerializer(BaseAPISerializer):
    """
    Serializer for Session with nested round information.

    Required prefetches:
    - select_related('round')
    """

    pydantic_schema_class = SessionSummary
    view_name = "core-sessions-detail"

    round = SessionRoundSerializer(read_only=True)
    type_display = serializers.CharField(source="get_type_display", read_only=True)
    # Must use CharField instead of DateTimeField as otherwise it will display as UTC
    local_timestamp = serializers.CharField(read_only=True)
    timezone = serializers.CharField(read_only=True)
    missing_time_data = serializers.SerializerMethodField(read_only=True)

    def get_missing_time_data(self, obj: f1.Session) -> bool | None:
        if obj.has_time_data:
            return None
        return True

    class Meta:
        model = f1.Session
