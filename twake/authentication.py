"""Authentication of the side service: the server-to-server token, alone or
acting on behalf of a user."""

import hmac

from django.conf import settings

from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

from core import models
from core.authentication import ServerToServerAuthentication

# The only route the side service calls on behalf of a person: it reads a
# document with the rights of that person
ON_BEHALF_ROUTES = {("GET", "documents-detail")}


def is_service_token(token):
    """Whether a token is one of the server-to-server tokens, compared in
    constant time."""
    given = token.encode()
    return any(
        hmac.compare_digest(given, known.encode())
        for known in settings.SERVER_TO_SERVER_API_TOKENS
    )


class TwakeServerToServerAuthentication(ServerToServerAuthentication):
    """The server-to-server authentication of Docs, with a constant-time
    comparison of the token."""

    def authenticate(self, request):
        auth = request.headers.get(self.AUTH_HEADER, "").split(" ")
        if len(auth) != 2 or auth[0] != self.TOKEN_TYPE:
            raise AuthenticationFailed("Invalid authorization header.")
        if not is_service_token(auth[1]):
            raise AuthenticationFailed("Invalid server-to-server token.")


class OnBehalfAuthentication(BaseAuthentication):
    """
    A server-to-server token plus an `X-User-Sub` header: the request runs with
    the rights of that user, through the permissions Docs already has, on the
    routes of `ON_BEHALF_ROUTES` only.

    Without the header the class steps aside, so the session authentication of
    Docs applies as before.
    """

    def authenticate(self, request):
        sub = request.headers.get("X-User-Sub")
        auth = request.headers.get("Authorization", "").split(" ")
        if not sub or len(auth) != 2 or auth[0] != "Bearer":
            return None
        if not is_service_token(auth[1]):
            raise AuthenticationFailed("Invalid server-to-server token.")
        match = request.resolver_match
        if (request.method, match and match.url_name) not in ON_BEHALF_ROUTES:
            raise AuthenticationFailed("Not available on behalf of a user.")
        try:
            return models.User.objects.get(sub=sub, is_active=True), None
        except models.User.DoesNotExist as err:
            raise AuthenticationFailed("Unknown user.") from err

    def authenticate_header(self, request):
        return "Bearer realm='twake'"
