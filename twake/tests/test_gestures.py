"""`POST /twake/documents/{id}/gestures/apply/`: a gesture of Drive applied and
dated in one transaction, refused when older than the last one."""

import datetime
import uuid

from django.core import mail

import pytest

from core import factories, models

from twake import views
from twake.models import DocumentGestures, Grant, GrantMember, WorkplaceUser

from .conftest import named

pytestmark = pytest.mark.django_db

T1 = "2026-11-28T10:00:00Z"
T2 = "2026-11-28T10:00:02Z"
T3 = "2026-11-28T10:00:05Z"


@pytest.fixture
def doc(alice, bob):
    return factories.DocumentFactory(
        title="Plan", link_reach="restricted", users=[(alice, "owner"), (bob, "reader")]
    )


@pytest.fixture(autouse=True)
def _workplaces(workplaces):
    """Authors are named by their instance."""


def apply(client, doc, **payload):
    payload = named({"sub": "alice", **payload})
    return client.post(
        f"/twake/documents/{doc.pk}/gestures/apply/", payload, format="json"
    )


def date_of(doc, column):
    row = DocumentGestures.objects.filter(document=doc).first()
    value = getattr(row, column, None)
    return value.isoformat()[:19] if value else None


def reload(doc):
    doc.refresh_from_db()
    return doc


def test_a_trash_is_done_and_dated_at_the_time_of_the_gesture(admin_client, doc):
    response = apply(admin_client, doc, field="trash", as_of=T1)
    assert (response.status_code, response.json()) == (200, {"applied": True})
    assert reload(doc).deleted_at is not None
    assert date_of(doc, "trash_at") == "2026-11-28T10:00:00"


def test_a_restoration_is_done_and_dated(admin_client, doc):
    apply(admin_client, doc, field="trash", as_of=T1)
    response = apply(admin_client, doc, field="restore", as_of=T2)
    assert response.status_code == 200
    assert reload(doc).deleted_at is None
    assert date_of(doc, "trash_at") == "2026-11-28T10:00:02"


def test_a_title_is_done_and_dated(admin_client, doc):
    response = apply(admin_client, doc, field="title", as_of=T1, title="Renamed")
    assert response.status_code == 200
    assert reload(doc).title == "Renamed"
    assert date_of(doc, "title_at") == "2026-11-28T10:00:00"
    assert date_of(doc, "trash_at") is None


def test_a_move_only_dates(admin_client, doc):
    response = apply(admin_client, doc, field="move", as_of=T1)
    assert response.status_code == 200
    assert date_of(doc, "moved_at") == "2026-11-28T10:00:00"
    assert reload(doc).deleted_at is None


def test_a_move_needs_no_person_the_others_do(admin_client, doc):
    url = f"/twake/documents/{doc.pk}/gestures/apply/"
    response = admin_client.post(url, {"field": "move", "as_of": T1}, format="json")
    assert response.status_code == 200
    assert date_of(doc, "moved_at") == "2026-11-28T10:00:00"
    for field in ("trash", "restore"):
        response = admin_client.post(url, {"field": field, "as_of": T2}, format="json")
        assert response.status_code == 400
    response = admin_client.post(
        url, {"field": "title", "as_of": T2, "title": "A"}, format="json"
    )
    assert response.status_code == 400


def test_an_older_gesture_is_refused_and_does_nothing(admin_client, doc):
    apply(admin_client, doc, field="title", as_of=T2, title="New")
    response = apply(admin_client, doc, field="title", as_of=T1, title="Old")
    assert (response.status_code, response.json()) == (409, {"applied": False})
    assert reload(doc).title == "New"
    assert date_of(doc, "title_at") == "2026-11-28T10:00:02"


def test_an_equal_date_is_accepted_so_a_replay_is_idempotent(admin_client, doc):
    for _ in range(2):
        assert apply(admin_client, doc, field="trash", as_of=T1).status_code == 200
    assert reload(doc).deleted_at is not None
    assert apply(admin_client, doc, field="move", as_of=T1).status_code == 200
    assert apply(admin_client, doc, field="move", as_of=T1).status_code == 200


