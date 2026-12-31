"""Expose who a request was authenticated as, and how.

The reverse proxy reads these outside Django, so the values travel as response headers.
The proxy strips them before responses reach clients.
"""

from __future__ import annotations

from collections.abc import Callable

from django.http import HttpRequest
from django.http.response import HttpResponseBase

from .authentication import AuthenticatedAs, recorded_authentication

USER_ID_HEADER = "X-Jolpica-User-Id"
AUTH_METHOD_HEADER = "X-Jolpica-User-Auth-Method"
TIER_HEADER = "X-Jolpica-User-Tier"


def _session_authentication(request: HttpRequest) -> AuthenticatedAs | None:
    # Only report a session user the view already loaded (django.contrib.auth caches it in _cached_user).
    # Loading it here would cost session/user queries and make SessionMiddleware add "Vary: Cookie", or
    # delete an invalid session cookie, on responses whose view never looked at the session.
    user = getattr(request, "_cached_user", None)
    if user is None or not user.is_authenticated:
        return None
    return AuthenticatedAs(user_id=str(user.pk), method="session")


def authenticated_as(request: HttpRequest) -> AuthenticatedAs | None:
    """Return who authenticated during this request, without doing any authentication work."""
    return recorded_authentication(request) or _session_authentication(request)


def auth_logging_middleware(
    get_response: Callable[[HttpRequest], HttpResponseBase],
) -> Callable[[HttpRequest], HttpResponseBase]:
    """Set the authenticated user id, authentication method and JWT tier as response headers for logging."""

    def process_request(request: HttpRequest) -> HttpResponseBase:
        response = get_response(request)

        # This middleware hasn't set them yet, so any values present came from a cached page.
        del response[USER_ID_HEADER]
        del response[AUTH_METHOD_HEADER]
        del response[TIER_HEADER]

        # Only authentication that ran during this request is recorded, so cache_page hits that skipped
        # the view, and views that failed before authenticating, are not attributed to anyone.
        authenticated = authenticated_as(request)
        if authenticated is not None:
            response[USER_ID_HEADER] = authenticated.user_id
            response[AUTH_METHOD_HEADER] = authenticated.method
            if authenticated.tier is not None:
                response[TIER_HEADER] = authenticated.tier
        return response

    return process_request
