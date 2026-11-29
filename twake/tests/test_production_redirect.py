"""The redirect to https of the Production settings spares the admin routes."""

from django.test import Client, override_settings

import pytest

import twake_settings

pytestmark = pytest.mark.django_db

PRODUCTION = {
    "SECURE_SSL_REDIRECT": True,
    "SECURE_REDIRECT_EXEMPT": twake_settings.Production.SECURE_REDIRECT_EXEMPT,
}


def test_production_keeps_the_upstream_exemptions():
    """The probes stay exempt next to the admin routes."""
    exempt = twake_settings.Production.SECURE_REDIRECT_EXEMPT
    assert "^twake/" in exempt
    assert {"^__lbheartbeat__", "^__heartbeat__"} <= set(exempt)


@override_settings(**PRODUCTION)
def test_an_admin_route_called_over_http_is_not_redirected():
    """The side service calls the backend inside the cluster, in plain http."""
    response = Client().get("/twake/users/")
    assert response.status_code != 301
    assert response.status_code in (401, 403)


@override_settings(**PRODUCTION)
def test_a_public_route_over_http_is_still_redirected():
    """The routes the front calls keep the redirect to https."""
    for path in ("/api/v1.0/documents/", "/api/v1.0/twake/session/"):
        response = Client().get(path)
        assert response.status_code == 301
        assert response["Location"].startswith("https://")
