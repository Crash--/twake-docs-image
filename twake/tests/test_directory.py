"""Whether ldap-rest knows a group in an organization (RV-07)."""

import pytest
import requests
import responses

from twake import directory as ldap

URL = "http://ldap-rest.test"


@pytest.fixture(autouse=True)
def directory(settings):
    """The real lookup here, not the stand-in of the other tests."""
    settings.TWAKE_LDAP_REST_URL = URL + "/"
    settings.TWAKE_LDAP_REST_TOKEN = "ldap-token"


@responses.activate
def test_a_group_of_the_organization_exists():
    responses.get(
        f"{URL}/v1/organizations/acme/groups/rh",
        json={"id": "rh", "organizationId": "acme"},
        match=[
            responses.matchers.header_matcher({"Authorization": "Bearer ldap-token"})
        ],
    )
    assert ldap.group_exists("acme", "rh") is True


@responses.activate
@pytest.mark.parametrize("status", [404, 410])
def test_a_group_ldap_rest_does_not_find_in_the_organization_does_not_exist(status):
    """404: no such group in the organization; 410: the organization is deleted."""
    responses.get(f"{URL}/v1/organizations/acme/groups/direction", status=status)
    assert ldap.group_exists("acme", "direction") is False


@responses.activate
@pytest.mark.parametrize("ids", [("acme", "."), ("acme", ".."), ("..", "rh"), ("acme", "")])
def test_a_dot_segment_is_no_group_and_calls_nothing(ids):
    assert ldap.group_exists(*ids) is False
    assert len(responses.calls) == 0


@responses.activate
def test_an_id_cannot_leave_the_path_of_the_organization():
    responses.get(f"{URL}/v1/organizations/acme/groups/..%2F..%2Fbeta", status=404)
    assert ldap.group_exists("acme", "../../beta") is False


@responses.activate
@pytest.mark.parametrize(
    "answer", [{"status": 500}, {"body": requests.ConnectionError("down")}]
)
def test_a_directory_that_does_not_answer_is_no_answer(answer):
    responses.get(f"{URL}/v1/organizations/acme/groups/rh", **answer)
    with pytest.raises(ldap.DirectoryUnavailable):
        ldap.group_exists("acme", "rh")


def test_no_directory_configured_is_no_answer(settings):
    settings.TWAKE_LDAP_REST_URL = ""
    with pytest.raises(ldap.DirectoryUnavailable):
        ldap.group_exists("acme", "rh")
