# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Fixtures for the tests that run without Google Cloud credentials.

The Firestore and Cloud Storage client classes are replaced where the app
looks them up. The replacements are autospecced, so a call that the real
classes do not accept fails the test. Behind them, books and covers are held
in memory.

GOOGLE_CLOUD_PROJECT is not set unless a test sets it.
"""

import importlib
import itertools
import sys
from unittest import mock

from google.api_core import exceptions
from google.cloud import firestore as google_firestore
from google.cloud import storage as google_storage
import pytest

# The project that the replaced Cloud Storage client reports when the app
# does not name one, as if the client library found it from the environment.
PROJECT_ID = 'example-project-id'

# Stands for an argument that was not passed.
_NOT_PASSED = object()


class FakeBooks:
    """Book documents held in memory behind autospecced Firestore objects."""

    def __init__(self):
        self.documents = {}
        self._ids = itertools.count(1)
        self.collection = mock.create_autospec(
            google_firestore.CollectionReference, instance=True,
            spec_set=True)
        self.collection.document.side_effect = self._document
        self.collection.order_by.side_effect = self._order_by

    def _document(self, document_id=None):
        if document_id is None:
            document_id = f'generatedId{next(self._ids):04d}'
        reference = mock.create_autospec(
            google_firestore.DocumentReference, instance=True, spec_set=True)
        reference.id = document_id
        reference.get.side_effect = lambda: self._snapshot(reference)
        reference.set.side_effect = (
            lambda data, merge=False: self._set(document_id, data, merge))
        reference.delete.side_effect = (
            lambda: self.documents.pop(document_id, None))
        return reference

    def _set(self, document_id, data, merge):
        stored = self.documents.get(document_id, {}) if merge else {}
        self.documents[document_id] = {**stored, **data}

    def _snapshot(self, reference):
        data = self.documents.get(reference.id)
        return google_firestore.DocumentSnapshot(
            reference, data, data is not None, None, None, None)

    def _order_by(self, field_path):
        return self._query(field_path, None, None)

    def _query(self, field_path, limit, after):
        query = mock.create_autospec(
            google_firestore.Query, instance=True, spec_set=True)
        query.limit.side_effect = (
            lambda count: self._query(field_path, count, after))
        query.start_after.side_effect = (
            lambda snapshot: self._query(field_path, limit, snapshot))
        query.stream.side_effect = (
            lambda: iter(self._results(field_path, limit, after)))
        return query

    def _results(self, field_path, limit, after):
        # Firestore leaves out documents that do not have the ordered field,
        # and orders documents with equal values by ID.
        keys = sorted(
            (data[field_path], document_id)
            for document_id, data in self.documents.items()
            if field_path in data)
        if after is not None:
            start = (after.to_dict()[field_path], after.id)
            keys = [key for key in keys if key > start]
        return [
            self._snapshot(self._document(document_id))
            for _, document_id in keys[:limit]]


class FakeBucket:
    """Objects held in memory behind autospecced Cloud Storage objects."""

    def __init__(self):
        # Object name -> (contents, content type).
        self.objects = {}
        # Every blob that the app asked the bucket for.
        self.blobs = []
        self.bucket = mock.create_autospec(
            google_storage.Bucket, instance=True, spec_set=True)
        self.bucket.blob.side_effect = self._blob

    def _blob(self, blob_name):
        blob = mock.create_autospec(
            google_storage.Blob, instance=True, spec_set=True)
        blob.upload_from_string.side_effect = (
            lambda data, content_type='text/plain':
            self.objects.__setitem__(blob_name, (data, content_type)))
        blob.download_as_bytes.side_effect = lambda: self._read(blob_name)[0]
        blob.delete.side_effect = lambda: self._delete(blob_name)
        self.blobs.append(blob)
        return blob

    def _read(self, blob_name):
        if blob_name not in self.objects:
            raise exceptions.NotFound(f'No such object: {blob_name}')
        return self.objects[blob_name]

    def _delete(self, blob_name):
        self._read(blob_name)
        del self.objects[blob_name]


@pytest.fixture
def modules(monkeypatch):
    """Imports the app's modules afresh, with the default settings."""
    for name in ('GOOGLE_CLOUD_PROJECT', 'FIRESTORE_DATABASE',
                 'FIRESTORE_COLLECTION', 'FLASK_DEBUG'):
        monkeypatch.delenv(name, raising=False)

    # The modules read their settings when they are imported.
    names = ('firestore', 'storage', 'main')
    for name in names:
        monkeypatch.delitem(sys.modules, name, raising=False)
    return {name: importlib.import_module(name) for name in names}


@pytest.fixture
def firestore_client_cls(modules):
    """Replaces the Firestore client class that firestore.py uses."""
    with mock.patch.object(
            modules['firestore'].firestore, 'Client', autospec=True,
            spec_set=True) as client_cls:
        yield client_cls


@pytest.fixture
def storage_client_cls(modules):
    """Replaces the Cloud Storage client class that storage.py uses."""
    # The real client sets its project attribute when it is created, so the
    # class does not declare it. spec_set would refuse to set it here.
    # Reading an attribute that the class does not have still fails.
    with mock.patch.object(
            modules['storage'].storage, 'Client',
            autospec=True) as client_cls:

        def new_client(project=_NOT_PASSED):
            # A client that is given a project uses it, and a client that is
            # given None has no project.
            client_cls.return_value.project = (
                PROJECT_ID if project is _NOT_PASSED else project)
            return mock.DEFAULT

        client_cls.side_effect = new_client
        yield client_cls


@pytest.fixture
def books(firestore_client_cls):
    fake = FakeBooks()
    firestore_client_cls.return_value.collection.return_value = (
        fake.collection)
    return fake


@pytest.fixture
def covers(storage_client_cls):
    fake = FakeBucket()
    storage_client_cls.return_value.bucket.return_value = fake.bucket
    return fake


@pytest.fixture
def main_module(modules, books, covers):
    return modules['main']


@pytest.fixture
def client(main_module):
    return main_module.app.test_client()
