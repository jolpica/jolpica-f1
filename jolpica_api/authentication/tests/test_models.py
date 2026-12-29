import pytest
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.forms import modelform_factory

from jolpica_api.authentication.models import Tier, UserProfile

ALLOWED_ORIGINS_FIELD = UserProfile._meta.get_field("allowed_origins")


@pytest.mark.parametrize(
    "origins",
    [
        [],
        ["https://example.com"],
        ["http://localhost:3000", "https://a.co.uk"],
        ["http://a.com:443", "https://a.com:80"],
    ],
)
def test_allowed_origins_valid(origins: list[str]):
    ALLOWED_ORIGINS_FIELD.clean(origins, None)


@pytest.mark.parametrize(
    "origins",
    [
        ["https://example.com/"],
        ["example.com"],
        ["ftp://example.com"],
        ["https://Example.com"],
        ["https://a.com,https://b.com"],
        ["https://a.com:443"],
        ["http://a.com:80"],
        ["https://a.com\n"],
        ["https://a.com", "https://a.com"],
    ],
)
def test_allowed_origins_invalid(origins: list[str]):
    with pytest.raises(ValidationError):
        ALLOWED_ORIGINS_FIELD.clean(origins, None)


def _admin_form(profile: UserProfile, allowed_origins: str):
    form_class = modelform_factory(UserProfile, fields=["tier", "allowed_origins"])
    return form_class({"tier": "gold", "allowed_origins": allowed_origins}, instance=profile)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("submitted", "saved"),
    [
        ("", []),
        ("https://a.com, http://localhost:3000", ["https://a.com", "http://localhost:3000"]),
    ],
)
def test_admin_form_saves_comma_separated_origins(submitted: str, saved: list[str]):
    profile = UserProfile.objects.create(
        user=User.objects.create_user(username="cleared"), allowed_origins=["https://b.com"]
    )
    form = _admin_form(profile, submitted)
    assert form.is_valid(), form.errors
    form.save()
    profile.refresh_from_db()
    assert profile.allowed_origins == saved


@pytest.mark.django_db
@pytest.mark.parametrize("submitted", ["https://a.com,", "https://a.com,https://a.com", "null"])
def test_admin_form_rejects_invalid_origins(submitted: str):
    profile = UserProfile.objects.create(user=User.objects.create_user(username="invalid"))
    assert not _admin_form(profile, submitted).is_valid()


def test_profile_tier_cannot_be_public(user: User):
    with pytest.raises(ValidationError, match="tier"):
        UserProfile(user=user, tier=Tier.PUBLIC).full_clean()
