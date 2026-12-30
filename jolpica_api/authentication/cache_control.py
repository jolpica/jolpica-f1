"""Mark shared-cacheable responses ``Cache-Control: public``.

A shared cache must not store a response to a request with an ``Authorization`` header unless the response
allows it, e.g. with ``public`` (RFC 9111 section 3.5), so without it token users would always miss the cache.
"""

from __future__ import annotations

from collections.abc import Callable

from django.http import HttpRequest
from django.http.response import HttpResponseBase
from django.utils.cache import patch_cache_control

# cache_page only caches responses to these methods.
PUBLIC_METHODS = frozenset({"GET", "HEAD"})
# The statuses cache_page caches, and so gives a max-age.
PUBLIC_STATUSES = frozenset({200, 304})
# Directives that already say a shared cache must not reuse the response as it is.
NOT_SHARED = frozenset({"private", "no-store", "no-cache"})


def _directives(cache_control: str) -> set[str]:
    return {directive.split("=", 1)[0].strip().lower() for directive in cache_control.split(",")}


def is_shareable(request: HttpRequest, response: HttpResponseBase) -> bool:
    """Whether every client may get this response, whatever credential the request carried."""
    if request.method not in PUBLIC_METHODS or response.status_code not in PUBLIC_STATUSES:
        return False
    directives = _directives(response.get("Cache-Control", ""))
    return "max-age" in directives and not directives & NOT_SHARED


def public_cache_control_middleware(
    get_response: Callable[[HttpRequest], HttpResponseBase],
) -> Callable[[HttpRequest], HttpResponseBase]:
    """Add ``public`` to a shareable response's ``max-age``.

    This runs outside cache_page, so it decides per request, also on cache hits, and the copy cache_page
    stores never carries ``public``.
    """

    def middleware(request: HttpRequest) -> HttpResponseBase:
        response = get_response(request)
        if is_shareable(request, response):
            patch_cache_control(response, public=True)
        return response

    return middleware
