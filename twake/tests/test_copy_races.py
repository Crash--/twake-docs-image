"""Two deliveries of the same copy: the one that loses the key answers with the
copy of the other."""

import threading
from unittest import mock

from django.db import connection

import pytest
from rest_framework.test import APIClient

from core import factories, models
from core.api.viewsets import DocumentViewSet

from .conftest import S2S_TOKEN

pytestmark = pytest.mark.django_db(transaction=True)

KEY = "alice.example.net:file-1"


@pytest.fixture(autouse=True)
def no_content():
    with mock.patch("core.api.viewsets.YHubService") as service:
        service.return_value.get_ydoc.return_value = None
        yield service


def copy(doc):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {S2S_TOKEN}")
    return client.post(
        f"/twake/documents/{doc.pk}/copies/",
        {"key": KEY, "sub": "alice"},
        format="json",
    )


def test_the_delivery_that_loses_the_key_gives_the_copy_of_the_other(alice):
    doc = factories.DocumentFactory(title="Plan", users=[(alice, "owner")])
    original = DocumentViewSet._duplicate_document_structure  # pylint: disable=protected-access
    other = {}

    def duplicate(self, *args, **kwargs):
        # The first delivery, past its check of the key, lets a second one
        # copy and commit before it writes its own copy
        if not other:
            other["started"] = True

            def deliver():
                try:
                    other["response"] = copy(doc)
                finally:
                    connection.close()

            thread = threading.Thread(target=deliver)
            thread.start()
            thread.join(10)
        return original(self, *args, **kwargs)

    with mock.patch.object(DocumentViewSet, "_duplicate_document_structure", duplicate):
        response = copy(doc)

    winner = other["response"]
    assert winner.status_code == 201
    assert response.status_code == 200
    assert response.json() == {"id": winner.json()["id"], "created": False}
    assert models.Document.objects.filter(duplicated_from=doc).count() == 1
