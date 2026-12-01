"""Settings of the Twake image of Docs: the upstream classes plus the twake app.

Selected with DJANGO_SETTINGS_MODULE=twake_settings, the upstream code is not
modified.
"""

import os

from configurations import values
from impress import settings as impress


class TwakeMixin:
    """What the twake app needs from the settings."""

    ROOT_URLCONF = "twake.urls"

    # 30 days instead of the 7 upstream: a recipient who has no Docs account yet
    # gets it from the Workplace, days later (story I4).
    INVITATION_VALIDITY_DURATION = values.PositiveIntegerValue(
        30 * 24 * 3600,
        environ_name="TWAKE_INVITATION_VALIDITY_DURATION",
        environ_prefix=None,
    )
    # Where the outbox relay publishes the events of Docs. Empty: no relay.
    TWAKE_AMQP_URL = values.Value(
        "", environ_name="TWAKE_AMQP_URL", environ_prefix=None
    )
    TWAKE_AMQP_EXCHANGE = values.Value(
        "activity", environ_name="TWAKE_AMQP_EXCHANGE", environ_prefix=None
    )
    # Where a group shared with is checked to belong to the organization.
    # Empty: no group can be shared with.
    TWAKE_LDAP_REST_URL = values.Value(
        "", environ_name="TWAKE_LDAP_REST_URL", environ_prefix=None
    )
    TWAKE_LDAP_REST_TOKEN = values.Value(
        "", environ_name="TWAKE_LDAP_REST_TOKEN", environ_prefix=None
    )
    # The look of Twake: the sheet is served by the front of the fork
    # (public/twake-theme, /twake/ being the admin routes of this app), the
    # customization file comes with the twake app.
    FRONTEND_CSS_URL = values.Value(
        "/twake-theme/theme.css",
        environ_name="FRONTEND_CSS_URL",
        environ_prefix=None,
    )
    THEME_CUSTOMIZATION_FILE_PATH = values.Value(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "twake", "theme.json"),
        environ_name="THEME_CUSTOMIZATION_FILE_PATH",
        environ_prefix=None,
    )

    @classmethod
    def pre_setup(cls):
        """Add the twake app and its authentication to the upstream settings.

        Before setup: django-configurations copies the attributes to the settings
        module between pre_setup and post_setup, so a rebinding must happen here.
        """
        super().pre_setup()
        if "twake" not in cls.INSTALLED_APPS:
            cls.INSTALLED_APPS = [*cls.INSTALLED_APPS, "twake"]
        cls.REST_FRAMEWORK = {
            **cls.REST_FRAMEWORK,
            "DEFAULT_AUTHENTICATION_CLASSES": (
                "twake.authentication.OnBehalfAuthentication",
                *cls.REST_FRAMEWORK["DEFAULT_AUTHENTICATION_CLASSES"],
            ),
        }
        cls.AUTHENTICATION_BACKENDS = [
            "twake.oidc.OIDCAuthenticationBackend"
            if backend == "core.authentication.backends.OIDCAuthenticationBackend"
            else backend
            for backend in cls.AUTHENTICATION_BACKENDS
        ]
        cls.MIDDLEWARE = [
            *cls.MIDDLEWARE,
            "twake.middleware.ActorMiddleware",
            "twake.middleware.DocumentMovedMiddleware",
            "twake.middleware.LeaveHeldByGrantMiddleware",
        ]


class Development(TwakeMixin, impress.Development):
    """Development settings with the twake app."""


class Production(TwakeMixin, impress.Production):
    """Production settings with the twake app."""

    # The side service calls the admin routes on the process itself, over plain
    # http, as the probes are: a redirect to https is a call that fails. They
    # are not served by the front proxy. Kept a list: upstream appends /metrics
    # to it in place.
    SECURE_REDIRECT_EXEMPT = [*impress.Production.SECURE_REDIRECT_EXEMPT, "^twake/"]


class Test(TwakeMixin, impress.Test):
    """Test settings with the twake app."""


class Devbox(Production):
    """Production settings on a plain http stack: nothing is redirected to https
    and the cookies are not marked secure. For a development stack only."""

    SECURE_SSL_REDIRECT = False
    SECURE_HSTS_SECONDS = 0
    SECURE_HSTS_PRELOAD = False
    SECURE_HSTS_INCLUDE_SUBDOMAINS = False
    SECURE_PROXY_SSL_HEADER = None
    CSRF_COOKIE_SECURE = False
    SESSION_COOKIE_SECURE = False
    CONVERSION_API_SECURE = False
