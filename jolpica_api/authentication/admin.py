from datetime import timedelta
from typing import cast

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.core.validators import MaxValueValidator, MinValueValidator
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import path
from django.utils import timezone
from django.utils.cache import add_never_cache_headers
from knox.models import AuthToken

from .models import UserProfile, get_profile
from .tokens import JolpicaAccessToken, SigningKeyNotConfigured


class GenerateTokenForm(forms.Form):
    user: forms.ModelChoiceField = forms.ModelChoiceField(queryset=None)
    expiry: forms.DateTimeField = forms.DateTimeField(
        required=False,
        help_text="Leave blank for no expiry",
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        user_model = get_user_model()
        user_field = self.fields["user"]
        if not isinstance(user_field, forms.ModelChoiceField):
            raise TypeError("Expected 'user' to be a ModelChoiceField")
        user_field.queryset = user_model.objects.all()


class GenerateJWTForm(forms.Form):
    user: forms.ModelChoiceField = forms.ModelChoiceField(queryset=None)
    expires_in_days: forms.IntegerField = forms.IntegerField(
        initial=settings.JWT_ADMIN_DEFAULT_LIFETIME.days,
        validators=[MinValueValidator(1), MaxValueValidator(settings.JWT_ADMIN_MAX_LIFETIME.days)],
        help_text=(
            f"1 to {settings.JWT_ADMIN_MAX_LIFETIME.days} days. The token keeps the user's current tier and origins "
            "until it expires or its signing key is removed from the JWKS."
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        user_field = self.fields["user"]
        if not isinstance(user_field, forms.ModelChoiceField):
            raise TypeError("Expected 'user' to be a ModelChoiceField")
        user_field.queryset = get_user_model().objects.all()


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

    def generate_token_view(self, request):
        if request.method == "POST":
            form = GenerateTokenForm(request.POST)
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
            form = GenerateTokenForm()

        context = {
            "form": form,
            "title": "Generate Auth Token",
            "opts": self.model._meta,
        }
        return render(request, "admin/auth/generate_token.html", context)

    def generate_jwt_view(self, request: HttpRequest) -> HttpResponse:
        # Issuing a JWT grants API access as the chosen user, like creating a knox token
        if not self.has_add_permission(request):
            raise PermissionDenied
        status = 200
        form = GenerateJWTForm(request.POST or None)
        if request.method == "POST" and form.is_valid():
            user = form.cleaned_data["user"]
            lifetime = timedelta(days=form.cleaned_data["expires_in_days"])
            try:
                token = JolpicaAccessToken.for_user(user, lifetime=lifetime)
                encoded = str(token)
            except SigningKeyNotConfigured:
                messages.error(request, "JWT_PRIVATE_KEY is not configured, so JWTs can't be issued.")
                status = 503
            else:
                context = {
                    "token": encoded,
                    "user": user,
                    "tier": get_profile(user).get_tier_display(),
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
        extra_context["show_generate_button"] = True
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