def test_the_dates_of_the_kinds_are_independent(admin_client, doc):
    apply(admin_client, doc, field="title", as_of=T2, title="B")
    assert apply(admin_client, doc, field="trash", as_of=T1).status_code == 200
    assert apply(admin_client, doc, field="move", as_of=T1).status_code == 200


def test_a_trash_of_a_trashed_document_and_a_restoration_of_a_live_one_do_nothing(
    admin_client, doc
):
    assert apply(admin_client, doc, field="restore", as_of=T1).status_code == 200
    assert reload(doc).deleted_at is None
    apply(admin_client, doc, field="trash", as_of=T2)
    trashed_at = reload(doc).deleted_at
    assert apply(admin_client, doc, field="trash", as_of=T3).status_code == 200
    assert reload(doc).deleted_at == trashed_at


def test_a_restoration_then_an_older_trash_leaves_the_document_alive(admin_client, doc):
    """Delivered in the wrong order."""
    assert apply(admin_client, doc, field="restore", as_of=T2).status_code == 200
    assert apply(admin_client, doc, field="trash", as_of=T1).status_code == 409
    assert reload(doc).deleted_at is None
    assert date_of(doc, "trash_at") == "2026-11-28T10:00:02"


def test_a_trash_then_a_restoration_in_order(admin_client, doc):
    assert apply(admin_client, doc, field="trash", as_of=T1).status_code == 200
    assert apply(admin_client, doc, field="restore", as_of=T2).status_code == 200
    assert reload(doc).deleted_at is None
    assert date_of(doc, "trash_at") == "2026-11-28T10:00:02"


@pytest.mark.parametrize(
    "extra",
    [
        {"field": "trash"},
        {"field": "title", "title": "Nope"},
    ],
)
def test_a_reader_is_refused_and_nothing_is_dated(admin_client, doc, extra):
    response = apply(admin_client, doc, sub="bob", as_of=T1, **extra)
    assert (response.status_code, response.json()) == (
        403,
        {"applied": False, "reason": "forbidden"},
    )
    assert reload(doc).deleted_at is None
    assert reload(doc).title == "Plan"
    assert date_of(doc, "trash_at") is None
    assert date_of(doc, "title_at") is None


def test_only_an_owner_restores(admin_client, doc, bob):
    apply(admin_client, doc, field="trash", as_of=T1)
    response = apply(admin_client, doc, sub="bob", field="restore", as_of=T2)
    assert response.status_code == 403
    assert reload(doc).deleted_at is not None
    assert date_of(doc, "trash_at") == "2026-11-28T10:00:00"


def test_an_unknown_document_or_person_says_why(admin_client, doc):
    response = admin_client.post(
        f"/twake/documents/{uuid.uuid4()}/gestures/apply/",
        {"field": "move", "as_of": T1, "sub": "alice"},
        format="json",
    )
    assert (response.status_code, response.json()["reason"]) == (404, "no_document")
    response = apply(admin_client, doc, sub="nobody", field="trash", as_of=T1)
    assert (response.status_code, response.json()["reason"]) == (404, "no_user")


def test_the_payload_is_checked(admin_client, doc):
    assert apply(admin_client, doc, field="other", as_of=T1).status_code == 400
    assert apply(admin_client, doc, field="trash").status_code == 400
    assert apply(admin_client, doc, field="title", as_of=T1).status_code == 400


def test_the_service_token_is_required(session_client, doc):
    assert apply(session_client, doc, field="move", as_of=T1).status_code in (401, 403)


DRIVE = {"source_id": "drive-x", "owner_instance": "acme.example.net", "name": "X"}


def drive_ids(doc):
    return list(
        doc.twake_grants.filter(source_kind="shared_drive").values_list(
            "source_id", flat=True
        )
    )


def test_a_move_swaps_the_grants_of_the_drives(admin_client, doc):
    first = apply(admin_client, doc, field="move", as_of=T1, arrived=DRIVE)
    assert (first.status_code, first.json()) == (200, {"applied": True})
    grant = doc.twake_grants.get()
    assert (grant.name, grant.owner_instance, grant.role) == (
        "X",
        "acme.example.net",
        "editor",
    )
    other = {**DRIVE, "source_id": "drive-y"}
    apply(admin_client, doc, field="move", as_of=T2, left="drive-x", arrived=other)
    assert drive_ids(doc) == ["drive-y"]
    assert date_of(doc, "moved_at") == "2026-11-28T10:00:02"


