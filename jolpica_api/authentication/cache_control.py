"""Mark shared-cacheable responses ``Cache-Control: public``.

Cloudflare never stores a response to a request with an ``Authorization`` header unless the response is
``public``, so without it token users would always miss the edge cache. Caddy passes this header through
unchanged (jolpica-f1-deploy cloudflare.md).
"""

from __future__ import annotations

from collections.abc import Callable

from django.http import HttpRequest
from django.http.response import HttpResponseBase
from django.utils.cache import patch_cache_control

# The statuses cache_page caches, and so gives a max-age.
PUBLIC_STATUSES = frozenset({200, 304})
# Caddy's temp_token_only_paths (jolpica-f1-deploy proxy/Caddyfile): only token users may get these, so a
# shared copy must never reach anonymous users. Caddy's path matcher is case-insensitive.
TOKEN_ONLY_PATH_PREFIXES = ("/f1/alpha/core/laps/lap_",)
# Directives that already say a shared cache must not reuse the response as it is.
NOT_SHARED = frozenset({"private", "no-store", "no-cache"})


def _directives(cache_control: str) -> set[str]:
    return {directive.split("=", 1)[0].strip().lower() for directive in cache_control.split(",")}


def is_shareable(request: HttpRequest, response: HttpResponseBase) -> bool:
    """Whether every client may get this response, whatever credential the request carried."""
    if response.status_code not in PUBLIC_STATUSES:
        return False
    if request.path.lower().startswith(TOKEN_ONLY_PATH_PREFIXES):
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
