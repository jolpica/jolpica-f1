"""Path-based response formats for the f1/alpha API.

Every f1/alpha resource has two URLs:

- ``/f1/alpha/schedules/2026/`` always returns the browsable HTML page.
- ``/f1/alpha/schedules/2026.json`` always returns JSON.

The format comes from the URL only (never the ``Accept`` header or a ``?format=`` query
parameter), so responses don't need ``Vary: Accept`` and caches keep a single copy per URL.

Links inside a response follow the format of the page: ``.json`` URLs in JSON responses,
HTML URLs on HTML pages.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from django.http import Http404, HttpRequest
from django.urls import reverse
from pydantic import HttpUrl
from rest_framework.negotiation import DefaultContentNegotiation
from rest_framework.renderers import BaseRenderer, BrowsableAPIRenderer, JSONRenderer
from rest_framework.request import Request
from rest_framework.views import APIView

JSON_FORMAT = "json"
JSON_SUFFIX = f".{JSON_FORMAT}"


def to_json_path(path: str) -> str:
    """Return the JSON path for an f1/alpha path.

    e.g. ``/f1/alpha/core/seasons/`` -> ``/f1/alpha/core/seasons.json``
    """
    if path.endswith(JSON_SUFFIX):
        return path
    if path.endswith(f"{JSON_SUFFIX}/"):
        return path.rstrip("/")
    return path.rstrip("/") + JSON_SUFFIX


def to_json_url(url: str) -> str:
    """Return the JSON version of an f1/alpha URL, keeping its host and query string."""
    parts = urlsplit(url)
    return urlunsplit(parts._replace(path=to_json_path(parts.path)))


def get_url_format(request: HttpRequest | Request) -> str | None:
    """Return the format suffix of the requested URL (``"json"``), or None for an HTML page."""
    resolver_match = request.resolver_match
    return resolver_match.kwargs.get("format") if resolver_match is not None else None


def reverse_api_path(viewname: str, args: Sequence[object] = (), url_format: str | None = None) -> str:
    """Reverse an f1/alpha URL name to its path in the given format (``.json`` for ``"json"``)."""
    path = reverse(viewname, args=list(args))
    return to_json_path(path) if url_format == JSON_FORMAT else path


def build_api_url(request: HttpRequest | Request, viewname: str, *args: object) -> HttpUrl:
    """Build the absolute URL for an f1/alpha URL name, in the same format as the request."""
    return HttpUrl(request.build_absolute_uri(reverse_api_path(viewname, args, get_url_format(request))))


class PathFormatContentNegotiation(DefaultContentNegotiation):
    """Pick the renderer from the URL's format suffix alone: ``.json`` for JSON, otherwise HTML."""

    def select_renderer(
        self, request: Request, renderers: list[BaseRenderer], format_suffix: str | None = None
    ) -> tuple[BaseRenderer, str]:
        wanted_format = format_suffix or BrowsableAPIRenderer.format
        for renderer in renderers:
            if renderer.format == wanted_format and renderer.media_type is not None:
                return renderer, renderer.media_type
        raise Http404


class F1AlphaBrowsableAPIRenderer(BrowsableAPIRenderer):
    """Browsable API page with a link to the page's ``.json`` URL in place of the ``?format=`` dropdown."""

    template = "f1_api/api.html"

    def get_context(
        self, data: Any, accepted_media_type: str | None, renderer_context: dict[str, Any]
    ) -> dict[str, Any]:
        context = super().get_context(data, accepted_media_type, renderer_context)
        context["json_url"] = to_json_url(renderer_context["request"].get_full_path())
        return context


class PathFormatAPIView(APIView):
    """Base for f1/alpha views: HTML at ``.../``, JSON at ``....json``, no ``Vary: Accept``."""

    renderer_classes = [JSONRenderer, F1AlphaBrowsableAPIRenderer]
    content_negotiation_class = PathFormatContentNegotiation

    @property
    def default_response_headers(self) -> dict[str, str]:
        headers = super().default_response_headers
        # The URL alone picks the format, so the Accept header never changes the response.
        # Only drops DRF's Vary: Accept; middleware (e.g. CORS, sessions) adds other Vary values later.
        headers.pop("Vary", None)
        return headers
