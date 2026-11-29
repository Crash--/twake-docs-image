"""Request-scoped pieces the signal receivers cannot see."""

import uuid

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
