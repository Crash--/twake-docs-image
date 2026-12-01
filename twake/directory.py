"""The groups of an organization, as ldap-rest knows them."""

from urllib.parse import quote

from django.conf import settings

import requests


class DirectoryUnavailable(Exception):
    """ldap-rest gave no answer: neither yes nor no."""


def group_exists(organization_id, external_id):
    """Whether the group lies in the branch of the organization: ldap-rest
    answers 404 for an unknown id and for a group of another organization, 410
    for an organization deleted."""
    base = settings.TWAKE_LDAP_REST_URL.rstrip("/")
    if not base:
        raise DirectoryUnavailable("TWAKE_LDAP_REST_URL is not set")
    # requests drops a "." or ".." segment: the URL would name another route
    if {organization_id, external_id} & {"", ".", ".."}:
        return False
    url = (
        f"{base}/v1/organizations/{quote(organization_id, safe='')}"
        f"/groups/{quote(external_id, safe='')}"
    )
    try:
        response = requests.get(
            url,
            headers={"Authorization": f"Bearer {settings.TWAKE_LDAP_REST_TOKEN}"},
            timeout=10,
        )
    except requests.RequestException as error:
        raise DirectoryUnavailable(str(error)) from error
    if response.status_code in (404, 410):
        return False
    if not response.ok:
        raise DirectoryUnavailable(f"GET {url}: {response.status_code}")
    return True