def test_a_replayed_move_leaves_the_same_state(admin_client, doc):
    for _ in range(2):
        response = apply(admin_client, doc, field="move", as_of=T1, arrived=DRIVE)
        assert response.status_code == 200
    assert drive_ids(doc) == ["drive-x"]
    for _ in range(2):
        response = apply(admin_client, doc, field="move", as_of=T2, left="drive-x")
        assert response.status_code == 200
    assert drive_ids(doc) == []


def test_an_older_move_does_not_touch_the_grants(admin_client, doc):
    apply(admin_client, doc, field="move", as_of=T2, left="drive-x")
    response = apply(admin_client, doc, field="move", as_of=T1, arrived=DRIVE)
    assert (response.status_code, response.json()) == (409, {"applied": False})
    assert drive_ids(doc) == []


def test_an_older_move_still_takes_the_document_out_of_the_drive_it_left(
    admin_client, doc
):
    """Out of drive-x at T2, moved again at T3 with no drive, delivered last:
    the drive left keeps no grant (fuzz of 30/11, input « 00113arrrved01330 »)."""
    apply(admin_client, doc, field="move", as_of=T1, arrived=DRIVE)
    apply(admin_client, doc, field="move", as_of=T3)
    apply(admin_client, doc, field="move", as_of=T2, left="drive-x")
    assert drive_ids(doc) == []


def test_an_older_move_between_drives_ends_as_the_date_order(admin_client, doc):
    """drive-x to drive-y at T2, then drive-y to drive-y at T3, delivered first:
    the document is in drive-y only."""
    other = {**DRIVE, "source_id": "drive-y"}
    apply(admin_client, doc, field="move", as_of=T1, arrived=DRIVE)
    apply(admin_client, doc, field="move", as_of=T3, left="drive-y", arrived=other)
    apply(admin_client, doc, field="move", as_of=T2, left="drive-x", arrived=other)
    assert drive_ids(doc) == ["drive-y"]


def test_an_older_move_without_a_person_counts_the_drive_a_newer_move_left_as_held(
    admin_client, doc
):
    """No person: pointer 1 left drive-x for drive-y at T1, pointer 2 left
    drive-x for drive-z at T3, delivered first. drive-x lost its grant to the
    newer move: the older one is not refused for it (review of b10fa28)."""
    apply(admin_client, doc, field="move", as_of="2026-11-28T09:00:00Z", arrived=DRIVE)
    z = {**DRIVE, "source_id": "drive-z"}
    y = {**DRIVE, "source_id": "drive-y"}
    assert move_without_person(admin_client, doc, as_of=T3, left="drive-x", arrived=z).status_code == 200
    response = move_without_person(admin_client, doc, as_of=T1, left="drive-x", arrived=y)
    assert response.status_code == 200
    assert sorted(drive_ids(doc)) == ["drive-y", "drive-z"]


def test_a_move_without_a_person_that_nothing_proves_yet_says_so(admin_client, doc):
    """No person, one pointer: T1 drive-x to drive-y, T3 drive-y to drive-z, T3
    delivered first. drive-y has no grant yet: the refusal says unproven, so
    that the service tries it again once the older move came (review of
    b10fa28, case 1)."""
    apply(admin_client, doc, field="move", as_of="2026-11-28T09:00:00Z", arrived=DRIVE)
    y = {**DRIVE, "source_id": "drive-y"}
    z = {**DRIVE, "source_id": "drive-z"}
    response = move_without_person(admin_client, doc, as_of=T3, left="drive-y", arrived=z)
    assert (response.status_code, response.json()["reason"]) == (403, "unproven")
    assert move_without_person(admin_client, doc, as_of=T1, left="drive-x", arrived=y).status_code == 200
    assert move_without_person(admin_client, doc, as_of=T3, left="drive-y", arrived=z).status_code == 200
    assert drive_ids(doc) == ["drive-z"]


