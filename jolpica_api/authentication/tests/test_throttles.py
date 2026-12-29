import pytest
from django.contrib.auth.models import User
from django.test import override_settings
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory
from rest_framework.views import APIView

from jolpica_api.authentication.authentication import JWTAuthentication
from jolpica_api.authentication.models import Tier
from jolpica_api.authentication.throttles import CLOUDFLARE_WORKERS_IP, ErgastLongThrottle, ErgastShortThrottle
from jolpica_api.authentication.tokens import issue_access_token

from .conftest import KeyPair

NOW = 1_800_000_000.0


class LimitedView(APIView):
    authentication_classes = []
    permission_classes = []
    throttle_classes = [ErgastLongThrottle, ErgastShortThrottle]

    def get(self, request):
        return Response({})


class JWTLimitedView(LimitedView):
    authentication_classes = [JWTAuthentication]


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


def send_requests(count: int, ip: str = "127.0.0.1", cf_worker: str | None = None, token: str | None = None):
    view = (LimitedView if token is None else JWTLimitedView).as_view()
    headers = {"CF-Worker": cf_worker} if cf_worker is not None else {}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    return [view(APIRequestFactory().get("/", REMOTE_ADDR=ip, headers=headers)) for _ in range(count)]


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


def test_cloudflare_workers_are_limited_per_worker_zone(limits):
    limits(long=(100, 3600), short=(2, 1))

    first = send_requests(3, ip=CLOUDFLARE_WORKERS_IP, cf_worker="first.example.com")
    second = send_requests(2, ip=CLOUDFLARE_WORKERS_IP, cf_worker="second.example.com")

    assert [r.status_code for r in first] == [200, 200, 429]
    assert [r.status_code for r in second] == [200, 200]


def test_cloudflare_workers_without_zone_share_a_limit(limits):
    limits(long=(100, 3600), short=(2, 1))

    send_requests(2, ip=CLOUDFLARE_WORKERS_IP)
    responses = send_requests(1, ip=CLOUDFLARE_WORKERS_IP)

    assert responses[0].status_code == 429


def test_cf_worker_header_ignored_from_other_addresses(limits):
    limits(long=(100, 3600), short=(2, 1))

    send_requests(2, ip="203.0.113.7", cf_worker="first.example.com")
    responses = send_requests(1, ip="203.0.113.7", cf_worker="second.example.com")

    assert responses[0].status_code == 429


# The tests below keep the real limits: 4 per second for anonymous requests, none for authenticated ones.


def test_public_jwt_gets_anonymous_limits_without_affecting_user(limits, user: User, jwt_key: KeyPair):
    public = issue_access_token(user, tier=Tier.PUBLIC).encoded

    responses = send_requests(5, token=public)

    assert [r.status_code for r in responses] == [200, 200, 200, 200, 429]
    assert send_requests(1)[0].status_code == 429  # shares the anonymous limit for its IP
    assert send_requests(1, ip="203.0.113.7", token=public)[0].status_code == 200
    assert send_requests(1, token=issue_access_token(user).encoded)[0].status_code == 200


def test_public_jwt_from_cloudflare_worker_is_limited_per_zone(limits, user: User, jwt_key: KeyPair):
    public = issue_access_token(user, tier=Tier.PUBLIC).encoded

    first = send_requests(5, ip=CLOUDFLARE_WORKERS_IP, cf_worker="first.example.com", token=public)
    second = send_requests(4, ip=CLOUDFLARE_WORKERS_IP, cf_worker="second.example.com", token=public)

    assert [r.status_code for r in first] == [200, 200, 200, 200, 429]
    assert [r.status_code for r in second] == [200, 200, 200, 200]
