"""`POST /twake/documents/{id}/copies/`: a copy made once per key, with its key
written in the transaction that creates it."""

from unittest import mock

import pytest

from core import factories, models

from twake.models import DocumentGestures, WorkplaceUser

from .conftest import named

pytestmark = pytest.mark.django_db

KEY = "alice.example.net:file-1"


@pytest.fixture(autouse=True)
def no_content():
    """No content on the collaboration server to copy."""
    with mock.patch("core.api.viewsets.YHubService") as service:
        service.return_value.get_ydoc.return_value = None
        yield service


@pytest.fixture
def doc(alice, bob):
    return factories.DocumentFactory(
        title="Plan", link_reach="restricted", users=[(alice, "owner"), (bob, "reader")]
    )


@pytest.fixture(autouse=True)
def _workplaces(workplaces):
    """Authors are named by their instance."""


def copy(client, doc, **payload):
    payload = named({"key": KEY, "sub": "alice", **payload})
    return client.post(f"/twake/documents/{doc.pk}/copies/", payload, format="json")


def test_a_copy_is_made_titled_and_keyed(admin_client, doc, alice):
    response = copy(admin_client, doc, title="Plan (Drive copy)")
    assert response.status_code == 201
    body = response.json()
    assert body["created"] is True
    made = models.Document.objects.get(pk=body["id"])
    assert (made.title, made.duplicated_from_id, made.creator_id) == (
        "Plan (Drive copy)",
        doc.pk,
        alice.pk,
    )
    assert made.get_role(alice) == "owner"
    assert DocumentGestures.objects.get(document=made).copied_from == KEY


def test_the_default_title_is_kept_without_one(admin_client, doc):
    response = copy(admin_client, doc)
    assert models.Document.objects.get(pk=response.json()["id"]).title == "Plan (copy)"


def test_the_same_key_gives_the_same_copy(admin_client, doc):
    first = copy(admin_client, doc).json()
    second = copy(admin_client, doc)
    assert (second.status_code, second.json()) == (
        200,
        {"id": first["id"], "created": False},
    )
    assert models.Document.objects.filter(duplicated_from=doc).count() == 1


def test_a_known_key_for_another_document_is_a_conflict(admin_client, doc, alice):
    """The file the key names now points to another document: its old copy is
    not the copy of this one."""
    copy(admin_client, doc)
    other = factories.DocumentFactory(
        title="Other", link_reach="restricted", users=[(alice, "owner")]
    )
    response = copy(admin_client, other)
    assert (response.status_code, response.json()["reason"]) == (409, "key_mismatch")


def test_a_known_key_for_another_person_is_a_conflict(admin_client, doc):
    copy(admin_client, doc)
    response = copy(admin_client, doc, author_email="bob@example.com")
    assert (response.status_code, response.json()["reason"]) == (409, "key_mismatch")


def test_a_copy_that_fails_leaves_no_key(admin_client, doc, no_content):
    no_content.return_value.get_ydoc.side_effect = RuntimeError("down")
    with pytest.raises(RuntimeError):
        copy(admin_client, doc)
    assert not DocumentGestures.objects.filter(copied_from=KEY).exists()


def test_a_person_who_cannot_read_is_refused(admin_client, doc):
    stranger = factories.UserFactory(sub="stranger")
    response = copy(admin_client, doc, sub=stranger.sub)
    assert (response.status_code, response.json()["reason"]) == (403, "forbidden")
    assert not DocumentGestures.objects.filter(copied_from=KEY).exists()


def test_the_copy_belongs_to_the_author_when_one_is_named(admin_client, doc, bob):
    """Alice owns the instance, bob did the copy in Drive."""
    response = copy(admin_client, doc, author_email="BOB@example.com")
    assert response.status_code == 201
    made = models.Document.objects.get(pk=response.json()["id"])
    assert made.creator_id == bob.pk
    assert made.get_role(bob) == "owner"


def test_an_instance_with_a_port_out_of_range_is_a_bad_request(admin_client, doc):
    """Never a 500, which the side service would try twenty times: a 400 it
    dead letters at once."""
    response = post_copy(
        admin_client, doc, author_email="bob@example.com", author_instance="http://bob.example.net:99999"
    )
    assert (response.status_code, response.json()["reason"]) == (400, "invalid_instance")
    gesture = admin_client.post(
        f"/twake/documents/{doc.pk}/gestures/apply/",
        {"field": "title", "as_of": "2026-11-28T10:00:00Z", "title": "T",
         "author_email": "bob@example.com", "author_instance": "http://bob.example.net:99999"},
        format="json",
    )
    assert (gesture.status_code, gesture.json()["reason"]) == (400, "invalid_instance")


