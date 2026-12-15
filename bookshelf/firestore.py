# Copyright 2019 Google LLC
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

"""Reads and writes books in a Firestore collection."""

import os

# [START bookshelf_firestore_client_import]
from google.cloud import firestore
# [END bookshelf_firestore_client_import]

# The project that holds the database. When GOOGLE_CLOUD_PROJECT is not set,
# the client library finds the project from the environment.
PROJECT_ID = os.environ.get('GOOGLE_CLOUD_PROJECT') or None
DATABASE_ID = os.environ.get('FIRESTORE_DATABASE') or '(default)'
COLLECTION_NAME = os.environ.get('FIRESTORE_COLLECTION') or 'books'

# The fields of a book document that hold text.
TEXT_FIELDS = ('title', 'author', 'published_date', 'description')

# The field that holds the name of the cover image's object.
COVER_FIELD = 'image_object_name'


def _collection() -> firestore.CollectionReference:
    db = firestore.Client(project=PROJECT_ID, database=DATABASE_ID)
    return db.collection(COLLECTION_NAME)


def document_to_dict(doc: firestore.DocumentSnapshot) -> dict | None:
    """Returns the book in a document, or None if the document is missing."""
    if not doc.exists:
        return None

    # A document only has the fields that were written to it, so fall back
    # when a field is missing or is not text.
    data = doc.to_dict()
    book = {'id': doc.id}
    for field in TEXT_FIELDS:
        value = data.get(field)
        book[field] = value if isinstance(value, str) else ''
    cover = data.get(COVER_FIELD)
    book[COVER_FIELD] = cover if isinstance(cover, str) and cover else None
    return book


def next_page(
        limit: int = 10, after_book_id: str | None = None) -> list[dict]:
    """Returns up to `limit` books in title order.

    Args:
        limit: The largest number of books to return.
        after_book_id: Start after the book with this ID, to get the next
            page of the list.
    """
    collection = _collection()
    query = collection.order_by('title').limit(limit)

    if after_book_id:
        last_book = collection.document(after_book_id).get()
        if last_book.exists:
            query = query.start_after(last_book)

    return [document_to_dict(doc) for doc in query.stream()]


def read(book_id: str) -> dict | None:
    """Returns the book with this ID, or None if there is none."""
    # [START bookshelf_firestore_client]
    db = firestore.Client(project=PROJECT_ID, database=DATABASE_ID)
    book_ref = db.collection(COLLECTION_NAME).document(book_id)
    snapshot = book_ref.get()
    # [END bookshelf_firestore_client]
    return document_to_dict(snapshot)


def create(data: dict[str, str]) -> str:
    """Creates a book from field names and values, and returns its ID."""
    book_ref = _collection().document()
    book_ref.set(data)
    return book_ref.id


def update(book_id: str, data: dict[str, str]) -> None:
    """Changes the given fields of a book and keeps its other fields."""
    if data:
        _collection().document(book_id).set(data, merge=True)


def delete(book_id: str) -> None:
    _collection().document(book_id).delete()
