"""Expose who a request was authenticated as, and how, to the gunicorn access log.

Gunicorn writes access lines outside Django, so the values travel as response headers that
``gunicorn.conf.py`` logs. The proxy strips them before responses reach clients.
"""

from __future__ import annotations

from collections.abc import Callable

import knox.auth
from django.conf import settings
from django.http import HttpRequest
from django.http.response import HttpResponseBase
from rest_framework.authentication import BaseAuthentication, BasicAuthentication, SessionAuthentication
from rest_framework.exceptions import APIException
from rest_framework.request import Request

USER_ID_HEADER = "X-Jolpica-User-Id"
AUTH_METHOD_HEADER = "X-Jolpica-Auth-Method"

# DRF authentication ran and nobody was authenticated. Without a header, gunicorn logs "-", meaning
# authentication never ran (e.g. a cache_page hit, which skips the view and its throttles).
ANONYMOUS = "anonymous"

# Checked in order with isinstance, so list subclasses before their bases.
# Add a "bearer" entry when a Bearer token authenticator exists.
AUTH_METHODS: tuple[tuple[type[BaseAuthentication], str], ...] = (
    (knox.auth.TokenAuthentication, "token"),
    (BasicAuthentication, "basic"),
    (SessionAuthentication, "session"),
)


def auth_method_name(authenticator: BaseAuthentication) -> str:
    for authenticator_class, name in AUTH_METHODS:
        if isinstance(authenticator, authenticator_class):
            return name
    return type(authenticator).__name__


def _drf_authentication(drf_request: Request) -> tuple[int | None, str | None]:
    try:
        # Already resolved by APIView.initial() unless the view failed before authenticating.
        authenticator = drf_request.successful_authenticator
    except APIException:
        return None, None
    if authenticator is None:
        return None, ANONYMOUS
    return drf_request.user.pk, auth_method_name(authenticator)


def _session_authentication(request: HttpRequest) -> tuple[int | None, str | None]:
    # Reading request.user loads the session, which makes SessionMiddleware add "Vary: Cookie",
    # so only look when a session cookie was sent.
    if settings.SESSION_COOKIE_NAME not in request.COOKIES:
        return None, None
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return None, None
    return user.pk, "session"


def auth_logging_middleware(get_response: Callable[[HttpRequest], HttpResponseBase]):
    """Set the authenticated user id and authentication method as response headers for logging."""

    def process_request(request: HttpRequest) -> HttpResponseBase:
        response = get_response(request)

        # Never pass on values from a view or a cached response.
        del response[USER_ID_HEADER]
        del response[AUTH_METHOD_HEADER]

        # DRF Responses keep their Request here; responses served from cache_page do not.
        renderer_context = getattr(response, "renderer_context", None)
        drf_request = renderer_context.get("request") if isinstance(renderer_context, dict) else None
        if isinstance(drf_request, Request):
            user_id, auth_method = _drf_authentication(drf_request)
        else:
            user_id, auth_method = _session_authentication(request)

        if user_id is not None:
            response[USER_ID_HEADER] = str(user_id)
        if auth_method is not None:
            response[AUTH_METHOD_HEADER] = auth_method
        return response

    return process_request
