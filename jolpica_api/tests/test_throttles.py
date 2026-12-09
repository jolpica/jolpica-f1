import pytest
from django.test import override_settings
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory
from rest_framework.views import APIView

from jolpica_api.authentication.throttles import ErgastLongThrottle, ErgastShortThrottle

NOW = 1_800_000_000.0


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


@pytest.mark.parametrize(
    ("long", "short", "window"),
    [((2, 3600), (100, 1), 3600), ((100, 3600), (2, 1), 1)],
    ids=["long", "short"],
)
def test_limited_response_has_retry_after_within_window(limits, long, short, window):
    limits(long=long, short=short)

    responses = send_requests(3)

    assert [r.status_code for r in responses] == [200, 200, 429]
    assert 1 <= int(responses[-1]["Retry-After"]) <= window * 1.1 + 1


def test_both_limits_use_longest_retry_after(limits):
    limits(long=(2, 3600), short=(2, 1))

    responses = send_requests(3)

    assert responses[-1].status_code == 429
    assert int(responses[-1]["Retry-After"]) > 1
