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


GENERATE_JWT_URL = "/admin/knox/authtoken/generate-jwt/"


def _issued_claims(response, key) -> dict:
    import jwt

    token = response.context["token"]
    return jwt.decode(
        token, key.public_pem, algorithms=["RS256"], audience="jolpica-f1-api", issuer="https://api.jolpi.ca"
    )


@pytest.mark.django_db
def test_knox_changelist_links_to_generate_jwt(admin_client: Client):
    response = admin_client.get("/admin/knox/authtoken/")
    assert GENERATE_JWT_URL.encode() in response.content


@pytest.mark.django_db
def test_generate_jwt_form_defaults_to_30_days(admin_client: Client, jwt_key):
    response = admin_client.get(GENERATE_JWT_URL)
    assert response.status_code == 200
    assert response.context["form"]["expires_in_days"].initial == 30


@pytest.mark.django_db
def test_generate_jwt_issues_token(admin_client: Client, jwt_key):
    user = User.objects.create_user(username="jwt_admin_target")
    UserProfile.objects.create(user=user, tier=Tier.SILVER, allowed_origins=["https://example.com"])

    response = admin_client.post(GENERATE_JWT_URL, {"user": user.pk, "expires_in_days": 30})

    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    claims = _issued_claims(response, jwt_key)
    assert claims["sub"] == str(user.pk)
    assert claims["tier"] == "silver"
    assert claims["origins"] == ["https://example.com"]
    assert claims["exp"] - claims["iat"] == 30 * 24 * 3600
    assert response.context["token"].encode() in response.content


@pytest.mark.django_db
def test_generate_jwt_custom_expiry(admin_client: Client, jwt_key):
    user = User.objects.create_user(username="jwt_admin_365")
    response = admin_client.post(GENERATE_JWT_URL, {"user": user.pk, "expires_in_days": 365})
    claims = _issued_claims(response, jwt_key)
    assert claims["exp"] - claims["iat"] == 365 * 24 * 3600


@pytest.mark.parametrize("days", [0, 366, -1])
@pytest.mark.django_db
def test_generate_jwt_rejects_out_of_range_expiry(admin_client: Client, jwt_key, days: int):
    user = User.objects.create_user(username="jwt_admin_bad")
    response = admin_client.post(GENERATE_JWT_URL, {"user": user.pk, "expires_in_days": days})
    assert response.status_code == 200
    assert "token" not in response.context
    assert response.context["form"].errors["expires_in_days"]


@pytest.mark.django_db
def test_generate_jwt_without_key(admin_client: Client, no_jwt_key):
    user = User.objects.create_user(username="jwt_admin_nokey")
    response = admin_client.post(GENERATE_JWT_URL, {"user": user.pk, "expires_in_days": 30})
    assert response.status_code == 503
    assert "token" not in response.context


@pytest.mark.django_db
def test_generate_jwt_requires_add_token_permission(jwt_key):
    staff = User.objects.create_user(username="staff_no_perm", password="pw", is_staff=True)
    client = Client()
    client.force_login(staff)
    assert client.get(GENERATE_JWT_URL).status_code == 403


@pytest.mark.django_db
def test_generate_jwt_requires_staff(jwt_key):
    assert Client().get(GENERATE_JWT_URL).status_code == 302


@pytest.mark.django_db
def test_user_admin_shows_origin_validation_error(admin_client: Client):
    user = User.objects.create_user(username="inline_bad_origin")
    response = admin_client.get(f"/admin/auth/user/{user.pk}/change/")
    form = response.context["adminform"].form
    data = {k: v for k, v in form.initial.items() if v is not None and k not in ("password", "last_login")}
    data.update(
        {
            "username": "inline_bad_origin",
            "date_joined_0": "2026-01-01",
            "date_joined_1": "00:00:00",
            "api_profile-TOTAL_FORMS": "1",
            "api_profile-INITIAL_FORMS": "0",
            "api_profile-MIN_NUM_FORMS": "0",
            "api_profile-MAX_NUM_FORMS": "1",
            "api_profile-0-tier": "free",
            "api_profile-0-allowed_origins": '["https://app.example.com:443"]',
            "api_profile-0-user": str(user.pk),
        }
    )
    for key in ("groups", "user_permissions", "date_joined"):
        data.pop(key, None)

    response = admin_client.post(f"/admin/auth/user/{user.pk}/change/", data)

    assert response.status_code == 200
    content = response.content.decode()
    assert "https://app.example.com:443" in content
    assert "must not include the default port :443" in content
    assert not UserProfile.objects.filter(user=user).exists()
