from typing import Any

from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from .authentication import BearerTokenError


def exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    """DRF's handler, except Bearer token errors send their own challenge.

    DRF otherwise sends the first authenticator's challenge, knox's ``Token``, for every authentication failure.
    Not in authentication.py, which DRF's views import (DEFAULT_AUTHENTICATION_CLASSES) and so can't import them.
    """
    response = drf_exception_handler(exc, context)
    if response is not None and isinstance(exc, BearerTokenError):
        response["WWW-Authenticate"] = exc.challenge
    return response
