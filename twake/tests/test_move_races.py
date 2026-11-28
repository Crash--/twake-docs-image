"""A pointer enters a shared drive at 10:00:00 and leaves it at 10:00:01, the two
moves handled by two replicas of the side service: no grant of the drive may be
left."""

import threading

import pytest
from django.db import connection
from rest_framework.test import APIClient

from core import factories

from twake.models import Grant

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


def in_thread(work):
    """Run `work` in a thread of its own, with a connection of its own."""

    def run():
        try:
            work()
        finally:
            connection.close()

    thread = threading.Thread(target=run)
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


@pytest.mark.parametrize("order", ["in order", "reversed", "together"])
def test_an_entry_and_an_exit_handled_by_two_replicas_leave_no_grant(doc, order):
    start = threading.Barrier(2)

    def replica(gesture):
        def work():
            if order == "together":
                start.wait(10)
            gesture(doc)

        return work

    entry, exit_ = replica(enter), replica(leave)
    if order == "together":
        threads = [in_thread(entry), in_thread(exit_)]
    elif order == "in order":
        threads = [in_thread(entry)]
        threads[0].join()
        threads.append(in_thread(exit_))
    else:
        threads = [in_thread(exit_)]
        threads[0].join()
        threads.append(in_thread(entry))
    for thread in threads:
        thread.join()
    assert drive_grants(doc) == []
