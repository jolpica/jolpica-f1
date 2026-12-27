import pytest
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError

from jolpica_api.authentication.models import Tier, UserProfile, get_profile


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
    ],
)
@pytest.mark.django_db
def test_allowed_origins_invalid(origins):
    user = User.objects.create_user(username="origins_bad")
    with pytest.raises(ValidationError):
        UserProfile(user=user, allowed_origins=origins).full_clean()