def test_an_author_is_found_on_an_instance_with_a_port(admin_client, doc, bob):
    """The stack names the instance with its port when it has one, as Docs
    keeps it: the author is found by her host and her port."""
    WorkplaceUser.objects.filter(user=bob).update(workplace_fqdn="bob.example.net:4660")
    response = post_copy(
        admin_client,
        doc,
        author_email="bob@example.com",
        author_instance="http://bob.example.net:4660",
    )
    assert response.status_code == 201, response.content
    assert models.Document.objects.get(pk=response.json()["id"]).creator_id == bob.pk


def post_copy(client, doc, **author):
    return client.post(
        f"/twake/documents/{doc.pk}/copies/",
        {"key": KEY, "sub": "alice", **author},
        format="json",
    )


def test_an_instance_without_an_active_account_is_a_no_user(admin_client, doc):
    """The side service may then copy in the name of the owner of the source."""
    response = post_copy(
        admin_client,
        doc,
        author_email="bob@example.com",
        author_instance="nowhere.example.net",
    )
    assert (response.status_code, response.json()["reason"]) == (404, "no_user")
    assert not DocumentGestures.objects.filter(copied_from=KEY).exists()


@pytest.mark.parametrize(
    "author",
    [
        {"author_email": "bob@example.com"},
        {"author_instance": "bob.example.net"},
    ],
    ids=["email alone", "instance alone"],
)
def test_an_email_and_an_instance_go_together(admin_client, doc, author):
    response = post_copy(admin_client, doc, **author)
    assert response.status_code == 400
    assert not DocumentGestures.objects.filter(copied_from=KEY).exists()


def test_an_author_who_is_not_who_the_email_says_is_forbidden(admin_client, doc):
    """A net refusal: no fallback to the owner of the source."""
    response = post_copy(
        admin_client,
        doc,
        author_email="alice@example.com",
        author_instance="bob.example.net",
    )
    assert (response.status_code, response.json()["reason"]) == (403, "forbidden")
    assert not DocumentGestures.objects.filter(copied_from=KEY).exists()


def test_several_accounts_on_an_instance_are_forbidden(admin_client, doc):
    twin = factories.UserFactory(sub="twin", email="bob@example.com")
    WorkplaceUser.objects.create(user=twin, workplace_fqdn="bob.example.net")
    response = copy(admin_client, doc, author_email="bob@example.com")
    assert (response.status_code, response.json()["reason"]) == (403, "forbidden")


def test_an_account_with_the_email_of_bob_cannot_copy_as_him(admin_client, doc):
    mallory = factories.UserFactory(sub="mallory", email="BOB@example.com")
    WorkplaceUser.objects.create(user=mallory, workplace_fqdn="mallory.example.net")
    response = post_copy(
        admin_client, doc, author_email="bob@example.com", author_instance="mallory.example.net"
    )
    assert response.status_code == 403
    assert not DocumentGestures.objects.filter(copied_from=KEY).exists()


def test_a_deactivated_author_copies_nothing(admin_client, doc, bob):
    bob.is_active = False
    bob.save()
    response = copy(admin_client, doc, author_email="bob@example.com")
    assert (response.status_code, response.json()["reason"]) == (404, "no_user")
    assert not DocumentGestures.objects.filter(copied_from=KEY).exists()


def test_a_deactivated_person_copies_nothing(admin_client, doc, alice):
    alice.is_active = False
    alice.save()
    response = copy(admin_client, doc)
    assert (response.status_code, response.json()["reason"]) == (404, "no_user")
    assert not DocumentGestures.objects.filter(copied_from=KEY).exists()


def test_an_unknown_document_or_person_says_why(admin_client, doc):
    response = copy(admin_client, doc, sub="nobody")
    assert (response.status_code, response.json()["reason"]) == (404, "no_user")
    doc.delete()
    response = copy(admin_client, doc)
    assert (response.status_code, response.json()["reason"]) == (404, "no_document")
