"""A pointer enters a shared drive at 10:00:00 and leaves it at 10:00:01, the two
moves handled by two replicas of the side service: no grant of the drive may be
left."""

import threading
import time
from unittest import mock

import pytest
from django.db import connection
from rest_framework.test import APIClient

from core import factories

from twake import views
from twake.models import DocumentGestures, Grant

from .conftest import S2S_TOKEN

pytestmark = pytest.mark.django_db(transaction=True)

ENTRY = "2026-11-28T10:00:00Z"
EXIT = "2026-11-28T10:00:01Z"
DRIVE = {
    "source_id": "drive-x",
    "owner_instance": "acme.example.net",
    "name": "Drive X",
}


@pytest.fixture
def doc(alice):
    return factories.DocumentFactory(
        title="Plan", link_reach="restricted", users=[(alice, "owner")]
    )


def client():
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {S2S_TOKEN}")
    return api


def drive_grants(doc):
    return list(Grant.objects.filter(document=doc, source_id=DRIVE["source_id"]))


def in_thread(work, name=None, start=True):
    """Run `work` in a thread of its own, with a connection of its own."""

    def run():
        try:
            work()
        finally:
            connection.close()

    thread = threading.Thread(target=run, name=name)
    if start:
        thread.start()
    return thread


@pytest.mark.xfail(
    strict=True, reason="the date, then the effects: the race the move route closes"
)
def test_the_flow_in_two_steps_leaves_the_grant_after_an_exit(doc):
    """The flow of the side service before the move is applied by Docs: it takes
    the date, then does the effects on the grants. The exit takes its date after
    the entry but acts before it, so the grant of the entry is posed last."""
    entry_dated = threading.Event()
    exit_done = threading.Event()
    url = f"/twake/documents/{doc.pk}/"

    def entry():
        response = client().post(
            f"{url}gestures/apply/", {"field": "move", "as_of": ENTRY}, format="json"
        )
        assert response.status_code == 200
        entry_dated.set()
        assert exit_done.wait(10)
        response = client().post(
            f"{url}grants/", {**DRIVE, "role": "editor"}, format="json"
        )
        assert response.status_code == 201

    def leave():
        assert entry_dated.wait(10)
        response = client().post(
            f"{url}gestures/apply/", {"field": "move", "as_of": EXIT}, format="json"
        )
        assert response.status_code == 200
        for grant in drive_grants(doc):
            client().delete(f"{url}grants/{grant.pk}/")
        exit_done.set()

    for thread in (in_thread(entry), in_thread(leave)):
        thread.join()
    assert drive_grants(doc) == []


def move(doc, as_of, **payload):
    return client().post(
        f"/twake/documents/{doc.pk}/gestures/apply/",
        {"field": "move", "as_of": as_of, **payload},
        format="json",
    )


def enter(doc):
    return move(doc, ENTRY, arrived=DRIVE)


def leave(doc):
    return move(doc, EXIT, left=DRIVE["source_id"])


@pytest.mark.parametrize("first", ["entry", "exit"])
def test_an_entry_and_an_exit_forced_to_cross_leave_no_grant(doc, first):
    """Both moves are inside the gesture at the same time and the entry acts
    last: only the lock on the dates of the document orders them."""
    # Once the row exists, only the lock orders the moves: creating it at the
    # same time already makes one wait for the other
    DocumentGestures.objects.create(document=doc)
    barrier = threading.Barrier(2)
    original = views.do_gesture

    def crossing(*args, **kwargs):
        try:
            barrier.wait(timeout=1.5)
        except threading.BrokenBarrierError:
            pass
        if threading.current_thread().name == "entry":
            time.sleep(0.5)
        return original(*args, **kwargs)

    threads = {}
    for name, gesture in (("entry", enter), ("exit", leave)):
        threads[name] = in_thread(lambda gesture=gesture: gesture(doc), name, start=False)
    order = ["entry", "exit"] if first == "entry" else ["exit", "entry"]
    with mock.patch.object(views, "do_gesture", crossing):
        for name in order:
            threads[name].start()
            time.sleep(0.05)
        for thread in threads.values():
            thread.join()
    assert drive_grants(doc) == []
