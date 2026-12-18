from django.urls import path

from . import views

urlpatterns = [
    path(r"login/", views.LoginView.as_view(), name="knox_login"),
    path(r"logout/", views.LogoutView.as_view(), name="knox_logout"),
    path(r"logoutall/", views.LogoutAllView.as_view(), name="knox_logoutall"),
    path("", views.auth, name="auth_check"),
]
