"""Path-based response formats for the f1/alpha API.

Every f1/alpha resource has two URLs:

- ``/f1/alpha/schedules/2026`` always returns JSON.
- ``/f1/alpha/schedules/2026.html`` always returns the browsable HTML page.

The format comes from the URL only (never the ``Accept`` header or a ``?format=`` query
parameter), so responses don't need ``Vary: Accept`` and caches keep a single copy per URL.

Links inside a response follow the format of the page: plain URLs in JSON responses,
``.html`` URLs on HTML pages.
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

HTML_FORMAT = "html"
HTML_SUFFIX = f".{HTML_FORMAT}"


def to_html_path(path: str) -> str:
    """Return the HTML path for an f1/alpha path, e.g. ``/f1/alpha/core/seasons`` -> ``/f1/alpha/core/seasons.html``."""
    path = path.rstrip("/")
    return path if path.endswith(HTML_SUFFIX) else path + HTML_SUFFIX


def to_json_path(path: str) -> str:
    """Return the JSON path for an f1/alpha path, e.g. ``/f1/alpha/core/seasons.html`` -> ``/f1/alpha/core/seasons``."""
    path = path.rstrip("/")
    return path.removesuffix(HTML_SUFFIX)


def _replace_path(url: str, path: str) -> str:
    return urlunsplit(urlsplit(url)._replace(path=path))


def to_html_url(url: str) -> str:
    """Return the HTML version of an f1/alpha URL, keeping its host and query string."""
    return _replace_path(url, to_html_path(urlsplit(url).path))


def to_json_url(url: str) -> str:
    """Return the JSON version of an f1/alpha URL, keeping its host and query string."""
    return _replace_path(url, to_json_path(urlsplit(url).path))


def get_url_format(request: HttpRequest | Request) -> str | None:
    """Return the format suffix of the requested URL (``"html"``), or None for JSON."""
    resolver_match = request.resolver_match
    return resolver_match.kwargs.get("format") if resolver_match is not None else None


def reverse_api_path(viewname: str, args: Sequence[object] = (), url_format: str | None = None) -> str:
    """Reverse an f1/alpha URL name to its path in the given format (``.html`` for ``"html"``)."""
    path = reverse(viewname, args=list(args))
    return to_html_path(path) if url_format == HTML_FORMAT else path


def build_api_url(request: HttpRequest | Request, viewname: str, *args: object) -> HttpUrl:
    """Build the absolute URL for an f1/alpha URL name, in the same format as the request."""
    return HttpUrl(request.build_absolute_uri(reverse_api_path(viewname, args, get_url_format(request))))


class PathFormatContentNegotiation(DefaultContentNegotiation):
    """Pick the renderer from the URL's format suffix alone: ``.html`` for HTML, otherwise JSON."""

    def select_renderer(
        self, request: Request, renderers: list[BaseRenderer], format_suffix: str | None = None
    ) -> tuple[BaseRenderer, str]:
        wanted_format = format_suffix or JSONRenderer.format
        for renderer in renderers:
            if renderer.format == wanted_format and renderer.media_type is not None:
                return renderer, renderer.media_type
        raise Http404


class F1AlphaBrowsableAPIRenderer(BrowsableAPIRenderer):
    """Browsable API page served at ``.html`` URLs, with a link to the page's JSON URL."""

    format = HTML_FORMAT
    template = "f1_api/api.html"

    def get_breadcrumbs(self, request: Request) -> list[tuple[str, str]]:
        # DRF resolves each parent path, which is the JSON URL; keep the breadcrumbs on HTML pages
        return [(name, to_html_url(url)) for name, url in super().get_breadcrumbs(request)]

    def get_context(
        self, data: Any, accepted_media_type: str | None, renderer_context: dict[str, Any]
    ) -> dict[str, Any]:
        context = super().get_context(data, accepted_media_type, renderer_context)
        context["json_url"] = to_json_url(renderer_context["request"].get_full_path())
        return context


class PathFormatAPIView(APIView):
    """Base for f1/alpha views: JSON at ``...``, HTML at ``....html``, no ``Vary: Accept``."""

    renderer_classes = [JSONRenderer, F1AlphaBrowsableAPIRenderer]
    content_negotiation_class = PathFormatContentNegotiation

    @property
    def default_response_headers(self) -> dict[str, str]:
        headers = super().default_response_headers
        # The URL alone picks the format, so the Accept header never changes the response.
        # Only drops DRF's Vary: Accept; middleware (e.g. CORS, sessions) adds other Vary values later.
        headers.pop("Vary", None)
        return headers
