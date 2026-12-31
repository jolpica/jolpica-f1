"""Path-based response formats for the f1/alpha API.

Every f1/alpha resource has two URLs:

- ``/f1/alpha/schedules/2026/`` always returns the browsable HTML page.
- ``/f1/alpha/schedules/2026.json`` always returns JSON.

The format comes from the URL only (never the ``Accept`` header or a ``?format=`` query
parameter), so responses don't need ``Vary: Accept`` and caches keep a single copy per URL.

Both pages show the same body, and every link inside it points to a ``.json`` URL. On the
HTML page those links are rewritten so that following one opens the HTML page for it.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from html import escape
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


def reverse_json(viewname: str, args: Sequence[object] = ()) -> str:
    """Reverse an f1/alpha URL name to its ``.json`` path."""
    return to_json_path(reverse(viewname, args=list(args)))


def build_json_url(request: HttpRequest | Request, viewname: str, *args: object) -> HttpUrl:
    """Build the absolute ``.json`` URL for an f1/alpha URL name."""
    return HttpUrl(request.build_absolute_uri(reverse_json(viewname, args)))


def link_json_urls_to_html_pages(html: str, origin: str) -> str:
    """Point ``href``s of absolute ``.json`` links on ``origin`` at their HTML pages.

    Only the ``href`` changes, so the link text still shows the ``.json`` URL from the response.
    """
    escaped_origin = re.escape(escape(origin.rstrip("/")))
    pattern = re.compile(rf'href="({escaped_origin}/[^"?#]*?){re.escape(JSON_SUFFIX)}/?(?=[?#"])')
    return pattern.sub(r'href="\1/', html)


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
    """Browsable API page whose links to ``.json`` URLs open the matching HTML page."""

    template = "f1_api/api.html"

    def get_context(
        self, data: Any, accepted_media_type: str | None, renderer_context: dict[str, Any]
    ) -> dict[str, Any]:
        context = super().get_context(data, accepted_media_type, renderer_context)
        # Relative, so link_json_urls_to_html_pages leaves this link pointing at the JSON response.
        context["json_url"] = to_json_url(renderer_context["request"].get_full_path())
        return context

    def render(
        self, data: Any, accepted_media_type: str | None = None, renderer_context: dict[str, Any] | None = None
    ) -> str:
        renderer_context = renderer_context or {}
        html = super().render(data, accepted_media_type, renderer_context)
        return link_json_urls_to_html_pages(html, origin=renderer_context["request"].build_absolute_uri("/"))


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
