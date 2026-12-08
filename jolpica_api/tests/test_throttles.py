import math

import pytest
from django.test import override_settings
from django_ratelimit.core import _get_window
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory
from rest_framework.views import APIView

from jolpica_api.authentication import throttles
from jolpica_api.authentication.throttles import ErgastLongThrottle, ErgastShortThrottle, retry_after_with_jitter

NOW = 1_800_000_000.0
CLIENT_IP = "127.0.0.1"  # APIRequestFactory's REMOTE_ADDR


class LimitedView(APIView):
    authentication_classes = []
    permission_classes = []
    throttle_classes = [ErgastLongThrottle, ErgastShortThrottle]

    def get(self, request):
        return Response({})


@pytest.fixture
def limits(monkeypatch):
    """Use small limits, an in-memory cache and a frozen clock so windows don't roll over mid-test."""
    monkeypatch.setattr("time.time", lambda: NOW)

    def set_limits(long: tuple[int, int], short: tuple[int, int]):
        monkeypatch.setattr(ErgastLongThrottle, "get_ratelimit", lambda self, request, view: long)
        monkeypatch.setattr(ErgastShortThrottle, "get_ratelimit", lambda self, request, view: short)

    cache = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "throttle-tests"}}
    with override_settings(CACHES=cache):
        yield set_limits


def send_requests(count: int):
    view = LimitedView.as_view()
    return [view(APIRequestFactory().get("/")) for _ in range(count)]


def test_long_limit_sends_retry_after_with_time_left_in_window(limits):
    limits(long=(2, 3600), short=(100, 1))
    time_left = _get_window(CLIENT_IP, 3600) - int(NOW)

    responses = send_requests(3)

    assert [r.status_code for r in responses] == [200, 200, 429]
    retry_after = int(responses[-1]["Retry-After"])
    assert max(1, time_left) <= retry_after <= max(1, math.ceil(time_left + min(time_left * 0.1, 60)))


def test_short_limit_alone_sends_no_retry_after(limits):
    limits(long=(100, 3600), short=(2, 1))

    responses = send_requests(3)

    assert [r.status_code for r in responses] == [200, 200, 429]
    assert "Retry-After" not in responses[-1]


def test_both_limits_use_long_retry_after(limits):
    limits(long=(2, 3600), short=(2, 1))

    responses = send_requests(3)

    assert responses[-1].status_code == 429
    assert "Retry-After" in responses[-1]


@pytest.mark.parametrize(
    ("time_left", "jitter", "expected"),
    [
        (3600, 0.0, 3600),
        (3600, 1.0, 3660),  # jitter capped at 60s
        (100, 0.0, 100),
        (100, 1.0, 110),  # 10% jitter below the cap
        (100, 0.5, 105),
        (5, 0.3, 6),  # rounded up
        (0, 0.0, 1),  # never below 1s
    ],
)
def test_retry_after_with_jitter_bounds(monkeypatch, time_left, jitter, expected):
    # jitter is the fraction of the maximum jitter chosen by random.uniform
    monkeypatch.setattr(throttles.random, "uniform", lambda low, high: low + (high - low) * jitter)

    assert retry_after_with_jitter(time_left) == expected
