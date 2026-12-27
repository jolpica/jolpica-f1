from io import StringIO

import pytest
from django.contrib.auth.models import User
from django.core.management import CommandError, call_command

from jolpica_api.authentication.models import UserProfile


@pytest.mark.django_db
def test_check_allowed_origins_passes_when_all_valid():
    user = User.objects.create_user(username="good_origins")
    UserProfile.objects.create(user=user, allowed_origins=["https://example.com", "http://localhost:3000"])
    out = StringIO()

    call_command("check_allowed_origins", stdout=out)

    assert "All 1 profiles have valid allowed_origins" in out.getvalue()


@pytest.mark.django_db
def test_check_allowed_origins_reports_invalid_stored_values():
    ok = User.objects.create_user(username="ok_origins")
    bad = User.objects.create_user(username="bad_origins")
    UserProfile.objects.create(user=ok, allowed_origins=["https://example.com"])
    # .create() skips validators, standing in for rows saved before validation was tightened.
    UserProfile.objects.create(user=bad, allowed_origins=["https://app.example.com:443", "https://a..com"])
    out = StringIO()

    with pytest.raises(CommandError, match="1 of 2 profiles"):
        call_command("check_allowed_origins", stdout=out)

    report = out.getvalue()
    assert "bad_origins" in report
    assert "'https://app.example.com:443'" in report
    assert "default port" in report
    assert "'https://a..com'" in report
    assert "ok_origins" not in report


@pytest.mark.django_db
def test_check_allowed_origins_reports_non_list_value():
    user = User.objects.create_user(username="string_origins")
    UserProfile.objects.create(user=user, allowed_origins="https://example.com")
    out = StringIO()

    with pytest.raises(CommandError, match="1 of 1 profiles"):
        call_command("check_allowed_origins", stdout=out)

    assert "string_origins" in out.getvalue()
    assert "Must be a list of origins" in out.getvalue()
