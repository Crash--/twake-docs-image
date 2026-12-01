"""Request-scoped pieces the signal receivers cannot see."""

import uuid

from django.db import transaction
from django.http import HttpResponse, JsonResponse

from rest_framework import exceptions
from rest_framework.authentication import SessionAuthentication

from core import models

from . import events, views
from .models import Grant


class ActorMiddleware:
    """Remembers the request, so the receivers know who acts."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        events.set_request(request)
        try:
            return self.get_response(request)
        finally:
            events.set_request(None)


def moved_document_id(request):
    """The id of the document `POST /documents/{id}/move/` moved, as the route
    resolved it: every form of id it takes (case, braces, no dashes, urn)."""
    match = request.resolver_match
    if match is None or match.url_name != "documents-move":
        return None
    try:
        return uuid.UUID(str(match.kwargs["pk"]))
    except KeyError, ValueError:
        return None


class DocumentMovedMiddleware:
    """
    A move rewrites the paths in SQL and emits no signal: the event is written
    when `POST /documents/{id}/move/` has answered 200.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        document_id = moved_document_id(request)
        if request.method == "POST" and document_id and response.status_code == 200:
            document = models.Document.objects.filter(pk=document_id).first()
            if document is not None:
                events.emit_document(events.DOCUMENT_MOVED, document)
                # The move wiped the direct accesses of the document, the ones
                # the grants posed with them: given back, without a second email
                if Grant.objects.filter(document=document).exists():
                    views.recompute_accesses(document, notify=False)
        return response


class LeaveHeldByGrantMiddleware:
    """
    Leaving a document a grant gives, or deleting an access to it, is refused:
    the next recompute of the grant would give it back (MBR-11, MBR-12). When
    the person also has a direct role, only that role goes (RV-01).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        match = request.resolver_match
        user = getattr(request, "user", None)
        if match is None or user is None or not user.is_authenticated:
            return None
        if request.method == "POST" and match.url_name == "documents-leave":
            accesses = models.DocumentAccess.objects.filter(
                document_id=view_kwargs.get("pk"), user=user
            ).select_related("document", "twake_managed", "user")
        elif request.method == "DELETE" and match.url_name == "document_accesses-detail":
            # Removing the line of another, held by a grant too, is the same
            # (RV-01): her direct role goes, the grant's stays
            accesses = [
                access
                for access in models.DocumentAccess.objects.filter(
                    pk=view_kwargs.get("pk"),
                    document_id=view_kwargs.get("resource_id"),
                    user__isnull=False,
                ).select_related("document", "twake_managed", "user")
                if access.user_id == user.id or access.get_abilities(user)["destroy"]
            ]
        else:
            return None
        held = []
        for access in accesses:
            managed = getattr(access, "twake_managed", None)
            from_grants = views.wanted_accesses(access.document).get(
                access.user.email.lower()
            )
            if managed is not None and from_grants is not None:
                held.append((access, managed, from_grants))
        if not held:
            return None
        # Answered before the view: the CSRF check of DRF is done here
        try:
            SessionAuthentication().enforce_csrf(request)
        except exceptions.PermissionDenied as error:
            return JsonResponse({"detail": str(error.detail)}, status=403)
        if any(not managed.previous_role for _, managed, _ in held):
            names = sorted(
                {
                    grant.name or grant.source_id
                    for grant in Grant.objects.filter(
                        document__in=[access.document for access, _, _ in held],
                        members__email__in=[
                            access.user.email.lower() for access, _, _ in held
                        ],
                        members__removed=False,
                    )
                }
            )
            return JsonResponse(
                {"code": "held_by_grant", "grants": names}, status=403
            )
        with transaction.atomic():
            for access, managed, from_grants in held:
                managed.previous_role = ""
                managed.save(update_fields=["previous_role"])
                access.role = from_grants
                access.save(update_fields=["role", "updated_at"])
        return HttpResponse(status=204)
