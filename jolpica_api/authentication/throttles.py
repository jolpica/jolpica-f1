from __future__ import annotations

import math
import random
from typing import TYPE_CHECKING

from django_ratelimit.core import get_usage
from rest_framework.request import Request
from rest_framework.throttling import BaseThrottle
from rest_framework.views import APIView

if TYPE_CHECKING:
    from rest_framework.request import Request

# Jitter added to Retry-After so clients limited together don't all retry at the same moment.
# Capped so a long window isn't extended by much (e.g. at most 1 extra minute on an hourly limit).
RETRY_AFTER_JITTER_FRACTION = 0.1
RETRY_AFTER_MAX_JITTER_SECONDS = 60


def retry_after_with_jitter(time_left: int) -> int:
    """Seconds a client should wait: the time left in the window plus a small random jitter.

    Jitter is only ever added, up to 10% of the time left (max 60s), then rounded up to at least 1s.
    """
    max_jitter = min(time_left * RETRY_AFTER_JITTER_FRACTION, RETRY_AFTER_MAX_JITTER_SECONDS)
    return max(1, math.ceil(time_left + random.uniform(0, max_jitter)))  # noqa: S311 - not security sensitive


class RatelimitThrottle(BaseThrottle):
    group: str
    # Set by allow_request; DRF creates a new throttle instance for each request.
    time_left: int | None = None

    def get_ratelimit(self, request: Request, view: APIView) -> tuple[int, int] | None:
        """Get the allowed rate limit for the request

        Returns:
            tuple: 2-tuple of requests allowed, and timeframe in seconds
        """
        raise NotImplementedError(".get_ratelimit must be overridden")

    def allow_request(self, request: Request, view: APIView) -> bool:
        ratelimit = self.get_ratelimit(request, view)

        usage = get_usage(
            request=request,
            group=self.group,
            key="user_or_ip",
            rate=ratelimit,
            increment=True,
        )
        if usage is None:
            return True
        # time_left is -1 when the cache could not be read
        self.time_left = usage["time_left"] if usage["time_left"] >= 0 else None
        return not usage["should_limit"]


class ErgastLongThrottle(RatelimitThrottle):
    group = "ergast"

    def get_ratelimit(self, request: Request, view: APIView) -> tuple[int, int] | None:
        if request.user.is_anonymous:
            # 500 per hour
            return (500, 60 * 60)
        return None

    def wait(self) -> int | None:
        """Used by DRF to set the Retry-After header when this throttle limits a request."""
        if self.time_left is None:
            return None
        return retry_after_with_jitter(self.time_left)


class ErgastShortThrottle(RatelimitThrottle):
    group = "ergast"

    def get_ratelimit(self, request: Request, view: APIView) -> tuple[int, int] | None:
        if request.user.is_anonymous:
            # 4 per second
            return (4, 1)
        return None
