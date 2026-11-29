from django.db import migrations
from django.db.models import Exists, OuterRef
from django.db.models.functions import Lower


def mark_grant_invitations(apps, schema_editor):
    """The invitations a grant posed before 0006: `invite` creates them without
    an issuer, for an email that is a member of a grant of the same document.
    Removed members included, so that the next recompute takes them back."""
    Invitation = apps.get_model("core", "Invitation")
    GrantMember = apps.get_model("twake", "GrantMember")
    ManagedInvitation = apps.get_model("twake", "ManagedInvitation")
    members = GrantMember.objects.filter(
        grant__document_id=OuterRef("document_id"), email=Lower(OuterRef("email"))
    )
    posed = (
        Invitation.objects.filter(issuer__isnull=True, twake_managed__isnull=True)
        .filter(Exists(members))
        .values_list("pk", flat=True)
    )
    ManagedInvitation.objects.bulk_create(
        [ManagedInvitation(invitation_id=pk) for pk in posed]
    )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0035_mention"),
        ("twake", "0006_managedinvitation"),
    ]

    operations = [
        migrations.RunPython(mark_grant_invitations, migrations.RunPython.noop),
    ]
