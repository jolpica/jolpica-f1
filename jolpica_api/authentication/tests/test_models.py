import pytest
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.forms import modelform_factory

from jolpica_api.authentication.models import UserProfile, validate_allowed_origins


@pytest.mark.parametrize(
    "origins",
    [
        [],
        ["https://example.com"],
        ["http://localhost:3000", "https://a.co.uk"],
        ["http://a.com:443", "https://a.com:80"],
    ],
)
def test_allowed_origins_valid(origins):
    validate_allowed_origins(origins)


@pytest.mark.parametrize(
    "origins",
    [
        "https://example.com",
        ["https://example.com/"],
        ["example.com"],
        ["ftp://example.com"],
        ["https://Example.com"],
        ["https://a.com,https://b.com"],
        ["https://a.com:443"],
        ["http://a.com:80"],
        ["https://a.com\n"],
        [123],
        ["https://a.com", "https://a.com"],
    ],
)
def test_allowed_origins_invalid(origins):
    with pytest.raises(ValidationError):
        validate_allowed_origins(origins)


@pytest.mark.django_db
@pytest.mark.parametrize("cleared", ["", "null"])
def test_cleared_allowed_origins_are_saved_as_empty(cleared: str):
    profile = UserProfile.objects.create(
        user=User.objects.create_user(username="cleared"), allowed_origins=["https://a.com"]
    )
    form = modelform_factory(UserProfile, fields=["tier", "allowed_origins"])(
        {"tier": "gold", "allowed_origins": cleared}, instance=profile
    )
    assert form.is_valid()
    form.save()
    profile.refresh_from_db()
    assert profile.allowed_origins == []
