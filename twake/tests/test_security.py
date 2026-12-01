"""The rules that keep a person inside what their organization and their role
give them, from the code review of the twake app."""

import datetime
import uuid
from unittest import mock

from django.core import mail
from django.utils import timezone

import pytest
from rest_framework.test import APIClient

from core import factories, models

from twake import directory as directory_module
from twake import events, views
from twake.models import Grant, ManagedAccess, Outbox, WorkplaceUser
from twake.relay import Relay, purge_sent

from .conftest import outbox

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


def test_a_group_the_directory_does_not_know_in_the_organization_is_refused(
    doc, alice, directory
):
    """An invented id, or the id of a group of another organization under the
    organization of the person (twake-qa of 01/12, RV-07)."""
    directory.return_value = False

    response = post_group(alice, doc, external_id="beta-direction")

    assert response.status_code == 400
    assert response.json()["code"] == "unknown_group"
    assert not Grant.objects.exists()
    directory.assert_called_once_with("acme", "beta-direction")


def test_a_group_grant_waits_for_the_directory(doc, alice, directory):
    directory.side_effect = directory_module.DirectoryUnavailable("timeout")

    response = post_group(alice, doc)

    assert response.status_code == 503
    assert not Grant.objects.exists()


@pytest.mark.parametrize("dots", [".", ".."])
def test_a_dot_segment_is_no_group_id(doc, alice, directory, dots):
    """The URL would drop it and ask ldap-rest for the organization itself."""
    response = post_group(alice, doc, external_id=dots)

    assert response.status_code == 400
    assert not Grant.objects.exists()
    directory.assert_not_called()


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


# C1: the role of an owner is changed only by an owner, never the last one


@pytest.fixture
def carol(doc):
    carol = factories.UserFactory(sub="carol", email="carol@example.com")
    factories.UserDocumentAccessFactory(document=doc, user=carol, role="administrator")
    return carol


def share(user, doc, email, role):
    return client_of(user).post(
        f"{API}documents/{doc.pk}/accesses/", {"email": email, "role": role}, format="json"
    )


def test_an_administrator_cannot_demote_an_owner(doc, alice, carol):
    assert share(carol, doc, alice.email, "reader").status_code == 403
    assert doc.get_role(alice) == "owner"


def test_the_last_owner_cannot_demote_themself(doc, alice):
    assert share(alice, doc, alice.email, "reader").status_code == 403
    assert doc.get_role(alice) == "owner"


def test_an_owner_demotes_another_owner(doc, alice, bob):
    factories.UserDocumentAccessFactory(document=doc, user=bob, role="owner")
    assert share(alice, doc, bob.email, "editor").status_code == 200
    assert doc.get_role(bob) == "editor"


def test_an_administrator_changes_the_role_of_an_editor(doc, carol, bob):
    factories.UserDocumentAccessFactory(document=doc, user=bob, role="editor")
    assert share(carol, doc, bob.email, "reader").status_code == 200
    assert doc.get_role(bob) == "reader"


# C2: the reach "authenticated" is refused whatever the form of the request


@pytest.mark.parametrize(
    "upper, form",
    [(False, "json"), (True, "json"), (False, "multipart")],
    ids=["json", "uppercase id", "form body"],
)
def test_the_authenticated_reach_is_refused(doc, alice, upper, form):
    document_id = str(doc.pk).upper() if upper else str(doc.pk)
    response = client_of(alice).put(
        f"/api/v1.0/documents/{document_id}/link-configuration/",
        {"link_reach": "authenticated", "link_role": "reader"},
        format=form,
    )
    assert response.status_code == 400
    doc.refresh_from_db()
    assert doc.link_reach == "restricted"


ID_FORMS = {
    "lowercase": str,
    "uppercase": lambda pk: str(pk).upper(),
    "braces": lambda pk: f"{{{pk}}}",
    "no dashes": lambda pk: pk.hex,
    "urn": lambda pk: pk.urn,
}


@pytest.mark.parametrize("form", ID_FORMS.values(), ids=ID_FORMS.keys())
def test_a_move_by_any_id_the_route_takes_is_caught(
    admin_client, doc, alice, group, bob, form
):
    target = factories.DocumentFactory(users=[(alice, "owner")], link_reach="restricted")
    put_members(admin_client, group, T0, [{"email": bob.email, "sub": "bob"}, DAVE])
    assert doc.get_role(bob) == "editor"
    document_id = form(doc.pk)
    response = client_of(alice).post(
        f"/api/v1.0/documents/{document_id}/move/",
        {"target_document_id": str(target.pk), "position": "first-child"},
        format="json",
    )
    assert response.status_code == 200, response.content
    doc.refresh_from_db()
    assert doc.get_role(bob) == "editor"
    assert ManagedAccess.objects.get(access__user=bob).previous_role == ""
    assert models.Invitation.objects.filter(document=doc, email=DAVE["email"]).exists()
    assert [r.data["id"] for r in outbox(events.DOCUMENT_MOVED)] == [str(doc.pk)]


def test_the_public_reach_is_kept(doc, alice):
    response = client_of(alice).put(
        f"/api/v1.0/documents/{doc.pk}/link-configuration/",
        {"link_reach": "public", "link_role": "reader"},
        format="json",
    )
    assert response.status_code == 200


