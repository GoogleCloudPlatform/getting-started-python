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

"""Tests for firestore.py.

These tests run without Google Cloud credentials. The fixtures in conftest.py
replace the Firestore client.
"""

import importlib
from unittest import mock

import pytest


@pytest.fixture
def books_module(modules, books):
    return modules['firestore']


def test_read_gets_the_document_from_the_books_collection(
        books_module, books, firestore_client_cls):
    books.documents['exampleBookId'] = {
        'title': 'Moby Dick',
        'author': 'Herman Melville',
        'published_date': '1851',
        'description': 'A whale.',
        'image_object_name': '0123456789abcdef0123456789abcdef.png',
    }

    book = books_module.read('exampleBookId')

    firestore_client_cls.assert_called_once_with(
        project=None, database='(default)')
    client = firestore_client_cls.return_value
    client.collection.assert_called_once_with('books')
    books.collection.document.assert_called_once_with('exampleBookId')
    assert book == {
        'id': 'exampleBookId',
        'title': 'Moby Dick',
        'author': 'Herman Melville',
        'published_date': '1851',
        'description': 'A whale.',
        'image_object_name': '0123456789abcdef0123456789abcdef.png',
    }


def test_read_returns_none_for_a_missing_document(books_module):
    assert books_module.read('doesNotExist123') is None


def test_database_and_collection_come_from_the_environment(
        books_module, books, firestore_client_cls, monkeypatch):
    monkeypatch.setenv('FIRESTORE_DATABASE', 'example-database')
    monkeypatch.setenv('FIRESTORE_COLLECTION', 'example-collection')
    importlib.reload(books_module)

    books_module.read('exampleBookId')
    books_module.next_page()

    firestore_client_cls.assert_called_with(
        project=None, database='example-database')
    client = firestore_client_cls.return_value
    assert client.collection.call_args_list == [
        (('example-collection',),), (('example-collection',),)]


def test_empty_settings_fall_back_to_the_defaults(
        books_module, firestore_client_cls, monkeypatch):
    monkeypatch.setenv('FIRESTORE_DATABASE', '')
    monkeypatch.setenv('FIRESTORE_COLLECTION', '')
    importlib.reload(books_module)

    books_module.read('exampleBookId')

    firestore_client_cls.assert_called_once_with(
        project=None, database='(default)')
    firestore_client_cls.return_value.collection.assert_called_once_with(
        'books')


@pytest.mark.parametrize('value, project', [
    pytest.param('configured-project-id', 'configured-project-id', id='set'),
    pytest.param('', None, id='empty'),
])
def test_project_comes_from_the_environment_when_it_is_set(
        books_module, firestore_client_cls, monkeypatch, value, project):
    monkeypatch.setenv('GOOGLE_CLOUD_PROJECT', value)
    importlib.reload(books_module)

    books_module.read('exampleBookId')
    books_module.next_page()

    assert firestore_client_cls.call_args_list == [
        mock.call(project=project, database='(default)')] * 2


def test_read_falls_back_when_a_field_is_missing_or_not_text(
        books_module, books):
    # A document from the earlier version of the app, or one that was
    # written outside the app.
    books.documents['olderDocument1'] = {
        'title': 'Older book',
        'author': 42,
        'publishedDate': '1851',
        'imageUrl': 'https://example.com/cover.png',
        'image_object_name': '',
    }

    assert books_module.read('olderDocument1') == {
        'id': 'olderDocument1',
        'title': 'Older book',
        'author': '',
        'published_date': '',
        'description': '',
        'image_object_name': None,
    }


def test_create_writes_a_new_document_and_returns_its_id(
        books_module, books):
    book_id = books_module.create({'title': 'New book', 'author': ''})

    books.collection.document.assert_called_once_with()
    assert books.documents == {book_id: {'title': 'New book', 'author': ''}}


def test_update_keeps_the_other_fields(books_module, books):
    books.documents['exampleBookId'] = {'title': 'Before', 'author': 'Kept'}

    books_module.update('exampleBookId', {'title': 'After'})

    assert books.documents['exampleBookId'] == {
        'title': 'After', 'author': 'Kept'}


def test_update_with_no_fields_writes_nothing(books_module, books):
    books_module.update('exampleBookId', {})

    books.collection.document.assert_not_called()
    assert books.documents == {}


def test_delete_removes_the_document(books_module, books):
    books.documents['exampleBookId'] = {'title': 'Delete me'}
    books.documents['otherBookId'] = {'title': 'Keep me'}

    books_module.delete('exampleBookId')

    assert books.documents == {'otherBookId': {'title': 'Keep me'}}


def test_next_page_returns_books_in_title_order(books_module, books):
    for book_id, title in (('idC', 'C'), ('idA', 'A'), ('idB', 'B')):
        books.documents[book_id] = {'title': title}
    # A document without a title is not in a list that is ordered by title.
    books.documents['idNoTitle'] = {'author': 'Unlisted'}

    first = books_module.next_page(limit=2)
    second = books_module.next_page(limit=2, after_book_id='idB')

    books.collection.order_by.assert_called_with('title')
    assert [book['id'] for book in first] == ['idA', 'idB']
    assert [book['id'] for book in second] == ['idC']


def test_next_page_starts_from_the_first_book_for_an_unknown_id(
        books_module, books):
    books.documents['idA'] = {'title': 'A'}

    page = books_module.next_page(limit=2, after_book_id='doesNotExist123')

    assert [book['id'] for book in page] == ['idA']