def test_a_move_by_someone_who_cannot_manage_is_refused(admin_client, doc):
    response = apply(
        admin_client, doc, sub="bob", field="move", as_of=T1, arrived=DRIVE
    )
    assert (response.status_code, response.json()) == (
        403,
        {"applied": False, "reason": "forbidden"},
    )
    assert drive_ids(doc) == []
    assert date_of(doc, "moved_at") is None


def test_a_move_by_an_owner_is_applied(admin_client, doc):
    response = apply(admin_client, doc, field="move", as_of=T1, arrived=DRIVE)
    assert response.status_code == 200
    assert drive_ids(doc) == ["drive-x"]


def move_without_person(client, doc, **payload):
    return client.post(
        f"/twake/documents/{doc.pk}/gestures/apply/",
        named({"field": "move", **payload}),
        format="json",
    )


def test_a_move_without_a_person_poses_no_grant_on_a_document_that_was_not_in_a_drive(
    admin_client, doc
):
    """In a drive of an organization nobody acts, so nothing proves that the
    document was in the drive it says it left."""
    # Naming a drive it left, an older move may still prove it: unproven
    for left, reason in (({}, "forbidden"), ({"left": "drive-y"}, "unproven")):
        response = move_without_person(
            admin_client, doc, as_of=T1, arrived=DRIVE, **left
        )
        assert (response.status_code, response.json()) == (
            403,
            {"applied": False, "reason": reason},
        )
    assert drive_ids(doc) == []
    assert date_of(doc, "moved_at") is None


def test_a_move_without_a_person_swaps_the_grant_of_the_drive_it_left(
    admin_client, doc
):
    other = {**DRIVE, "source_id": "drive-y"}
    apply(admin_client, doc, field="move", as_of=T1, arrived=other)
    response = move_without_person(
        admin_client, doc, as_of=T2, left="drive-y", arrived=DRIVE
    )
    assert response.status_code == 200
    assert drive_ids(doc) == ["drive-x"]
    replay = move_without_person(
        admin_client, doc, as_of=T2, left="drive-y", arrived=DRIVE
    )
    assert replay.status_code == 200
    assert drive_ids(doc) == ["drive-x"]


def test_a_member_of_both_drives_keeps_the_document_through_a_move(
    admin_client, doc, alice
):
    """Docs knows the members of drive-x from another of its documents: the grant
    the move poses has them at once, so frank, in both drives, keeps his access
    and gets no second e-mail (twake-qa of 01/12, MOV-22)."""
    frank, gina, erin = (
        factories.UserFactory(email=f"{name}@example.com") for name in ("frank", "gina", "erin")
    )
    as_of = datetime.datetime(2026, 11, 28, 9, tzinfo=datetime.UTC)
    sibling = factories.DocumentFactory(users=[(alice, "owner")])
    on_sibling = Grant.objects.create(
        document=sibling,
        source_kind="shared_drive",
        members_as_of=as_of,
        role="editor",
        **DRIVE,
    )
    for person in (frank, erin):
        GrantMember.objects.create(grant=on_sibling, email=person.email, at=as_of)
    apply(admin_client, doc, field="move", as_of=T1, arrived={**DRIVE, "source_id": "drive-y"})
    in_y = doc.twake_grants.get()
    for person in (frank, gina):
        GrantMember.objects.create(grant=in_y, email=person.email, at=as_of)
    views.recompute_accesses(doc, notify=False)
    frank_access = models.DocumentAccess.objects.get(document=doc, user=frank)
    mail.outbox.clear()

    response = apply(admin_client, doc, field="move", as_of=T2, left="drive-y", arrived=DRIVE)

    assert response.status_code == 200
    assert models.DocumentAccess.objects.get(document=doc, user=frank).pk == frank_access.pk
    assert not models.DocumentAccess.objects.filter(document=doc, user=gina).exists()
    assert models.DocumentAccess.objects.get(document=doc, user=erin).role == "editor"
    assert [m.to for m in mail.outbox] == [[erin.email]]
    in_x = doc.twake_grants.get()
    assert (in_x.source_id, in_x.members_as_of, in_x.member_count) == ("drive-x", as_of, 2)

    # The list the stack gives next changes nothing
    later = admin_client.put(
        f"/twake/grants/{in_x.pk}/members/",
        {
            "as_of": "2026-11-28T10:00:10Z",
            "members": [
                {"email": p.email, "read_only": False} for p in (frank, erin)
            ],
        },
        format="json",
    )
    assert later.status_code == 200, later.json()
    assert len(mail.outbox) == 1
    assert models.DocumentAccess.objects.get(document=doc, user=frank).pk == frank_access.pk