def test_a_document_already_open_to_the_authenticated_is_still_saved(alice):
    doc = factories.DocumentFactory(link_reach="authenticated", users=[(alice, "owner")])
    doc.title = "Renamed"
    doc.save()
    doc.refresh_from_db()
    assert doc.title == "Renamed"


# C3: the service token acts for a person on the one route that needs it


def test_the_service_token_cannot_trash_a_document_on_the_public_api(doc, on_behalf, alice):
    response = on_behalf(alice).delete(f"/api/v1.0/documents/{doc.pk}/")
    assert response.status_code in (401, 403)
    doc.refresh_from_db()
    assert doc.deleted_at is None


def test_the_service_token_cannot_share_on_the_public_api(doc, on_behalf, alice, bob):
    response = on_behalf(alice).post(
        f"/api/v1.0/documents/{doc.pk}/accesses/",
        {"user_id": str(bob.pk), "role": "reader"},
        format="json",
    )
    assert response.status_code in (401, 403)
    assert doc.get_role(bob) is None


def test_the_service_token_still_reads_a_document_for_a_person(doc, on_behalf, alice):
    response = on_behalf(alice).get(f"/api/v1.0/documents/{doc.pk}/")
    assert response.status_code == 200
    assert response.json()["user_role"] == "owner"


def test_a_deactivated_account_is_refused(doc, on_behalf, alice):
    alice.is_active = False
    alice.save()
    assert on_behalf(alice).get(f"/api/v1.0/documents/{doc.pk}/").status_code in (401, 403)


@pytest.mark.parametrize("token", ["wrong", "é-not-ascii"])
def test_a_wrong_token_is_refused(doc, alice, token):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}", HTTP_X_USER_SUB="alice")
    assert client.get(f"/api/v1.0/documents/{doc.pk}/").status_code in (401, 403)
    admin = APIClient()
    admin.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    assert admin.get("/twake/grants/").status_code in (401, 403)


# C8: sharing again after an invitation expired sends a new one


def expire(invitation, settings):
    models.Invitation.objects.filter(pk=invitation.pk).update(
        created_at=timezone.now()
        - datetime.timedelta(seconds=settings.INVITATION_VALIDITY_DURATION + 60)
    )


def test_sharing_again_after_expiry_sends_a_new_invitation(doc, alice, settings, locmem_mail):
    invitation = models.Invitation.objects.create(
        email=DAVE["email"], document=doc, role="reader", issuer=alice
    )
    expire(invitation, settings)
    mail.outbox.clear()
    response = share(alice, doc, DAVE["email"], "reader")
    assert response.status_code == 201
    assert len(mail.outbox) == 1
    assert not models.Invitation.objects.get(document=doc).is_expired


def test_a_grant_sends_a_new_invitation_after_expiry(admin_client, doc, group, settings, locmem_mail):
    put_members(admin_client, group, T0, [DAVE])
    expire(models.Invitation.objects.get(document=doc), settings)
    mail.outbox.clear()
    put_members(admin_client, group, T1, [{**DAVE, "read_only": True}])
    assert len(mail.outbox) == 1
    invitation = models.Invitation.objects.get(document=doc)
    assert not invitation.is_expired
    assert invitation.role == "reader"
    assert dave_converts(admin_client, doc) == "reader"


def dave_converts(admin_client, doc):
    return doc.get_role(sign_up_by_the_side_service(admin_client))


# C6: the relay publishes with confirmation and purges what it sent


def test_the_relay_asks_the_broker_to_confirm():
    with mock.patch("twake.relay.Connection") as connection:
        Relay(url="amqp://broker").producer()
    assert connection.call_args.kwargs["transport_options"] == {"confirm_publish": True}


def test_the_sent_rows_are_purged_after_a_week():
    old = timezone.now() - datetime.timedelta(days=8)
    recent = timezone.now() - datetime.timedelta(days=1)
    sent_long_ago = Outbox.objects.create(type="t", data={}, sent_at=old)
    sent_yesterday = Outbox.objects.create(type="t", data={}, sent_at=recent)
    pending = Outbox.objects.create(type="t", data={})
    Outbox.objects.filter(pk=pending.pk).update(time=old)
    assert purge_sent() == 1
    assert set(Outbox.objects.values_list("pk", flat=True)) == {
        sent_yesterday.pk,
        pending.pk,
    }
    assert not Outbox.objects.filter(pk=sent_long_ago.pk).exists()


# C7: every call locks the documents in the same order


def test_the_members_of_a_source_lock_the_documents_in_their_order(admin_client, alice):
    first, second = sorted(
        (factories.DocumentFactory(users=[(alice, "owner")]) for _ in range(2)),
        key=lambda d: d.pk,
    )
    for grant_id, document in (("f" * 32, first), ("0" * 32, second)):
        Grant.objects.create(
            id=uuid.UUID(grant_id),
            document=document,
            source_kind="group",
            source_id=ACME_RH,
            role="reader",
        )
    locked = []
    original = views.recompute_accesses

    def recording(document, **kwargs):
        locked.append(document.pk)
        return original(document, **kwargs)

    with mock.patch.object(views, "recompute_accesses", recording):
        response = admin_client.post(
            "/twake/grants/members/",
            {"source_kind": "group", "source_id": ACME_RH, "at": T0, "add": [DAVE]},
            format="json",
        )
    assert response.status_code == 200
    assert locked == [first.pk, second.pk]
