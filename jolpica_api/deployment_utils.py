from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

import requests
from django.conf import settings
from django.http import HttpResponseForbidden
from django.http.request import HttpRequest

from jolpica_api.metrics import get_duration_histogram, get_request_counter

logger = logging.getLogger(__name__)


def get_ec2_token() -> str:
    """Set the autorization token to live for 6 hours (maximum)"""
    headers = {
        "X-aws-ec2-metadata-token-ttl-seconds": "21600",
    }
    response = requests.put("http://169.254.169.254/latest/api/token", headers=headers, timeout=2)
    return response.text


def get_linux_ec2_private_ip() -> str | None:
    """Get the private IP Address of the machine if running on an EC2 linux server.
    See https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/instancedata-data-retrieval.html
    """

    try:
        token = get_ec2_token()
    except Exception:
        return None

    headers = {"X-aws-ec2-metadata-token": f"{token}"}

    try:
        response = requests.get("http://169.254.169.254/latest/meta-data/local-ipv4", headers=headers, timeout=2)
        return response.text
    except Exception as ex:
        ex.add_note("while getting private IP address from EC2 metadata")
        raise


def client_ip_middleware(get_response):
    """Set the client ip (REMOTE_ADDR) value to the ip sent to the load balancer.

    If developing locally and there is no HTTP_X_FORWARDED_FOR, default to existing value.
    """

    def process_request(
        request,
    ):
        ips = request.META.get(
            "HTTP_X_FORWARDED_FOR",
            request.META["REMOTE_ADDR"],
        )
        request.META["REMOTE_ADDR"] = ips.rsplit(", ", maxsplit=1)[-1]
        return get_response(request)

    return process_request


def ip_blocks_middleware(get_response):
    """Block IP addresses from accessing the API."""

    def process_request(
        request: HttpRequest,
    ):
        if request.META["REMOTE_ADDR"] in {"45.61.185.154"}:
            # IP of http://allorigins.win
            return HttpResponseForbidden("Too many requests from this IP. Please avoid proxy services.")
        return get_response(request)

    return process_request


def queryparam_blocks_middleware(get_response):
    """Block IP addresses from accessing the API."""

    def process_request(
        request: HttpRequest,
    ):
        for key in request.GET.keys():
            if "cache" in key.lower():
                return HttpResponseForbidden("Please be considerate of other API users and do not avoid caches.")
        return get_response(request)

    return process_request


def opentelemetry_metrics_middleware(get_response):
    """Record OpenTelemetry metrics for API requests with ViewSet basename."""

    def process_request(request: HttpRequest):
        if settings.DEPLOYMENT_ENV == "LOCAL":
            return get_response(request)

        start_time = time.perf_counter()

        response = get_response(request)

        # Extract ViewSet basename if available
        basename = "unknown"
        if hasattr(request, "resolver_match") and request.resolver_match:
            view_func = request.resolver_match.func
            initkwargs = getattr(view_func, "initkwargs", None)
            if hasattr(view_func, "cls") and isinstance(initkwargs, dict):
                basename = initkwargs.get("basename", "unknown")

        # Detect API type from URL path
        api_type = "other"
        if request.path.startswith("/ergast/"):
            api_type = "ergast"
        elif request.path.startswith("/f1/alpha/"):
            api_type = "f1_alpha"

        try:
            attributes: dict[str, str] = {
                "basename": basename,
                "method": str(request.method),
                "status_code": str(response.status_code),
                "api_type": api_type,
            }

            duration_ms = (time.perf_counter() - start_time) * 1000
            histogram = get_duration_histogram()
            histogram.record(duration_ms, attributes)

            counter = get_request_counter()
            counter.add(1, attributes)

        except Exception as ex:
            logger.exception("Failed to record OpenTelemetry metrics", exc_info=ex)

        return response

    return process_request


def drf_spectacular_filter_preprocess(
    endpoints: list[tuple[str, str, str, Callable]],
) -> list[tuple[str, str, str, Callable]]:
    """Filter the OpenAPI schema to remove unwanted endpoints."""
    filtered = []
    for path, path_regex, method, callback in endpoints:
        if path.startswith("/f1") or path.startswith("/data/dumps/download"):
            filtered.append((path, path_regex, method, callback))
    return filtered


def drf_spectacular_tag_postprocess(result: dict, generator: Any, **kwargs: Any) -> dict:
    """Remap the auto-generated 'alpha' tag into 'Alpha - Core' and 'Alpha' subgroups."""
    for path, methods in result.get("paths", {}).items():
        for method_detail in methods.values():
            if not isinstance(method_detail, dict):
                continue
            tags = method_detail.get("tags", [])
            if "alpha" in tags:
                if "/core/" in path:
                    method_detail["tags"] = ["Alpha - Core" if t == "alpha" else t for t in tags]
                else:
                    method_detail["tags"] = ["Alpha" if t == "alpha" else t for t in tags]
    return result


def drf_spectacular_json_path_postprocess(result: dict, generator: Any, **kwargs: Any) -> dict:
    """Document f1/alpha endpoints at their `.json` URLs, as the `.../` URLs always return HTML.

    Done after generation (not in a preprocessing hook) so operationIds stay derived from the `.../` path.
    """
    # Local import: settings imports this module, and importing DRF views before settings load breaks the schema
    from jolpica_api.f1_api.formats import to_json_path

    result["paths"] = {
        (to_json_path(path) if path.startswith("/f1/alpha/") else path): methods
        for path, methods in result.get("paths", {}).items()
    }
    return result
