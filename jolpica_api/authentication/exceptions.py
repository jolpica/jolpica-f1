from typing import Any

from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from .authentication import BearerTokenError


def exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    """Add Bearer token errors (and their challenges) to DRF's handler"""
    response = drf_exception_handler(exc, context)
    if response is not None and isinstance(exc, BearerTokenError):
        response["WWW-Authenticate"] = exc.challenge
    return response
