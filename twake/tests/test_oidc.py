"""The login through the SSO: the instance of the person, from her id token."""

from unittest import mock

from django.contrib.sessions.backends.db import SessionStore
from django.test import RequestFactory
from django.utils import timezone

import pytest

from core import factories, models
from core.authentication.backends import (
    OIDCAuthenticationBackend as DocsOIDCAuthenticationBackend,
)

from twake.models import Grant, GrantMember, WorkplaceUser
from twake.oidc import WORKPLACE_FQDN_SESSION_KEY, OIDCAuthenticationBackend

pytestmark = pytest.mark.django_db

CAROL_FQDN = "carol.example.net:4660"


@pytest.fixture(autouse=True)
def oidc_keys(settings):
    """The backend checks its signing setup when built: the tests never sign."""
    settings.OIDC_RP_IDP_SIGN_KEY = "test"


def login(user, fqdn):
    backend = OIDCAuthenticationBackend()
    backend._twake_workplace_fqdn = fqdn
    request = RequestFactory().get("/")
    request.session = SessionStore()
    with mock.patch.object(DocsOIDCAuthenticationBackend, "authenticate", return_value=user):
        assert backend.authenticate(request) == user
    return request


def test_the_login_keeps_the_instance_of_the_person(alice):
    request = login(alice, CAROL_FQDN)

    assert request.session[WORKPLACE_FQDN_SESSION_KEY] == CAROL_FQDN
    assert WorkplaceUser.objects.get(user=alice).workplace_fqdn == CAROL_FQDN


def test_the_login_gives_the_drives_that_name_her_instance_under_another_email(alice):
    """astra B1, replayed on qa-mov22: carol's account came from the SSO, so
    Docs did not know her instance; the drive named her by the e-mail of her
    instance, and she stayed refused with an invitation for that address."""
    carol = factories.UserFactory(sub="carol", email="carol@sso.test")
    plan = factories.DocumentFactory(link_reach="restricted", users=[(alice, "owner")])
    grant = Grant.objects.create(
        document=plan,
        source_kind="shared_drive",
        source_id="drive-carol",
        owner_instance=CAROL_FQDN,
        role="editor",
    )
    GrantMember.objects.create(
        grant=grant,
        email="carol@instance-mail.test",
        workplace_fqdn=CAROL_FQDN,
        at=timezone.now(),
    )
    from twake import views

    views.recompute_accesses(plan, notify=False)
    assert models.Invitation.objects.filter(document=plan).exists()

    login(carol, CAROL_FQDN)

    assert models.DocumentAccess.objects.get(document=plan, user=carol).role == "editor"
    assert not models.Invitation.objects.filter(document=plan).exists()


def test_a_failure_of_the_recompute_does_not_fail_the_login(alice):
    with mock.patch("twake.views.named_otherwise", side_effect=RuntimeError("db")):
        login(alice, CAROL_FQDN)

    assert WorkplaceUser.objects.get(user=alice).workplace_fqdn == CAROL_FQDN


def test_the_grants_are_looked_at_only_when_the_instance_changes(alice):
    with mock.patch("twake.views.named_otherwise") as recompute:
        login(alice, CAROL_FQDN)
        login(alice, CAROL_FQDN)
        login(alice, "other.example.net")

    assert recompute.call_count == 2


@pytest.mark.parametrize(
    "claim",
    ["https://Carol.Example.NET:4660/", "carol.example.net:4660", "http://carol.example.net:4660"],
)
def test_the_instance_is_kept_as_a_host_whatever_the_claim_gives(alice, claim):
    login(alice, claim)

    assert WorkplaceUser.objects.get(user=alice).workplace_fqdn == CAROL_FQDN


def test_a_url_claim_still_names_her_drives(alice):
    carol = factories.UserFactory(sub="carol", email="carol@sso.test")
    plan = factories.DocumentFactory(link_reach="restricted", users=[(alice, "owner")])
    grant = Grant.objects.create(
        document=plan,
        source_kind="shared_drive",
        source_id="drive-carol",
        owner_instance=CAROL_FQDN,
        role="editor",
    )
    GrantMember.objects.create(
        grant=grant,
        email="carol@instance-mail.test",
        workplace_fqdn=CAROL_FQDN,
        at=timezone.now(),
    )

    login(carol, "https://carol.example.net:4660/")

    assert models.DocumentAccess.objects.get(document=plan, user=carol).role == "editor"


def test_a_login_without_the_claim_keeps_what_docs_knows(alice):
    WorkplaceUser.objects.create(user=alice, workplace_fqdn=CAROL_FQDN, organization_id="acme")

    login(alice, None)

    assert WorkplaceUser.objects.get(user=alice).workplace_fqdn == CAROL_FQDN
