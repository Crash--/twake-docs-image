"""The rules that keep a person inside what their organization and their role
give them, from the code review of the twake app."""

import pytest
from rest_framework.test import APIClient

from core import factories

from twake.models import Grant, WorkplaceUser

pytestmark = pytest.mark.django_db

API = "/api/v1.0/twake/"
# groupDocId('acme', 'rh') of the side service
ACME_RH = "b2b-group-7fa0a3f55d63964b97c1d79556dcfcb9"


def client_of(user):
    client = APIClient()
    client.force_login(user)
    return client


@pytest.fixture
def doc(alice):
    WorkplaceUser.objects.create(
        user=alice, workplace_fqdn="alice.acme.example", organization_id="acme"
    )
    return factories.DocumentFactory(
        title="Plan", link_reach="restricted", users=[(alice, "owner")]
    )


def post_group(user, doc, **fields):
    body = {
        "source_kind": "group",
        "name": "RH",
        "role": "reader",
        "organization_id": "acme",
        "external_id": "rh",
        **fields,
    }
    return client_of(user).post(
        f"{API}documents/{doc.pk}/grants/", body, format="json"
    )


# B1: a group grant belongs to the organization of the person who poses it


def test_a_group_of_another_organization_is_refused(doc, alice):
    response = post_group(alice, doc, organization_id="org-b", external_id="direction")
    assert response.status_code == 403
    assert not Grant.objects.exists()


def test_a_group_is_refused_to_a_person_without_an_organization(bob):
    doc = factories.DocumentFactory(link_reach="restricted", users=[(bob, "owner")])
    assert post_group(bob, doc, organization_id="").status_code in (400, 403)
    assert post_group(bob, doc).status_code == 403
    WorkplaceUser.objects.create(user=bob, organization_id="")
    assert post_group(bob, doc).status_code == 403
    assert not Grant.objects.exists()


def test_the_source_of_a_group_is_computed_by_docs(doc, alice):
    response = post_group(
        alice,
        doc,
        source_id="b2b-group-of-someone-else",
        owner_instance="victim.example.net",
        member_count=1000,
    )
    assert response.status_code == 201, response.json()
    grant = Grant.objects.get()
    assert grant.source_id == ACME_RH
    assert grant.owner_instance is None
    assert grant.member_count is None


def test_a_group_needs_its_ldap_id(doc, alice):
    assert post_group(alice, doc, external_id="").status_code == 400
    assert post_group(alice, doc, external_id=None).status_code == 400
    assert not Grant.objects.exists()


def test_the_same_group_again_finds_the_grant_by_the_computed_source(doc, alice):
    assert post_group(alice, doc, source_id="x").status_code == 201
    response = post_group(alice, doc, source_id="y", role="editor")
    assert response.status_code == 200, response.json()
    assert Grant.objects.get().role == "editor"


# C5: the directory ids of the grants are for the people with a role


@pytest.fixture
def group(doc, alice):
    return Grant.objects.create(
        document=doc,
        source_kind="group",
        source_id=ACME_RH,
        name="RH",
        organization_id="acme",
        external_id="rh",
        role="editor",
        member_count=3,
        created_by=alice,
    )


def test_a_link_reader_sees_only_the_display_fields_of_the_grants(doc, group):
    doc.link_reach = "public"
    doc.save()
    stranger = factories.UserFactory(sub="mallory", email="mallory@other.example")
    response = client_of(stranger).get(f"{API}documents/{doc.pk}/grants/")
    assert response.status_code == 200
    assert response.json() == [
        {
            "id": str(group.pk),
            "source_kind": "group",
            "name": "RH",
            "role": "editor",
            "member_count": 3,
        }
    ]


def test_a_person_with_a_role_sees_the_whole_grant(doc, group, bob):
    factories.UserDocumentAccessFactory(document=doc, user=bob, role="reader")
    body = client_of(bob).get(f"{API}documents/{doc.pk}/grants/").json()
    assert (body[0]["organization_id"], body[0]["external_id"]) == ("acme", "rh")


def test_a_stranger_cannot_list_the_grants_of_a_restricted_document(doc, group):
    stranger = factories.UserFactory(sub="mallory", email="mallory@other.example")
    assert client_of(stranger).get(f"{API}documents/{doc.pk}/grants/").status_code == 403
