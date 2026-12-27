import pytest
from django.contrib.auth.models import User
from django.test import Client

from jolpica_api.authentication.models import Tier, UserProfile


@pytest.fixture
def admin_client(db) -> Client:
    admin = User.objects.create_superuser(username="admin_user", password="pw")
    client = Client()
    client.force_login(admin)
    return client


@pytest.mark.django_db
def test_user_admin_has_profile_inline(admin_client: Client):
    user = User.objects.create_user(username="inline_user")
    response = admin_client.get(f"/admin/auth/user/{user.pk}/change/")
    assert response.status_code == 200
    assert b"api_profile-0-tier" in response.content
    assert b"api_profile-0-allowed_origins" in response.content


@pytest.mark.django_db
def test_user_admin_saves_profile(admin_client: Client):
    user = User.objects.create_user(username="inline_save")
    response = admin_client.get(f"/admin/auth/user/{user.pk}/change/")
    form = response.context["adminform"].form
    data = {k: v for k, v in form.initial.items() if v is not None and k not in ("password", "last_login")}
    data.update(
        {
            "username": "inline_save",
            "date_joined_0": "2026-01-01",
            "date_joined_1": "00:00:00",
            "api_profile-TOTAL_FORMS": "1",
            "api_profile-INITIAL_FORMS": "0",
            "api_profile-MIN_NUM_FORMS": "0",
            "api_profile-MAX_NUM_FORMS": "1",
            "api_profile-0-tier": "silver",
            "api_profile-0-allowed_origins": '["https://example.com"]',
            "api_profile-0-user": str(user.pk),
        }
    )
    data.pop("groups", None)
    data.pop("user_permissions", None)
    data.pop("date_joined", None)
    response = admin_client.post(f"/admin/auth/user/{user.pk}/change/", data)
    assert response.status_code == 302, response.context["errors"] if response.context else response
    profile = UserProfile.objects.get(user=user)
    assert profile.tier == Tier.SILVER
    assert profile.allowed_origins == ["https://example.com"]
