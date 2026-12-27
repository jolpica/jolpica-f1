import pytest
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError

from jolpica_api.authentication.models import Tier, UserProfile, get_profile, validate_allowed_origins


@pytest.mark.django_db
def test_get_profile_creates_free_profile_on_demand():
    user = User.objects.create_user(username="profile_user")
    assert not UserProfile.objects.filter(user=user).exists()

    profile = get_profile(user)

    assert profile.tier == Tier.FREE
    assert profile.allowed_origins == []
    assert get_profile(user).pk == profile.pk


@pytest.mark.django_db
def test_get_profile_returns_existing_profile():
    user = User.objects.create_user(username="gold_user")
    UserProfile.objects.create(user=user, tier=Tier.GOLD, allowed_origins=["https://example.com"])

    profile = get_profile(user)

    assert profile.tier == Tier.GOLD
    assert profile.allowed_origins == ["https://example.com"]


def test_tier_values():
    assert [t.value for t in Tier] == ["free", "bronze", "silver", "gold"]


@pytest.mark.parametrize(
    "origins",
    [
        [],
        ["https://example.com"],
        ["http://localhost:3000", "https://sub.example.co.uk"],
        ["http://localhost"],
        ["https://xn--bcher-kva.example"],
        ["https://my-app.example.com"],
        ["https://a.com:8443", "http://a.com:443", "https://a.com:80"],
        ["https://a.com:1", "https://a.com:65535"],
        ["http://127.0.0.1:8000", "https://10.0.0.1"],
        ["https://" + "a" * 63 + ".com"],
        ["https://1password.com"],
    ],
)
@pytest.mark.django_db
def test_allowed_origins_valid(origins):
    user = User.objects.create_user(username="origins_ok")
    UserProfile(user=user, allowed_origins=origins).full_clean()


@pytest.mark.parametrize(
    "origins",
    [
        "https://example.com",
        ["https://example.com/"],
        ["https://example.com/path"],
        ["example.com"],
        ["ftp://example.com"],
        ["https://a.com,https://b.com"],
        ["https://Example.com"],
        [123],
        ["https://example.com", "https://example.com"],
        # Browsers omit the default port from the Origin header
        ["https://a.com:443"],
        ["http://a.com:80"],
        # Out-of-range or non-canonical ports
        ["https://a.com:0"],
        ["https://a.com:65536"],
        ["https://a.com:99999"],
        ["https://a.com:08080"],
        ["https://a.com:"],
        # Malformed hosts
        ["https://a.com."],
        ["https://-a"],
        ["https://a-"],
        ["https://a.-b.com"],
        ["https://a..com"],
        ["https://.a.com"],
        ["https://a_b.com"],
        ["https://" + "a" * 64 + ".com"],
        ["https://" + ".".join(["a" * 63] * 4)],
        ["https://"],
        # IPv4 must be canonical dotted-quad; IPv6 is not supported
        ["https://256.0.0.1"],
        ["https://127.0.0.01"],
        ["https://1.2.3"],
        ["https://a.123"],
        ["http://[::1]:8000"],
        # Surrounding whitespace or userinfo
        [" https://a.com"],
        ["https://a.com\n"],
        ["https://user@a.com"],
    ],
)
@pytest.mark.django_db
def test_allowed_origins_invalid(origins):
    user = User.objects.create_user(username="origins_bad")
    with pytest.raises(ValidationError):
        UserProfile(user=user, allowed_origins=origins).full_clean()


@pytest.mark.parametrize(
    "origin",
    [
        "https://example.com",
        "http://localhost",
        "http://localhost:3000",
        "https://sub.example.co.uk",
        "https://xn--bcher-kva.example",
        "https://a-b.example.com",
        "https://a.com:8443",
        "http://a.com:443",
        "https://a.com:80",
        "https://a.com:1",
        "https://a.com:65535",
        "http://127.0.0.1:8000",
        "http://192.168.0.1",
        "https://" + "a" * 63 + ".com",
    ],
)
def test_validate_origin_accepts(origin):
    validate_allowed_origins([origin])


@pytest.mark.parametrize(
    ("origin", "message"),
    [
        ("https://a.com:443", "default port"),
        ("http://a.com:80", "default port"),
        ("https://a.com:0", "port"),
        ("https://a.com:65536", "port"),
        ("https://a.com:99999", "port"),
        ("https://a.com:080", "port"),
        ("https://a.com:", "port"),
        ("https://a.com.", "host"),
        ("https://-a", "host"),
        ("https://a-", "host"),
        ("https://a.-b.com", "host"),
        ("https://a-.b.com", "host"),
        ("https://a..com", "host"),
        ("https://.a.com", "host"),
        ("https://", "host"),
        ("https://" + "a" * 64 + ".com", "host"),
        ("https://" + ".".join(["a" * 63] * 4), "host"),
        ("https://a_b.com", "host"),
        ("http://256.1.1.1", "host"),
        ("http://1.2.3", "host"),
        ("http://01.2.3.4", "host"),
        ("http://[::1]", "host"),
        ("http://[::1]:8000", "host"),
        ("https://Example.com", "lowercase"),
        ("HTTPS://example.com", "lowercase"),
        ("ftp://example.com", "http:// or https://"),
        ("example.com", "http:// or https://"),
        ("https://example.com/", "path"),
        ("https://example.com/path", "path"),
        ("https://a.com,https://b.com", "comma"),
        ("https://user@a.com", "host"),
        ("https://a.com?x", "host"),
        (" https://a.com", "http:// or https://"),
        ("https://a.com ", "host"),
        ("https://a.com\n", "host"),
        ("https://a.com:8080\n", "port"),
    ],
)
def test_validate_origin_rejects_with_reason(origin, message):
    with pytest.raises(ValidationError) as exc:
        validate_allowed_origins([origin])
    text = " ".join(exc.value.messages)
    assert repr(origin) in text
    assert message in text


def test_validate_origin_rejects_duplicates():
    with pytest.raises(ValidationError, match="repeat"):
        validate_allowed_origins(["https://a.com", "https://a.com"])


def test_validate_origin_reports_every_bad_origin():
    with pytest.raises(ValidationError) as exc:
        validate_allowed_origins(["https://a.com:443", "https://ok.com", "https://a..com"])
    text = " ".join(exc.value.messages)
    assert "'https://a.com:443'" in text
    assert "'https://a..com'" in text
    assert "ok.com" not in text