def test_a_move_gives_the_members_it_carries_even_to_a_drive_docs_does_not_know(
    admin_client, doc
):
    """The stack sends the members of the drive entered with the move: Docs needs
    no other document of that drive (MOV-22, option b)."""
    frank, gina, erin = (
        factories.UserFactory(email=f"{name}@example.com")
        for name in ("frank", "gina", "erin")
    )
    apply(admin_client, doc, field="move", as_of=T1, arrived={**DRIVE, "source_id": "drive-y"})
    for person in (frank, gina):
        GrantMember.objects.create(
            grant=doc.twake_grants.get(), email=person.email, at=datetime.datetime(2026, 11, 28, 9, tzinfo=datetime.UTC)
        )
    views.recompute_accesses(doc, notify=False)
    frank_access = models.DocumentAccess.objects.get(document=doc, user=frank)
    mail.outbox.clear()
    members = [
        {"email": frank.email, "read_only": False},
        {"email": erin.email, "read_only": True},
    ]

    response = apply(
        admin_client,
        doc,
        field="move",
        as_of=T2,
        left="drive-y",
        arrived={**DRIVE, "members": members, "members_as_of": "2026-11-28T10:00:01Z"},
    )

    assert response.status_code == 200, response.json()
    assert models.DocumentAccess.objects.get(document=doc, user=frank).pk == frank_access.pk
    assert not models.DocumentAccess.objects.filter(document=doc, user=gina).exists()
    assert models.DocumentAccess.objects.get(document=doc, user=erin).role == "reader"
    assert [m.to for m in mail.outbox] == [[erin.email]]
    in_x = doc.twake_grants.get()
    assert (in_x.source_id, in_x.member_count) == ("drive-x", 2)
    assert in_x.members_as_of.isoformat()[:19] == "2026-11-28T10:00:01"

    # The list the stack gives next, newer, changes nothing; an older one is refused
    def put(as_of):
        return admin_client.put(
            f"/twake/grants/{in_x.pk}/members/",
            {"as_of": as_of, "members": members},
            format="json",
        )

    assert put("2026-11-28T10:00:00Z").status_code == 409
    assert put("2026-11-28T10:00:10Z").status_code == 200
    assert len(mail.outbox) == 1


def test_the_members_of_a_move_and_their_date_go_together(admin_client, doc):
    response = apply(
        admin_client,
        doc,
        field="move",
        as_of=T1,
        arrived={**DRIVE, "members": [{"email": "frank@example.com"}]},
    )
    assert response.status_code == 400


@pytest.fixture
def in_drive_x(admin_client, doc):
    """The document sits in drive X, so the rule of the drive left would let a
    move without a person through."""
    apply(admin_client, doc, field="move", as_of=T1, arrived=DRIVE)
    return doc


Y = {**DRIVE, "source_id": "drive-y"}


def test_a_move_by_a_reader_named_by_email_is_refused_in_an_organization(
    admin_client, in_drive_x
):
    """Bob reads the document and is a member of both drives."""
    response = move_without_person(
        admin_client,
        in_drive_x,
        as_of=T2,
        left="drive-x",
        arrived=Y,
        author_email="Bob@Example.com",
    )
    assert (response.status_code, response.json()) == (
        403,
        {"applied": False, "reason": "forbidden"},
    )
    assert drive_ids(in_drive_x) == ["drive-x"]
    assert date_of(in_drive_x, "moved_at") == "2026-11-28T10:00:00"


