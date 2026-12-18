import knox.views
from django.http.request import HttpRequest
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .authentication import BasicAuthentication, TokenAuthentication


class LoginView(knox.views.LoginView):
    authentication_classes = [BasicAuthentication]


class LogoutView(knox.views.LogoutView):
    authentication_classes = [TokenAuthentication]


class LogoutAllView(knox.views.LogoutAllView):
    authentication_classes = [TokenAuthentication]


@api_view(["GET"])
def auth(request: HttpRequest):
    return Response(
        data={
            "user": str(request.user),
        },
        status=200,
    )
