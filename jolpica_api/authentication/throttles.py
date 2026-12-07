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

# Spreads out retries from clients limited at the same time, without extending long windows by much.
RETRY_AFTER_JITTER_FRACTION = 0.1
RETRY_AFTER_MAX_JITTER_SECONDS = 60


def retry_after_with_jitter(time_left: int) -> int:
    max_jitter = min(time_left * RETRY_AFTER_JITTER_FRACTION, RETRY_AFTER_MAX_JITTER_SECONDS)
    return max(1, math.ceil(time_left + random.uniform(0, max_jitter)))  # noqa: S311 - not security sensitive


class RatelimitThrottle(BaseThrottle):
    group: str

    def __init__(self) -> None:
        self.time_left: int | None = None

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
