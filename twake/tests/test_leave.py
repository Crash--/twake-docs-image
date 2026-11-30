"""Leaving a document a grant gives (MBR-11, MBR-12): the next recompute of the
grant would give it back, so Docs refuses, and names the group or the drive."""

from django.utils import timezone

import pytest
from rest_framework.test import APIClient

from core import factories, models

from twake.models import Grant, GrantMember, ManagedAccess

pytestmark = pytest.mark.django_db

API = "/api/v1.0/"


@pytest.fixture
def plan(alice):
    return factories.DocumentFactory(
        title="Plan", link_reach="restricted", users=[(alice, "owner")]
    )


@pytest.fixture
def team(plan, bob):
    """The drive « Équipe » gives bob the document as an editor."""
    grant = Grant.objects.create(
        document=plan,
        source_kind="shared_drive",
        source_id="team",
        name="Équipe",
        owner_instance="acme.example.net",
        role="editor",
    )
    GrantMember.objects.create(grant=grant, email=bob.email.lower(), at=timezone.now())
    return grant


def client_of(user):
    client = APIClient()
    client.force_login(user)
    return client


def held(plan, bob, previous=""):
    access = models.DocumentAccess.objects.create(document=plan, user=bob, role="editor")
    ManagedAccess.objects.create(access=access, previous_role=previous)
    return access


def test_leaving_a_document_a_drive_gives_is_refused(plan, team, bob):
    access = held(plan, bob)

    response = client_of(bob).post(f"{API}documents/{plan.pk}/leave/")

    assert response.status_code == 403
    assert response.json() == {"code": "held_by_grant", "grants": ["Équipe"]}
    assert models.DocumentAccess.objects.get(pk=access.pk).role == "editor"


def test_deleting_her_own_access_a_drive_gives_is_refused(plan, team, bob):
    access = held(plan, bob)

    response = client_of(bob).delete(f"{API}documents/{plan.pk}/accesses/{access.pk}/")

    assert response.status_code == 403
    assert response.json()["code"] == "held_by_grant"
    assert models.DocumentAccess.objects.filter(pk=access.pk).exists()


def test_leaving_drops_only_the_direct_role_when_a_drive_gives_the_document_too(
    plan, team, bob
):
    """Shared by hand as an administrator, and editor through the drive: leaving
    takes the direct role away, the role of the drive stays."""
    access = held(plan, bob, previous="administrator")
    models.DocumentAccess.objects.filter(pk=access.pk).update(role="administrator")

    response = client_of(bob).post(f"{API}documents/{plan.pk}/leave/")

    assert response.status_code == 204
    assert models.DocumentAccess.objects.get(pk=access.pk).role == "editor"
    assert ManagedAccess.objects.get(access=access).previous_role == ""


def test_leaving_a_document_no_grant_gives_is_left_to_docs(plan, bob):
    models.DocumentAccess.objects.create(document=plan, user=bob, role="editor")

    response = client_of(bob).post(f"{API}documents/{plan.pk}/leave/")

    assert response.status_code == 204
    assert not models.DocumentAccess.objects.filter(document=plan, user=bob).exists()
