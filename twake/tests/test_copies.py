"""`POST /twake/documents/{id}/copies/`: a copy made once per key, with its key
written in the transaction that creates it."""

from unittest import mock

import pytest

from core import factories, models

from twake.models import DocumentGestures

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


def copy(client, doc, **payload):
    payload = {"key": KEY, "sub": "alice", **payload}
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


def test_an_author_unknown_or_deactivated_copies_nothing(admin_client, doc, bob):
    bob.is_active = False
    bob.save()
    for email in ("bob@example.com", "nobody@example.com"):
        response = copy(admin_client, doc, author_email=email)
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
