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
@pytest.mark.parametrize(
    ("target", "data", "tier"),
    [
        ({"is_superuser": True}, {"tier": "gold"}, "gold"),
        ({"is_superuser": True}, {}, "silver"),
        ({}, {"tier": "gold"}, None),
        ({"is_superuser": True}, {"tier": "gold", "public": "on"}, None),
    ],
)
def test_superuser_can_override_tier_for_superuser(admin_client: Client, jwt_key, target: dict, data: dict, tier):
    user = User.objects.create_user(username="jwt_tier_target", is_staff=True, **target)
    UserProfile.objects.create(user=user, tier=Tier.SILVER)
    response = admin_client.post(GENERATE_JWT_URL, {"user": user.pk, "expires_in_days": 30} | data)
    if tier is None:
        assert "tier" in response.context["form"].errors
    else:
        assert jwt_key.decode(response.context["token"])["tier"] == tier


@pytest.mark.django_db
def test_tier_override_is_only_offered_to_superusers(jwt_key):
    staff = User.objects.create_user(username="staff", password="pw", is_staff=True)
    staff.user_permissions.add(
        Permission.objects.get(codename="generate_jwt", content_type__app_label="authentication")
    )
    user = User.objects.create_user(username="jwt_tier_target")
    UserProfile.objects.create(user=user, tier=Tier.SILVER)
    client = Client()
    client.force_login(staff)
    assert "tier" not in client.get(GENERATE_JWT_URL).context["form"].fields
    response = client.post(GENERATE_JWT_URL, {"user": user.pk, "expires_in_days": 30, "tier": "gold"})
    assert jwt_key.decode(response.context["token"])["tier"] == "silver"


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
@pytest.mark.parametrize(
    ("app_label", "codename", "token_status", "jwt_status", "shows_jwt_link"),
    [("knox", "add_authtoken", 200, 403, False), ("authentication", "generate_jwt", 403, 200, True)],
)
def test_generating_a_jwt_has_its_own_permission(
    jwt_key, app_label: str, codename: str, token_status: int, jwt_status: int, shows_jwt_link: bool
):
    staff = User.objects.create_user(username="staff", password="pw", is_staff=True)
    staff.user_permissions.add(
        Permission.objects.get(codename=codename, content_type__app_label=app_label),
        Permission.objects.get(codename="view_authtoken", content_type__app_label="knox"),
    )
    client = Client()
    client.force_login(staff)
    assert client.get(GENERATE_TOKEN_URL).status_code == token_status
    assert client.get(GENERATE_JWT_URL).status_code == jwt_status
    assert (GENERATE_JWT_URL.encode() in client.get("/admin/knox/authtoken/").content) == shows_jwt_link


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
    requester.user_permissions.add(
        Permission.objects.get(codename="add_authtoken", content_type__app_label="knox"),
        Permission.objects.get(codename="generate_jwt", content_type__app_label="authentication"),
    )
    user = User.objects.create_user(username="jwt_target", **target)
    client = Client()
    client.force_login(requester)

    response = client.post(url, {"user": user.pk, "expires_in_days": 30})

    assert ("token" in response.context) == allowed
    if not allowed:
        assert "user" in response.context["form"].errors
