"""OIDC backend keeping the Workplace address of the user in the session."""

import logging

from core.authentication.backends import (
    OIDCAuthenticationBackend as DocsOIDCAuthenticationBackend,
)

from .models import WorkplaceUser, normalize_instance

logger = logging.getLogger(__name__)

WORKPLACE_FQDN_SESSION_KEY = "twake_workplace_fqdn"
WORKPLACE_FQDN_CLAIM = "workplaceFqdn"


class OIDCAuthenticationBackend(DocsOIDCAuthenticationBackend):
    """
    The `workplaceFqdn` claim names the user's Twake Workplace instance. Docs'
    User model has no field for it: it is kept in the session, next to the id
    token, for the Twake bar and SDK of the front.
    """

    def get_userinfo(self, access_token, id_token, payload):
        user_info = super().get_userinfo(access_token, id_token, payload)
        self._twake_workplace_fqdn = user_info.get(WORKPLACE_FQDN_CLAIM)
        return user_info

    def authenticate(self, request, **kwargs):
        user = super().authenticate(request, **kwargs)
        if user is not None and request is not None:
            fqdn = getattr(self, "_twake_workplace_fqdn", None)
            if fqdn:
                request.session[WORKPLACE_FQDN_SESSION_KEY] = fqdn
                learn_instance(user, normalize_instance(fqdn))
            else:
                request.session.pop(WORKPLACE_FQDN_SESSION_KEY, None)
        return user


def learn_instance(user, host):
    """An account made by a login has no instance in Docs yet: once it is known,
    the grants that name her by it give her their access (astra B1). Read again
    only when the instance changes; a failure never fails the login."""
    if not host:
        return
    workplace, created = WorkplaceUser.objects.get_or_create(
        user=user, defaults={"workplace_fqdn": host}
    )
    if not created:
        if workplace.workplace_fqdn == host:
            return
        workplace.workplace_fqdn = host
        workplace.save(update_fields=["workplace_fqdn"])
    from . import views  # views imports this module

    try:
        views.named_otherwise(user)
    except Exception:
        logger.exception("the grants that name %s by her instance were not read", user.pk)
