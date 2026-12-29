import pytest
from django.contrib.auth.models import Permission, User
from django.test import Client

from jolpica_api.authentication.models import Tier, UserProfile


@pytest.fixture
def admin_client(db) -> Client:
    admin = User.objects.create_superuser(username="admin_user", password="pw")
    client = Client()
    client.force_login(admin)
    return client


GENERATE_JWT_URL = "/admin/knox/authtoken/generate-jwt/"
GENERATE_TOKEN_URL = "/admin/knox/authtoken/generate-token/"


@pytest.mark.django_db
def test_generate_jwt_issues_token(admin_client: Client, jwt_key):
    user = User.objects.create_user(username="jwt_admin_target")
    UserProfile.objects.create(user=user, tier=Tier.SILVER, allowed_origins=["https://example.com"])

    response = admin_client.post(GENERATE_JWT_URL, {"user": user.pk, "expires_in_days": 30})

    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    claims = jwt_key.decode(response.context["token"])
    assert claims["sub"] == str(user.pk)
    assert claims["tier"] == "silver"
    assert response.context["tier"] == "Silver"
    assert claims["origins"] == ["https://example.com"]
    assert claims["exp"] - claims["iat"] == 30 * 24 * 3600
    assert response.context["token"].encode() in response.content


@pytest.mark.django_db
@pytest.mark.parametrize(("public", "tier", "label"), [(True, "public", "Public"), (False, "silver", "Silver")])
def test_generate_jwt_public_checkbox(admin_client: Client, jwt_key, public: bool, tier: str, label: str):
    user = User.objects.create_user(username="jwt_public_target")
    UserProfile.objects.create(user=user, tier=Tier.SILVER)
    data = {"user": user.pk, "expires_in_days": 30} | ({"public": "on"} if public else {})
    response = admin_client.post(GENERATE_JWT_URL, data)
    assert jwt_key.decode(response.context["token"])["tier"] == tier
    assert response.context["tier"] == label


@pytest.mark.django_db
@pytest.mark.parametrize("days", [0, 31])
def test_generate_jwt_rejects_lifetime_out_of_range(admin_client: Client, jwt_key, days: int):
    user = User.objects.create_user(username="jwt_admin_lifetime")
    response = admin_client.post(GENERATE_JWT_URL, {"user": user.pk, "expires_in_days": days})
    assert response.status_code == 200
    assert "expires_in_days" in response.context["form"].errors


@pytest.mark.django_db
def test_generate_jwt_without_key(admin_client: Client, no_jwt_key):
    user = User.objects.create_user(username="jwt_admin_nokey")
    response = admin_client.post(GENERATE_JWT_URL, {"user": user.pk, "expires_in_days": 30})
    assert response.status_code == 503
    assert "token" not in response.context


@pytest.mark.django_db
@pytest.mark.parametrize("url", [GENERATE_JWT_URL, GENERATE_TOKEN_URL])
def test_generate_requires_add_token_permission(jwt_key, url: str):
    staff = User.objects.create_user(username="staff_no_perm", password="pw", is_staff=True)
    client = Client()
    client.force_login(staff)
    assert client.get(url).status_code == 403


@pytest.mark.django_db
@pytest.mark.parametrize("url", [GENERATE_JWT_URL, GENERATE_TOKEN_URL])
@pytest.mark.parametrize(
    ("requester_is_superuser", "target", "allowed"),
    [
        (False, {}, True),
        (False, {"is_active": False}, False),
        (False, {"is_staff": True}, False),
        (False, {"is_superuser": True}, False),
        (True, {"is_staff": True}, True),
        (True, {"is_active": False}, False),
    ],
)
def test_generate_target_users(jwt_key, url: str, requester_is_superuser: bool, target: dict, allowed: bool):
    requester = User.objects.create_user(
        username="requester", password="pw", is_staff=True, is_superuser=requester_is_superuser
    )
    requester.user_permissions.add(Permission.objects.get(codename="add_authtoken", content_type__app_label="knox"))
    user = User.objects.create_user(username="jwt_target", **target)
    client = Client()
    client.force_login(requester)

    response = client.post(url, {"user": user.pk, "expires_in_days": 30})

    assert ("token" in response.context) == allowed
    if not allowed:
        assert "user" in response.context["form"].errors
