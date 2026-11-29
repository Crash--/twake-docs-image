"""Rules of the platform that Docs does not know, kept by signals."""

from django.db.models import signals
from django.dispatch import receiver

from core import models



@receiver(signals.post_save, sender=models.User)
def user_created(sender, instance, created, **kwargs):
    """A new account gets the accesses of its grants as managed accesses.

    Runs inside `User.save`, before Docs converts the invitations of the person
    into plain accesses: the invitations of grants are dropped first, then the
    grants that still list the person pose their access, managed.
    """
    if not created or not instance.email:
        return
    # pylint: disable-next=import-outside-toplevel
    from .views import recompute_accesses  # noqa: PLC0415

    email = instance.email.lower()
    models.Invitation.objects.filter(
        email__iexact=email, twake_managed__isnull=False
    ).delete()
    documents = models.Document.objects.filter(
        twake_grants__members__email=email, twake_grants__members__removed=False
    ).distinct()
    for document in documents:
        recompute_accesses(document, notify=False)
