"""Gestures delivered at once and in either order: the later one wins, whichever
thread gets the lock first."""

import threading
import time
from unittest import mock

import pytest
from django.db import connection
from rest_framework.test import APIClient

from core import factories, models

from twake.models import DocumentGestures

from .conftest import S2S_TOKEN

pytestmark = pytest.mark.django_db(transaction=True)

EARLIER = "2026-11-28T10:00:00Z"
LATER = "2026-11-28T10:00:02Z"


@pytest.fixture
def doc(alice):
    document = factories.DocumentFactory(title="Plan", users=[(alice, "owner")])
    # Once the row exists, only the lock orders the gestures: creating it at the
    # same time already makes one wait for the other
    DocumentGestures.objects.create(document=document)
    return document


@pytest.fixture
def meet():
    """Make the two gestures meet between the check and the action, the older
    one acting last, as a handler that is slow would."""
    original = models.Document.get_abilities
    barrier = threading.Barrier(2)

    def abilities(self, user):
        try:
            barrier.wait(timeout=1.5)
        except threading.BrokenBarrierError:
            pass
        if threading.current_thread().name == "earlier":
            time.sleep(0.3)
        return original(self, user)

    with mock.patch.object(models.Document, "get_abilities", abilities):
        yield


def run(doc, first, second, together):
    """Deliver the two gestures, one after the other or at once."""
    outcomes = {}

    def deliver(name, payload):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {S2S_TOKEN}")
        try:
            response = client.post(
                f"/twake/documents/{doc.pk}/gestures/apply/",
                {"sub": "alice", **payload},
                format="json",
            )
            outcomes[name] = response.status_code
        finally:
            connection.close()

    threads = [
        threading.Thread(target=deliver, args=(name, payload), name=name)
        for name, payload in (first, second)
    ]
    for thread in threads:
        thread.start()
        if not together:
            thread.join()
    for thread in threads:
        thread.join()
    return outcomes


TRASH = ("earlier", {"field": "trash", "as_of": EARLIER})
RESTORE = ("later", {"field": "restore", "as_of": LATER})


@pytest.mark.parametrize("together", [False, True])
@pytest.mark.parametrize("order", ["in order", "reversed"])
def test_a_trash_and_a_later_restoration_leave_the_document_alive(
    doc, meet, order, together
):
    first, second = (TRASH, RESTORE) if order == "in order" else (RESTORE, TRASH)
    run(doc, first, second, together)
    doc.refresh_from_db()
    assert doc.deleted_at is None
    assert DocumentGestures.objects.get(document=doc).trash_at.second == 2


@pytest.mark.parametrize("together", [False, True])
@pytest.mark.parametrize("order", ["in order", "reversed"])
def test_two_titles_leave_the_later_one(doc, meet, order, together):
    old = ("earlier", {"field": "title", "as_of": EARLIER, "title": "Old"})
    new = ("later", {"field": "title", "as_of": LATER, "title": "New"})
    first, second = (old, new) if order == "in order" else (new, old)
    run(doc, first, second, together)
    doc.refresh_from_db()
    assert doc.title == "New"
    assert DocumentGestures.objects.get(document=doc).title_at.second == 2