def test_a_move_by_a_reader_is_refused_when_the_owner_of_the_instance_is_given(
    admin_client, in_drive_x
):
    response = apply(
        admin_client,
        in_drive_x,
        field="move",
        as_of=T2,
        left="drive-x",
        arrived=Y,
        author_email="bob@example.com",
    )
    assert response.status_code == 403
    assert drive_ids(in_drive_x) == ["drive-x"]


def test_an_author_unknown_to_docs_cannot_move(admin_client, in_drive_x):
    response = move_without_person(
        admin_client,
        in_drive_x,
        as_of=T2,
        arrived=Y,
        author_email="nobody@example.com",
        author_instance="nowhere.example.net",
    )
    assert response.status_code == 403
    assert drive_ids(in_drive_x) == ["drive-x"]


def test_a_move_by_a_manager_named_by_email_is_applied(admin_client, in_drive_x):
    response = move_without_person(
        admin_client,
        in_drive_x,
        as_of=T2,
        left="drive-x",
        arrived=Y,
        author_email="ALICE@example.com",
    )
    assert response.status_code == 200
    assert drive_ids(in_drive_x) == ["drive-y"]
    both = apply(
        admin_client,
        in_drive_x,
        field="move",
        as_of=T3,
        left="drive-y",
        arrived=DRIVE,
        author_email="alice@example.com",
    )
    assert both.status_code == 200
    assert drive_ids(in_drive_x) == ["drive-x"]


@pytest.fixture
def erin(doc):
    user = factories.UserFactory(sub="erin", email="erin@example.com")
    WorkplaceUser.objects.create(user=user, workplace_fqdn="erin.example.net")
    models.DocumentAccess.objects.create(document=doc, user=user, role="editor")
    return user


def test_the_author_acts_instead_of_the_owner_of_the_instance(
    admin_client, doc, erin
):
    """In the drive of alice, bob (a reader) renames: the rights are his, not the
    ones of alice who owns the instance."""
    response = apply(
        admin_client, doc, field="title", as_of=T1, title="Bob", author_email="BOB@example.com"
    )
    assert (response.status_code, response.json()) == (
        403,
        {"applied": False, "reason": "forbidden"},
    )
    assert reload(doc).title == "Plan"
    assert date_of(doc, "title_at") is None
    response = apply(
        admin_client, doc, field="title", as_of=T1, title="Erin", author_email="erin@example.com"
    )
    assert response.status_code == 200
    assert reload(doc).title == "Erin"


def test_an_editor_who_is_the_author_cannot_trash_or_restore(admin_client, doc, erin):
    response = apply(
        admin_client, doc, field="trash", as_of=T1, author_email="erin@example.com"
    )
    assert response.status_code == 403
    assert reload(doc).deleted_at is None
    apply(admin_client, doc, field="trash", as_of=T1)
    response = apply(
        admin_client, doc, field="restore", as_of=T2, author_email="erin@example.com"
    )
    assert response.status_code == 403
    assert reload(doc).deleted_at is not None


def test_a_move_by_a_manager_passes_in_the_drive_of_an_owner_without_rights(
    admin_client, doc
):
    """Bob owns the instance and cannot manage the document; alice, who can,
    did the move."""
    response = apply(
        admin_client,
        doc,
        sub="bob",
        field="move",
        as_of=T1,
        arrived=DRIVE,
        author_email="alice@example.com",
    )
    assert response.status_code == 200
    assert drive_ids(doc) == ["drive-x"]


def test_an_author_unknown_or_deactivated_does_nothing_in_a_gesture(
    admin_client, doc, erin
):
    erin.is_active = False
    erin.save()
    for email, instance in (
        ("erin@example.com", "erin.example.net"),
        ("nobody@example.com", "nowhere.example.net"),
    ):
        response = apply(
            admin_client,
            doc,
            field="title",
            as_of=T1,
            title="X",
            author_email=email,
            author_instance=instance,
        )
        assert (response.status_code, response.json()["reason"]) == (403, "forbidden")
    assert reload(doc).title == "Plan"


def title_by(client, doc, **author):
    return apply(client, doc, field="title", as_of=T1, title="Hijacked", **author)


