from datetime import timedelta
from typing import Any, cast

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import AbstractUser, AnonymousUser, User
from django.core.exceptions import PermissionDenied
from django.core.validators import MaxValueValidator, MinValueValidator
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import path
from django.utils import timezone
from django.utils.cache import add_never_cache_headers
from knox.models import AuthToken

from .models import GENERATE_JWT_PERMISSION, Tier, UserProfile
from .tokens import SigningKeyNotConfiguredError, issue_access_token


class _IssueTokenForm(forms.Form):
    """Offers only the users ``requested_by`` may issue a token for."""

    user: forms.ModelChoiceField = forms.ModelChoiceField(queryset=User.objects.none())

    def __init__(self, *args: Any, requested_by: AbstractUser | AnonymousUser, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # A token carries its user's API permissions (e.g. data import), and a knox token can be exchanged for a
        # JWT, so only superusers may issue either for staff or superusers. Inactive users are excluded because
        # Caddy still accepts their JWTs.
        users = User.objects.filter(is_active=True)
        if not requested_by.is_superuser:
            users = users.filter(is_staff=False, is_superuser=False)
        cast(forms.ModelChoiceField, self.fields["user"]).queryset = users


class GenerateTokenForm(_IssueTokenForm):
    expiry: forms.DateTimeField = forms.DateTimeField(
        required=False,
        help_text="Leave blank for no expiry",
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}),
    )


class GenerateJWTForm(_IssueTokenForm):
    expires_in_days: forms.IntegerField = forms.IntegerField(
        initial=settings.JWT_ADMIN_DEFAULT_LIFETIME.days,
        validators=[MinValueValidator(1), MaxValueValidator(settings.JWT_ADMIN_MAX_LIFETIME.days)],
        help_text=(
            f"1 to {settings.JWT_ADMIN_MAX_LIFETIME.days} days. A JWT can't be revoked on its own, "
            "only by unpublishing its signing key, which revokes every token that key signed."
        ),
    )
    public: forms.BooleanField = forms.BooleanField(
        required=False,
        label="Public token (anonymous rate limits and access)",
        help_text="For apps or browsers with no backend. Anyone can copy the token, so it gets no more than an "
        "anonymous user.",
    )


class AuthTokenAdmin(admin.ModelAdmin):
    list_display = ("digest", "user", "created", "expiry")
    list_filter = ("user",)
    search_fields = ("digest", "user__username")
    raw_id_fields = ("user",)

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path(
                "generate-token/", self.admin_site.admin_view(self.generate_token_view), name="auth_authtoken_generate"
            ),
            path(
                "generate-jwt/", self.admin_site.admin_view(self.generate_jwt_view), name="auth_authtoken_generate_jwt"
            ),
        ]
        return custom_urls + urls

    def generate_token_view(self, request: HttpRequest) -> HttpResponse:
        if not self.has_add_permission(request):
            raise PermissionDenied
        if request.method == "POST":
            form = GenerateTokenForm(request.POST, requested_by=request.user)
            if form.is_valid():
                user = form.cleaned_data["user"]
                expiry = form.cleaned_data["expiry"]
                token_ttl = None
                if expiry:
                    token_ttl = expiry - timezone.now()
                    if token_ttl.total_seconds() <= 0:
                        messages.error(request, "Expiry date must be in the future")
                        return redirect(".")

                # Generate the token
                # knox's custom AuthTokenManager.create returns (instance, token), but its stubs say AuthToken
                created_auth = cast(tuple[AuthToken, str], AuthToken.objects.create(user=user, expiry=token_ttl))
                _, token = created_auth

                # Show the token to the admin
                context = {
                    "token": token,
                    "user": user,
                    "expiry": expiry,
                    "title": "Token Generated",
                    "opts": self.model._meta,
                }
                return render(request, "admin/auth/token_generated.html", context)
        else:
            form = GenerateTokenForm(requested_by=request.user)

        context = {
            "form": form,
            "title": "Generate Auth Token",
            "opts": self.model._meta,
        }
        return render(request, "admin/auth/generate_token.html", context)

    def generate_jwt_view(self, request: HttpRequest) -> HttpResponse:
        if not request.user.has_perm(GENERATE_JWT_PERMISSION):
            raise PermissionDenied
        status = 200
        form = GenerateJWTForm(request.POST or None, requested_by=request.user)
        if request.method == "POST" and form.is_valid():
            user = form.cleaned_data["user"]
            lifetime = timedelta(days=form.cleaned_data["expires_in_days"])
            try:
                tier = Tier.PUBLIC if form.cleaned_data["public"] else None
                token = issue_access_token(user, lifetime=lifetime, tier=tier)
            except SigningKeyNotConfiguredError:
                messages.error(request, "JWT_PRIVATE_KEY is not configured, so JWTs can't be issued.")
                status = 503
            else:
                context = {
                    "token": token.encoded,
                    "user": user,
                    "tier": Tier(token.claims["tier"]).label,
                    "expiry": token.expires_at,
                    "title": "JWT Generated",
                    "opts": self.model._meta,
                }
                response = render(request, "admin/auth/token_generated.html", context)
                add_never_cache_headers(response)
                return response

        context = {
            "form": form,
            "title": "Generate JWT",
            "submit_label": "Generate JWT",
            "opts": self.model._meta,
        }
        return render(request, "admin/auth/generate_token.html", context, status=status)

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context["can_generate_token"] = self.has_add_permission(request)
        extra_context["can_generate_jwt"] = request.user.has_perm(GENERATE_JWT_PERMISSION)
        return super().changelist_view(request, extra_context)


admin.site.unregister(AuthToken)
admin.site.register(AuthToken, AuthTokenAdmin)


class UserProfileInline(admin.StackedInline):
    model = UserProfile
    can_delete = False
    verbose_name_plural = "API profile"


class JolpicaUserAdmin(UserAdmin):
    inlines = [*UserAdmin.inlines, UserProfileInline]


admin.site.unregister(User)
admin.site.register(User, JolpicaUserAdmin)
