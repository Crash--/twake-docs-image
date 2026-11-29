"""The rules that keep a person inside what their organization and their role
give them, from the code review of the twake app."""

from django.core import mail

import pytest
from rest_framework.test import APIClient

from core import factories, models

from twake.models import Grant, ManagedAccess, WorkplaceUser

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


# B2: the invitations a grant poses for members without an account


T0 = "2026-11-27T10:00:00.000Z"
T1 = "2026-11-27T10:00:01.000Z"
T2 = "2026-11-27T10:00:02.000Z"
DAVE = {"email": "dave@example.com", "sub": "dave", "workplace_fqdn": "dave.example.net"}


@pytest.fixture
def locmem_mail(settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"


def put_members(admin_client, grant, as_of, members):
    response = admin_client.put(
        f"/twake/grants/{grant.pk}/members/",
        {"as_of": as_of, "members": members},
        format="json",
    )
    assert response.status_code == 200, response.json()


def sign_up_by_the_side_service(admin_client):
    admin_client.post("/twake/users/", {"sub": "dave", "email": DAVE["email"]}, format="json")
    return models.User.objects.get(sub="dave")


def sign_up_at_the_first_login():
    return models.User.objects.create(sub="dave", email="Dave@example.com", password="!")


SIGN_UPS = {
    "side service": sign_up_by_the_side_service,
    "first login": lambda admin_client: sign_up_at_the_first_login(),
}


@pytest.mark.parametrize("sign_up", SIGN_UPS.values(), ids=SIGN_UPS.keys())
def test_a_member_who_left_before_signing_up_gets_no_access(
    admin_client, doc, group, sign_up
):
    put_members(admin_client, group, T0, [DAVE])
    assert models.Invitation.objects.filter(email=DAVE["email"], document=doc).exists()
    put_members(admin_client, group, T1, [])
    assert not models.Invitation.objects.filter(document=doc).exists()
    assert doc.get_role(sign_up(admin_client)) is None


@pytest.mark.parametrize("sign_up", SIGN_UPS.values(), ids=SIGN_UPS.keys())
def test_a_converted_invitation_goes_with_the_group(
    admin_client, doc, group, sign_up, locmem_mail
):
    put_members(admin_client, group, T0, [DAVE])
    mail.outbox.clear()
    dave = sign_up(admin_client)
    assert doc.get_role(dave) == "editor"
    assert ManagedAccess.objects.get(access__user=dave).previous_role == ""
    assert not mail.outbox, "the member had their email with the invitation"
    put_members(admin_client, group, T1, [DAVE])
    put_members(admin_client, group, T2, [])
    assert doc.get_role(dave) is None


def test_a_direct_invitation_stays_when_the_group_goes(admin_client, doc, alice, group):
    models.Invitation.objects.create(
        email=DAVE["email"], document=doc, role="reader", issuer=alice
    )
    put_members(admin_client, group, T0, [DAVE])
    put_members(admin_client, group, T1, [])
    assert models.Invitation.objects.get(document=doc).role == "reader"


def test_a_direct_invitation_is_given_back_after_the_group(admin_client, doc, alice, group):
    models.Invitation.objects.create(
        email=DAVE["email"], document=doc, role="reader", issuer=alice
    )
    put_members(admin_client, group, T0, [DAVE])
    dave = sign_up_at_the_first_login()
    assert doc.get_role(dave) == "editor"
    put_members(admin_client, group, T1, [])
    assert doc.get_role(dave) == "reader"


def test_sharing_by_hand_makes_a_grant_invitation_direct(admin_client, doc, alice, group):
    put_members(admin_client, group, T0, [DAVE])
    client_of(alice).post(
        f"{API}documents/{doc.pk}/accesses/",
        {"email": DAVE["email"], "role": "commenter"},
        format="json",
    )
    put_members(admin_client, group, T1, [])
    assert models.Invitation.objects.get(document=doc).role == "commenter"


# C4: the modal changes the role and the name of a group, never a drive


def test_a_patch_cannot_turn_a_group_into_a_drive(doc, alice, group):
    response = client_of(alice).patch(
        f"{API}documents/{doc.pk}/grants/{group.pk}/",
        {
            "source_kind": "shared_drive",
            "source_id": "someone-else-drive",
            "owner_instance": "victim.example.net",
            "organization_id": "org-b",
            "external_id": "direction",
            "role": "reader",
            "name": "Ressources humaines",
        },
        format="json",
    )
    assert response.status_code == 200, response.json()
    group.refresh_from_db()
    assert (group.source_kind, group.source_id, group.owner_instance) == (
        "group",
        ACME_RH,
        None,
    )
    assert (group.organization_id, group.external_id) == ("acme", "rh")
    assert (group.role, group.name) == ("reader", "Ressources humaines")


def test_a_patch_cannot_make_a_group_owner(doc, alice, group):
    response = client_of(alice).patch(
        f"{API}documents/{doc.pk}/grants/{group.pk}/", {"role": "owner"}, format="json"
    )
    assert response.status_code == 400


@pytest.fixture
def drive(doc):
    return Grant.objects.create(
        document=doc,
        source_kind="shared_drive",
        source_id="drive-x",
        owner_instance="acme.example.net",
        role="editor",
    )


def test_the_grant_of_a_drive_is_not_changed_from_the_modal(doc, alice, drive):
    url = f"{API}documents/{doc.pk}/grants/{drive.pk}/"
    assert client_of(alice).patch(url, {"role": "reader"}, format="json").status_code == 403
    assert client_of(alice).delete(url).status_code == 403
    drive.refresh_from_db()
    assert drive.role == "editor"
