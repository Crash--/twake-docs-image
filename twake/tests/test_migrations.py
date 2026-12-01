"""Data migrations of the twake app, played on a database that already has rows."""

import pytest

pytestmark = pytest.mark.django_db(transaction=True)

AT = "2026-11-27T10:00:00Z"


def test_0007_marks_the_invitations_grants_posed_before_0006(migrator):
    old = migrator.apply_initial_migration(("twake", "0006_managedinvitation"))
    User = old.apps.get_model("core", "User")
    Document = old.apps.get_model("core", "Document")
    Invitation = old.apps.get_model("core", "Invitation")
    Grant = old.apps.get_model("twake", "Grant")
    GrantMember = old.apps.get_model("twake", "GrantMember")
    alice = User.objects.create(sub="alice", email="alice@example.com", password="!")
    doc = Document.objects.create(path="0000000", depth=1, title="Plan", creator=alice)
    other = Document.objects.create(path="0000001", depth=1, title="Other", creator=alice)
    grant = Grant.objects.create(
        document=doc, source_kind="group", source_id="g", role="editor"
    )
    for email, removed in (("dave@example.com", False), ("erin@example.com", True)):
        GrantMember.objects.create(grant=grant, email=email, at=AT, removed=removed)
    posed = Invitation.objects.create(email="Dave@example.com", document=doc, role="editor")
    left = Invitation.objects.create(email="erin@example.com", document=doc, role="editor")
    by_hand = Invitation.objects.create(
        email="frank@example.com", document=doc, role="reader", issuer=alice
    )
    GrantMember.objects.create(grant=grant, email="frank@example.com", at=AT)
    elsewhere = Invitation.objects.create(
        email="dave@example.com", document=other, role="reader"
    )
    unknown = Invitation.objects.create(email="gus@example.com", document=doc, role="reader")

    new = migrator.apply_tested_migration(("twake", "0007_mark_grant_invitations"))
    marked = set(
        new.apps.get_model("twake", "ManagedInvitation").objects.values_list(
            "invitation_id", flat=True
        )
    )
    assert marked == {posed.pk, left.pk}
    assert by_hand.pk not in marked and elsewhere.pk not in marked
    assert unknown.pk not in marked

    back = migrator.apply_tested_migration(("twake", "0006_managedinvitation"))
    assert back.apps.get_model("core", "Invitation").objects.count() == 5


def test_0009_writes_the_instances_as_hosts(migrator):
    old = migrator.apply_initial_migration(("twake", "0008_documentgestures_drives_at"))
    User = old.apps.get_model("core", "User")
    Document = old.apps.get_model("core", "Document")
    Grant = old.apps.get_model("twake", "Grant")
    GrantMember = old.apps.get_model("twake", "GrantMember")
    WorkplaceUser = old.apps.get_model("twake", "WorkplaceUser")
    alice = User.objects.create(sub="alice", email="alice@example.com", password="!")
    WorkplaceUser.objects.create(user=alice, workplace_fqdn="https://Alice.Example.NET:4660/")
    doc = Document.objects.create(path="0000000", depth=1, title="Plan", creator=alice)
    grant = Grant.objects.create(
        document=doc, source_kind="shared_drive", source_id="d", role="editor"
    )
    GrantMember.objects.create(
        grant=grant, email="bob@example.com", workplace_fqdn="BOB.example.net", at=AT
    )

    new = migrator.apply_tested_migration(("twake", "0009_instances_as_hosts"))

    assert new.apps.get_model("twake", "WorkplaceUser").objects.get().workplace_fqdn == (
        "alice.example.net:4660"
    )
    assert new.apps.get_model("twake", "GrantMember").objects.get().workplace_fqdn == (
        "bob.example.net"
    )