def assert_refused(response, doc):
    assert (response.status_code, response.json()["reason"]) == (403, "forbidden")
    assert reload(doc).title == "Plan"


def test_an_account_with_the_email_of_alice_in_another_case_cannot_act_as_her(
    admin_client, doc
):
    """The email is not unique in Docs: it only confirms the account found by
    the instance."""
    mallory = factories.UserFactory(sub="mallory", email="ALICE@Example.COM")
    WorkplaceUser.objects.create(user=mallory, workplace_fqdn="mallory.example.net")
    response = title_by(
        admin_client,
        doc,
        author_email="alice@example.com",
        author_instance="https://mallory.example.net",
    )
    assert_refused(response, doc)
    response = move_without_person(
        admin_client,
        doc,
        as_of=T1,
        arrived=DRIVE,
        author_email="alice@example.com",
        author_instance="mallory.example.net",
    )
    assert response.status_code == 403
    assert drive_ids(doc) == []


def test_an_account_without_an_instance_cannot_act_by_its_email(admin_client, doc):
    factories.UserFactory(sub="mallory", email="ALICE@Example.COM")
    response = title_by(
        admin_client, doc, author_email="alice@example.com", author_instance="x.example.net"
    )
    assert_refused(response, doc)


@pytest.mark.parametrize(
    "author",
    [
        {"author_email": "alice@example.com"},
        {"author_instance": "https://alice.example.net"},
    ],
    ids=["email alone", "instance alone"],
)
@pytest.mark.parametrize("field", ["title", "move"])
def test_an_email_and_an_instance_go_together(admin_client, doc, author, field):
    response = admin_client.post(
        f"/twake/documents/{doc.pk}/gestures/apply/",
        {"field": field, "as_of": T1, "title": "Hijacked", "arrived": DRIVE, **author},
        format="json",
    )
    assert response.status_code == 400
    assert reload(doc).title == "Plan"
    assert drive_ids(doc) == []


def test_several_accounts_on_an_instance_refuse_the_author(admin_client, doc, erin):
    twin = factories.UserFactory(sub="twin", email="erin@example.com")
    WorkplaceUser.objects.create(user=twin, workplace_fqdn="erin.example.net")
    assert_refused(title_by(admin_client, doc, author_email="erin@example.com"), doc)


def test_an_author_whose_email_differs_from_the_account_of_the_instance_is_refused(
    admin_client, doc
):
    response = title_by(
        admin_client,
        doc,
        author_email="alice@example.com",
        author_instance="https://bob.example.net",
    )
    assert_refused(response, doc)


def test_the_instance_is_compared_by_its_host(admin_client, doc, erin):
    for instance in ("https://ERIN.example.net/", "erin.example.net", "erin.example.net:8443"):
        response = apply(
            admin_client,
            doc,
            field="title",
            as_of=T1,
            title=f"By {instance}",
            author_email="erin@example.com",
            author_instance=instance,
        )
        assert response.status_code == 200
    assert reload(doc).title.startswith("By ")


def test_a_deactivated_person_makes_no_gesture(admin_client, in_drive_x, alice):
    alice.is_active = False
    alice.save()
    for payload in (
        {"sub": "alice", "field": "title", "title": "Hi", "as_of": T2},
        {"sub": "alice", "field": "move", "as_of": T2, "left": "drive-x"},
    ):
        response = admin_client.post(
            f"/twake/documents/{in_drive_x.pk}/gestures/apply/", payload, format="json"
        )
        assert (response.status_code, response.json()["reason"]) == (404, "no_user")
    response = move_without_person(
        admin_client, in_drive_x, as_of=T2, left="drive-x", author_email="alice@example.com"
    )
    assert (response.status_code, response.json()["reason"]) == (403, "forbidden")
    assert drive_ids(in_drive_x) == ["drive-x"]


def test_an_exit_without_a_person_only_removes(admin_client, doc):
    apply(admin_client, doc, field="move", as_of=T1, arrived=DRIVE)
    response = move_without_person(admin_client, doc, as_of=T2, left="drive-x")
    assert response.status_code == 200
    assert drive_ids(doc) == []
