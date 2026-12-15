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

"""Tests of what the app does, written against HTTP requests and responses.

These tests run without Google Cloud credentials. The fixtures in conftest.py
replace the Firestore and Cloud Storage clients and hold the books and covers
in memory.
"""

import importlib
import json
import os
import re
from unittest import mock

import pytest

# The project that the Cloud Storage client in conftest.py reports when the
# app does not name one.
PROJECT_ID = 'example-project-id'

BOUNDARY = 'bookshelf-test-boundary'

with open(os.path.join(os.path.dirname(__file__), 'images',
                       'moby-dick.png'), 'rb') as cover_file:
    PNG = cover_file.read()

# A file input that the visitor left empty, as a browser sends it.
EMPTY_IMAGE = ('', 'application/octet-stream', b'')

STYLESHEET = (
    '<link rel="stylesheet" href="https://maxcdn.bootstrapcdn.com/bootstrap/'
    '3.3.2/css/bootstrap.min.css" integrity="sha384-Tfj13fqQQqqzQFuaZ81WDzmmO'
    'U610WeS08VMuHmElK5oI2f7NwojuL6VupYXR/jK" crossorigin="anonymous">')

# Header sets that a browser sends with a form from another website.
CROSS_SITE_HEADERS = [
    {'Sec-Fetch-Site': 'cross-site'},
    {'Sec-Fetch-Site': 'same-site'},
    {'Sec-Fetch-Site': 'cross-site', 'Origin': 'http://localhost'},
    {'Origin': 'https://attacker.example'},
    {'Origin': 'null'},
    {'Origin': 'http://localhost:8081'},
    # The start of the app's host name is not the app's host name.
    {'Origin': 'http://local'},
]

# Header sets that a browser sends with a form from the app's own pages. A
# script such as curl sends neither header.
SAME_SITE_HEADERS = [
    {'Sec-Fetch-Site': 'same-origin'},
    {'Sec-Fetch-Site': 'same-origin', 'Origin': 'http://localhost'},
    {'Sec-Fetch-Site': 'none'},
    {'Origin': 'http://localhost'},
    {},
]


def multipart(fields, image=None):
    """Returns the body of a form with a file input, as a browser sends it.

    Args:
        fields: The text fields, as a dict or a list of (name, value) pairs.
        image: The "image" file part: (filename, content type, contents).
    """
    if isinstance(fields, dict):
        fields = fields.items()
    body = b''
    for name, value in fields:
        body += (
            f'--{BOUNDARY}\r\n'
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f'{value}\r\n').encode('utf-8')
    if image is not None:
        filename, content_type, contents = image
        body += (
            f'--{BOUNDARY}\r\n'
            f'Content-Disposition: form-data; name="image"; '
            f'filename="{filename}"\r\n'
            f'Content-Type: {content_type}\r\n\r\n').encode('utf-8')
        body += contents + b'\r\n'
    return body + f'--{BOUNDARY}--\r\n'.encode('utf-8')


def post_form(client, path, fields=(), image=None, headers=None):
    return client.post(
        path, data=multipart(fields, image), headers=headers,
        content_type=f'multipart/form-data; boundary={BOUNDARY}')


def add_book(client, fields, image=None, headers=None):
    """Adds a book through the form and returns its ID."""
    response = post_form(client, '/books/add', fields, image, headers)
    assert response.status_code == 302, response.get_data(as_text=True)
    match = re.fullmatch(
        r'/books/([A-Za-z0-9]+)', response.headers['Location'])
    assert match, response.headers['Location']
    return match.group(1)


def log_entries(capsys):
    """Returns the JSON objects among the lines written to stderr."""
    lines = capsys.readouterr().err.splitlines()
    return [json.loads(line) for line in lines if line.startswith('{')]


def test_home_page(client):
    response = client.get('/')

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert 'Add book' in body
    assert 'No books found' in body


def test_add_form(client):
    response = client.get('/books/add')

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert 'name="title"' in body
    assert 'name="author"' in body
    assert 'name="published_date"' in body
    assert 'name="description"' in body
    assert 'name="image"' in body
    # The form has no field for a value that the app manages.
    assert 'image_url' not in body
    assert 'imageUrl' not in body
    assert 'image_object_name' not in body
    assert 'publishedDate' not in body


def test_add_stores_the_book_in_the_books_collection(
        client, books, firestore_client_cls):
    book_id = add_book(client, {
        'title': 'Moby Dick',
        'author': 'Herman Melville',
        'published_date': '1851',
        'description': '',
    }, EMPTY_IMAGE)

    firestore_client_cls.assert_called_with(
        project=None, database='(default)')
    firestore_client_cls.return_value.collection.assert_called_with('books')
    assert books.documents == {book_id: {
        'title': 'Moby Dick',
        'author': 'Herman Melville',
        'published_date': '1851',
        'description': '',
    }}

    response = client.get(f'/books/{book_id}')
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert 'Moby Dick' in body
    assert 'Herman Melville' in body
    assert '1851' in body


def test_add_stores_every_text_field_even_when_not_sent(client, books):
    book_id = add_book(client, {'title': 'Only a title'})

    assert books.documents[book_id] == {
        'title': 'Only a title',
        'author': '',
        'published_date': '',
        'description': '',
    }


def test_add_accepts_a_form_without_a_file_input(client, books):
    response = client.post('/books/add', data={'title': 'Plain form'})

    assert response.status_code == 302
    assert [book['title'] for book in books.documents.values()] == [
        'Plain form']


def test_add_accepts_an_empty_form(client, books):
    # The form has no required field, so an empty form adds a book whose
    # fields are all empty.
    response = client.post('/books/add')

    assert response.status_code == 302
    assert [book for book in books.documents.values()] == [{
        'title': '',
        'author': '',
        'published_date': '',
        'description': '',
    }]


def test_unknown_book_returns_404(client, books):
    view = client.get('/books/doesNotExist123')
    assert view.status_code == 404
    assert view.headers['Content-Type'] == 'text/plain; charset=utf-8'
    assert view.get_data(as_text=True) == 'Book not found.'
    image = client.get('/books/doesNotExist123/image')
    assert image.headers['Content-Type'] == 'text/plain; charset=utf-8'
    assert image.get_data(as_text=True) == 'Image not found.'
    assert client.get('/books/doesNotExist123/edit').status_code == 404
    assert client.get('/books/doesNotExist123/image').status_code == 404
    edit = client.post('/books/doesNotExist123/edit', data={'title': 'x'})
    assert edit.status_code == 404
    assert client.post('/books/doesNotExist123/delete').status_code == 404

    # Editing a book that does not exist does not create it.
    assert books.documents == {}


def test_book_id_with_other_characters_returns_404(client, books):
    response = client.get('/books/%3Cscript%3Ealert(1)%3C%2Fscript%3E')

    assert response.status_code == 404
    assert '<script>alert(1)' not in response.get_data(as_text=True)
    assert client.get('/books/not-an-id').status_code == 404
    assert client.post('/books/not-an-id/delete').status_code == 404
    # Only IDs made of letters and digits reach Firestore.
    books.collection.document.assert_not_called()


def test_book_id_longer_than_firestore_accepts_returns_404(client, books):
    assert client.get('/books/' + 'a' * 1501).status_code == 404
    assert client.get('/books/' + 'a' * 1501 + '/edit').status_code == 404
    assert client.post('/books/' + 'a' * 1501 + '/delete').status_code == 404
    books.collection.document.assert_not_called()

    # The longest ID that Firestore accepts is looked up.
    assert client.get('/books/' + 'a' * 1500).status_code == 404
    books.collection.document.assert_called_once_with('a' * 1500)


def test_list_pages_through_the_books(client, books):
    for number in range(1, 12):
        add_book(client, {'title': f'Paging {number:02d}'})

    found = []
    pages = 0
    path = '/'
    while path is not None and pages < 20:
        response = client.get(path)
        assert response.status_code == 200, path
        body = response.get_data(as_text=True)
        pages += 1
        on_this_page = re.findall(r'<h4>(Paging \d\d)</h4>', body)
        assert len(on_this_page) <= 10
        found += on_this_page
        more = re.search(r'href="\?page_token=([A-Za-z0-9]+)">More', body)
        path = f'/?page_token={more.group(1)}' if more else None

    assert found == [f'Paging {number:02d}' for number in range(1, 12)]
    assert pages == 2
    books.collection.order_by.assert_called_with('title')


def test_cover_images_have_alternative_text(client):
    book_id = add_book(
        client, {'title': 'A "quoted" title'},
        ('cover.png', 'image/png', PNG))

    # The book page describes the cover with the title, escaped.
    book_page = client.get(f'/books/{book_id}').get_data(as_text=True)
    assert (f'<img class="book-image" src="/books/{book_id}/image" '
            'alt="A &#34;quoted&#34; title">') in book_page

    # In the list, the link already has the title as text, so the cover's
    # alternative text is empty.
    list_page = client.get('/').get_data(as_text=True)
    assert f'<img src="/books/{book_id}/image" alt="">' in list_page


@pytest.mark.parametrize('count', [10, 20])
def test_list_has_no_more_link_after_the_last_book(client, books, count):
    # The number of books is an exact number of full pages.
    for number in range(count):
        add_book(client, {'title': f'Paging {number:02d}'})

    pages = 0
    path = '/'
    while path is not None and pages < 20:
        body = client.get(path).get_data(as_text=True)
        pages += 1
        assert len(re.findall(r'<h4>Paging \d\d</h4>', body)) == 10
        assert 'No books found' not in body
        more = re.search(r'href="\?page_token=([A-Za-z0-9]+)">More', body)
        path = f'/?page_token={more.group(1)}' if more else None

    assert pages == count // 10


def test_list_does_not_skip_books_with_the_same_title(client, books):
    for _ in range(11):
        add_book(client, {'title': 'Same title'})

    first = client.get('/').get_data(as_text=True)
    token = re.search(r'href="\?page_token=([A-Za-z0-9]+)">More', first)
    second = client.get(f'/?page_token={token.group(1)}').get_data(
        as_text=True)

    assert first.count('<h4>Same title</h4>') == 10
    assert second.count('<h4>Same title</h4>') == 1


@pytest.mark.parametrize('token', ['', '../other', 'a b', 'doesNotExist123'])
def test_list_starts_from_the_first_book_for_an_unusable_token(
        client, token):
    add_book(client, {'title': 'First book'})

    response = client.get('/', query_string={'page_token': token})

    assert response.status_code == 200
    assert '<h4>First book</h4>' in response.get_data(as_text=True)


@pytest.mark.parametrize('token', ['../other', 'a b', 'a/b', 'a' * 1501])
def test_unusable_page_token_does_not_reach_firestore(client, books, token):
    response = client.get('/', query_string={'page_token': token})

    assert response.status_code == 200
    books.collection.document.assert_not_called()


def test_edit_form_shows_the_stored_values(client):
    book_id = add_book(client, {
        'title': 'Stored title',
        'author': 'Stored author',
        'published_date': 'Stored date',
        'description': 'Stored description',
    })

    response = client.get(f'/books/{book_id}/edit')

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert 'value="Stored title"' in body
    assert 'value="Stored author"' in body
    assert 'value="Stored date"' in body
    assert '>Stored description</textarea>' in body


def test_edit_keeps_the_fields_that_the_form_did_not_send(client, books):
    book_id = add_book(
        client, {'title': 'Before', 'author': 'Original Author'})

    response = post_form(client, f'/books/{book_id}/edit', {
        'title': 'After',
        'description': '**New**',
    })

    assert response.status_code == 302
    assert response.headers['Location'] == f'/books/{book_id}'
    assert books.documents[book_id] == {
        'title': 'After',
        'author': 'Original Author',
        'published_date': '',
        'description': '**New**',
    }
    body = client.get(f'/books/{book_id}').get_data(as_text=True)
    assert 'After' in body
    assert '**New**' in body
    assert 'Original Author' in body


def test_cover_is_stored_privately_and_served_by_the_app(
        client, books, covers, storage_client_cls):
    book_id = add_book(
        client, {'title': 'With cover'}, ('cover.png', 'image/png', PNG))

    # The object name is chosen by the app, and the type is detected.
    object_name = books.documents[book_id]['image_object_name']
    assert re.fullmatch(r'[0-9a-f]{32}\.png', object_name)
    storage_client_cls.assert_called_with()
    storage_client_cls.return_value.bucket.assert_called_with(
        f'{PROJECT_ID}_bucket')
    assert covers.objects == {object_name: (PNG, 'image/png')}
    for blob in covers.blobs:
        blob.make_public.assert_not_called()

    # The pages link to the app, not to Cloud Storage.
    for path in (f'/books/{book_id}', '/'):
        body = client.get(path).get_data(as_text=True)
        assert f'src="/books/{book_id}/image"' in body
        assert 'storage.googleapis.com' not in body

    image = client.get(f'/books/{book_id}/image')
    assert image.status_code == 200
    assert image.headers['Content-Type'] == 'image/png'
    assert image.headers['X-Content-Type-Options'] == 'nosniff'
    assert image.get_data() == PNG


def test_book_without_a_cover_has_no_image(client):
    book_id = add_book(client, {'title': 'No cover'}, EMPTY_IMAGE)

    for path in (f'/books/{book_id}', '/'):
        body = client.get(path).get_data(as_text=True)
        assert '<img' not in body
        assert 'placekitten.com' not in body
    assert client.get(f'/books/{book_id}/image').status_code == 404


def test_edit_without_choosing_a_file_keeps_the_cover(client, books, covers):
    book_id = add_book(
        client, {'title': 'Keep cover'}, ('cover.png', 'image/png', PNG))
    object_name = books.documents[book_id]['image_object_name']

    response = post_form(
        client, f'/books/{book_id}/edit', {'title': 'Kept'}, EMPTY_IMAGE)

    assert response.status_code == 302
    assert books.documents[book_id]['image_object_name'] == object_name
    assert list(covers.objects) == [object_name]
    assert client.get(f'/books/{book_id}/image').status_code == 200


def test_replacing_a_cover_deletes_the_old_one(client, books, covers):
    book_id = add_book(
        client, {'title': 'Replace cover'}, ('cover.png', 'image/png', PNG))
    first = books.documents[book_id]['image_object_name']

    response = post_form(
        client, f'/books/{book_id}/edit', {}, ('cover.png', 'image/png', PNG))

    assert response.status_code == 302
    second = books.documents[book_id]['image_object_name']
    assert second != first
    assert list(covers.objects) == [second]


def test_image_route_when_the_object_is_gone(client, books, covers):
    book_id = add_book(
        client, {'title': 'Cover removed'}, ('cover.png', 'image/png', PNG))
    covers.objects.clear()

    assert client.get(f'/books/{book_id}/image').status_code == 404
    assert client.get(f'/books/{book_id}').status_code == 200


def test_image_route_sends_only_covers(client, books, covers):
    # A book document, written outside the app, that names some other object
    # in the bucket does not make that object readable.
    covers.objects['bookshelf-check.txt'] = (b'not a cover', 'text/plain')
    books.documents['writtenOutside1'] = {
        'title': 'Names another object',
        'image_object_name': 'bookshelf-check.txt',
    }

    image = client.get('/books/writtenOutside1/image')

    assert image.status_code == 404
    assert b'not a cover' not in image.get_data()


def test_leaves_objects_that_are_not_covers_in_place(client, books, covers):
    covers.objects['bookshelf-check.txt'] = (b'not a cover', 'text/plain')
    for book_id in ('writtenOutside1', 'writtenOutside2'):
        books.documents[book_id] = {
            'title': 'Names another object',
            'image_object_name': 'bookshelf-check.txt',
        }

    delete = client.post('/books/writtenOutside1/delete')
    assert delete.status_code == 303
    assert client.get('/books/writtenOutside1').status_code == 404
    assert 'bookshelf-check.txt' in covers.objects

    replace = post_form(
        client, '/books/writtenOutside2/edit', {},
        ('cover.png', 'image/png', PNG))
    assert replace.status_code == 302
    assert re.fullmatch(
        r'[0-9a-f]{32}\.png',
        books.documents['writtenOutside2']['image_object_name'])
    assert covers.objects['bookshelf-check.txt'] == (
        b'not a cover', 'text/plain')


def test_delete_removes_the_book_and_its_cover(client, books, covers):
    book_id = add_book(
        client, {'title': 'Delete me'}, ('cover.png', 'image/png', PNG))

    response = client.post(f'/books/{book_id}/delete')

    assert response.status_code == 303
    assert response.headers['Location'] == '/'
    assert client.get(f'/books/{book_id}').status_code == 404
    assert books.documents == {}
    assert covers.objects == {}


def test_delete_a_book_without_a_cover(client, books):
    book_id = add_book(client, {'title': 'Delete me'})

    response = client.post(f'/books/{book_id}/delete')

    assert response.status_code == 303
    assert response.headers['Location'] == '/'
    assert books.documents == {}


def test_delete_by_get_is_refused(client, books):
    book_id = add_book(client, {'title': 'Still here'})

    response = client.get(f'/books/{book_id}/delete')

    assert response.status_code == 405
    assert client.get(f'/books/{book_id}').status_code == 200
    assert book_id in books.documents


def test_book_page_deletes_with_a_post_form(client):
    book_id = add_book(client, {'title': 'Has a delete button'})

    body = client.get(f'/books/{book_id}').get_data(as_text=True)

    assert f'<form method="POST" action="/books/{book_id}/delete">' in body
    assert f'href="/books/{book_id}/delete"' not in body


@pytest.mark.parametrize('contents, filename, content_type', [
    pytest.param(
        b'<html><body><script>alert(1)</script></body></html>',
        'cover.png', 'image/png', id='html'),
    pytest.param(
        b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script>'
        b'</svg>', 'cover.svg', 'image/svg+xml', id='svg'),
    pytest.param(b'', 'cover.png', 'image/png', id='empty'),
    pytest.param(
        b'RIFF\x24\x00\x00\x00WAVEfmt ', 'cover.webp', 'image/webp',
        id='wav'),
])
def test_rejects_a_file_that_is_not_an_accepted_image(
        client, books, covers, contents, filename, content_type):
    response = post_form(
        client, '/books/add', {'title': 'Not an image'},
        (filename, content_type, contents))

    assert response.status_code == 400
    assert response.headers['Content-Type'] == 'text/plain; charset=utf-8'
    assert response.get_data(as_text=True) == 'Invalid image upload.'
    assert books.documents == {}
    assert covers.objects == {}


def test_rejects_an_oversized_image(client, books, covers):
    large = PNG + b'\0' * (2 * 1024 * 1024)

    response = post_form(
        client, '/books/add', {'title': 'Too large'},
        ('cover.png', 'image/png', large))

    assert response.status_code == 400
    assert response.get_data(as_text=True) == 'Invalid image upload.'
    assert books.documents == {}
    assert covers.objects == {}


def test_rejects_a_request_larger_than_the_request_limit(
        client, books, covers):
    large = PNG + b'\0' * (9 * 1024 * 1024)

    response = post_form(
        client, '/books/add', {'title': 'Far too large'},
        ('cover.png', 'image/png', large))

    assert response.status_code == 413
    assert books.documents == {}
    assert covers.objects == {}


def test_cover_size_limit_is_two_mebibytes(client, covers):
    at_limit = PNG + b'\0' * (2 * 1024 * 1024 - len(PNG))

    over = post_form(
        client, '/books/add', {'title': 'One byte over'},
        ('cover.png', 'image/png', at_limit + b'\0'))
    assert over.status_code == 400
    assert covers.objects == {}

    book_id = add_book(
        client, {'title': 'At the limit'},
        ('cover.png', 'image/png', at_limit))
    assert client.get(f'/books/{book_id}/image').get_data() == at_limit


def test_accepts_a_cover_just_under_the_limit(client):
    contents = PNG + b'\0' * (1900 * 1024 - len(PNG))

    book_id = add_book(
        client, {'title': 'Large cover'}, ('cover.png', 'image/png', contents))

    image = client.get(f'/books/{book_id}/image')
    assert image.status_code == 200
    assert image.get_data() == contents


def test_ignores_the_name_and_type_sent_with_an_upload(client, books, covers):
    book_id = add_book(
        client, {'title': 'Hostile name'},
        ('../../evil.php', 'text/plain', PNG))

    object_name = books.documents[book_id]['image_object_name']
    assert re.fullmatch(r'[0-9a-f]{32}\.png', object_name)
    assert covers.objects[object_name] == (PNG, 'image/png')
    image = client.get(f'/books/{book_id}/image')
    assert image.headers['Content-Type'] == 'image/png'


@pytest.mark.parametrize('contents, extension, content_type', [
    pytest.param(
        b'\xff\xd8\xff\xe0\x00\x10JFIF\x00', 'jpg', 'image/jpeg', id='jpeg'),
    pytest.param(b'GIF89a\x01\x00\x01\x00', 'gif', 'image/gif', id='gif89a'),
    pytest.param(b'GIF87a\x01\x00\x01\x00', 'gif', 'image/gif', id='gif87a'),
    pytest.param(
        b'RIFF\x1a\x00\x00\x00WEBPVP8 ', 'webp', 'image/webp', id='webp'),
])
def test_accepts_the_other_image_types(
        client, books, contents, extension, content_type):
    book_id = add_book(
        client, {'title': 'Other type'},
        ('cover.bin', 'application/octet-stream', contents))

    object_name = books.documents[book_id]['image_object_name']
    assert re.fullmatch(r'[0-9a-f]{32}\.' + extension, object_name)
    image = client.get(f'/books/{book_id}/image')
    assert image.headers['Content-Type'] == content_type
    assert image.get_data() == contents


@pytest.mark.parametrize('name, value', [
    ('image_object_name', 'bookshelf-check.txt'),
    ('image_url', 'https://example.com/x'),
    ('imageUrl', 'https://example.com/x'),
    ('publishedDate', '1851'),
    ('id', 'x'),
])
def test_add_rejects_a_field_the_form_does_not_have(
        client, books, name, value):
    response = post_form(
        client, '/books/add', {'title': 'Extra field', name: value})

    assert response.status_code == 400
    assert response.headers['Content-Type'] == 'text/plain; charset=utf-8'
    assert response.get_data(as_text=True) == 'Unsupported form field.'
    assert books.documents == {}


@pytest.mark.parametrize('fields', [
    pytest.param({'title': 'Extra field', 'image_url': 'x'}, id='extra-field'),
    pytest.param({'title': 'a' * 201}, id='too-long'),
])
def test_add_does_not_store_the_cover_of_a_rejected_form(
        client, books, covers, fields):
    response = post_form(
        client, '/books/add', fields, ('cover.png', 'image/png', PNG))

    assert response.status_code == 400
    assert books.documents == {}
    assert covers.objects == {}
    covers.bucket.blob.assert_not_called()


@pytest.mark.parametrize('fields', [
    pytest.param({'title': 'Extra field', 'image_url': 'x'}, id='extra-field'),
    pytest.param({'title': 'a' * 201}, id='too-long'),
])
def test_edit_does_not_store_the_cover_of_a_rejected_form(
        client, books, covers, fields):
    book_id = add_book(
        client, {'title': 'Has a cover'}, ('cover.png', 'image/png', PNG))
    object_name = books.documents[book_id]['image_object_name']

    response = post_form(
        client, f'/books/{book_id}/edit', fields,
        ('cover.png', 'image/png', PNG + b'\0'))

    assert response.status_code == 400
    assert books.documents[book_id]['image_object_name'] == object_name
    assert covers.objects == {object_name: (PNG, 'image/png')}


def test_edit_rejects_a_field_the_form_does_not_have(client, books, covers):
    covers.objects['bookshelf-check.txt'] = (b'not a cover', 'text/plain')
    book_id = add_book(client, {'title': 'Extra field on edit'})

    response = post_form(
        client, f'/books/{book_id}/edit',
        {'image_object_name': 'bookshelf-check.txt'})

    assert response.status_code == 400
    assert 'image_object_name' not in books.documents[book_id]

    assert client.post(f'/books/{book_id}/delete').status_code == 303
    assert 'bookshelf-check.txt' in covers.objects


@pytest.mark.parametrize('fields', [
    [('title[0]', 'a'), ('title[1]', 'b')],
    [('title[]', 'a')],
    [('title', 'a'), ('title', 'b')],
])
def test_rejects_a_field_that_is_not_one_text_value(client, books, fields):
    response = post_form(client, '/books/add', fields)

    assert response.status_code == 400
    assert response.get_data(as_text=True) == 'Unsupported form field.'
    assert books.documents == {}


@pytest.mark.parametrize('name, limit', [
    ('title', 200),
    ('author', 200),
    ('published_date', 100),
    ('description', 5000),
])
def test_field_length_limits(client, books, name, limit):
    too_long = post_form(client, '/books/add', {name: 'a' * (limit + 1)})
    assert too_long.status_code == 400
    assert too_long.get_data(as_text=True) == 'A form field is too long.'
    assert books.documents == {}

    book_id = add_book(client, {name: 'a' * limit})
    assert books.documents[book_id][name] == 'a' * limit


def test_field_length_is_counted_in_bytes(client, books):
    # Each of these characters is two bytes in UTF-8.
    too_long = post_form(client, '/books/add', {'title': '\u00e9' * 101})
    assert too_long.status_code == 400
    assert books.documents == {}

    add_book(client, {'title': '\u00e9' * 100})


def test_edit_rejects_a_field_that_is_too_long(client, books):
    book_id = add_book(client, {'title': 'Short'})

    response = post_form(
        client, f'/books/{book_id}/edit', {'title': 'a' * 201})

    assert response.status_code == 400
    assert books.documents[book_id]['title'] == 'Short'


def test_pages_escape_stored_text(client):
    script = '<script>alert("marker")</script>'
    breakout = '"><img src=x onerror=alert(\'marker\')>'
    book_id = add_book(client, {
        'title': script,
        'author': breakout,
        'published_date': breakout,
        'description': f'</textarea>{script}',
    })

    for path in (f'/books/{book_id}', f'/books/{book_id}/edit', '/'):
        body = client.get(path).get_data(as_text=True)
        assert script not in body, path
        assert breakout not in body, path
        assert '&lt;script&gt;alert(' in body, path


def test_error_response_leaves_out_the_uploaded_file_name(client):
    response = post_form(
        client, '/books/add', {'title': 'Named with markup'},
        ('<img src=x onerror=alert(1)>.png', 'image/png', b'not an image'))

    assert response.status_code == 400
    assert '<img src=x' not in response.get_data(as_text=True)


@pytest.mark.parametrize('headers', CROSS_SITE_HEADERS)
def test_refuses_a_form_sent_from_another_site(client, books, headers):
    book_id = add_book(client, {'title': 'Target of a forged request'})

    add = post_form(
        client, '/books/add', {'title': 'Cross-site'}, headers=headers)
    edit = post_form(
        client, f'/books/{book_id}/edit', {'title': 'Cross-site'},
        headers=headers)
    delete = client.post(f'/books/{book_id}/delete', headers=headers)

    for response in (add, edit, delete):
        assert response.status_code == 403
        assert response.headers['Content-Type'] == 'text/plain; charset=utf-8'
        assert response.get_data(as_text=True) == 'Cross-site request refused.'
    assert list(books.documents) == [book_id]
    assert books.documents[book_id]['title'] == 'Target of a forged request'


@pytest.mark.parametrize('headers', SAME_SITE_HEADERS)
def test_accepts_a_form_sent_from_the_apps_own_pages(client, books, headers):
    book_id = add_book(client, {'title': 'Same site'}, headers=headers)

    edit = post_form(
        client, f'/books/{book_id}/edit', {'title': 'Edited'}, headers=headers)
    assert edit.status_code == 302

    delete = client.post(f'/books/{book_id}/delete', headers=headers)
    assert delete.status_code == 303
    assert books.documents == {}


def test_origin_is_compared_with_the_host_and_port(main_module, books):
    # A client that is sent to the address a local server listens on.
    client = main_module.app.test_client()
    base_url = 'http://localhost:8080'

    same = client.post(
        '/books/add', base_url=base_url, data={'title': 'Same port'},
        headers={'Origin': 'http://LOCALHOST:8080'})
    other_port = client.post(
        '/books/add', base_url=base_url, data={'title': 'Other port'},
        headers={'Origin': 'http://localhost:9090'})
    other_host = client.post(
        '/books/add', base_url=base_url, data={'title': 'Other host'},
        headers={'Origin': 'http://localhost.attacker.example:8080'})

    assert same.status_code == 302
    assert other_port.status_code == 403
    assert other_host.status_code == 403
    assert [book['title'] for book in books.documents.values()] == [
        'Same port']


def test_reading_is_allowed_from_another_site(client):
    response = client.get('/', headers={'Sec-Fetch-Site': 'cross-site'})

    assert response.status_code == 200


def test_logs_route_writes_a_notice_entry(client, capsys):
    response = client.get('/logs')

    assert response.status_code == 302
    assert response.headers['Location'] == '/'
    assert 'Set-Cookie' not in response.headers
    assert log_entries(capsys) == [{
        'severity': 'NOTICE',
        'message': 'Hey, you triggered a custom log entry. Good job!',
    }]


def test_pages_load_one_stylesheet_and_no_script(client):
    book_id = add_book(client, {'title': 'Any book'})

    for path in ('/', '/books/add', f'/books/{book_id}',
                 f'/books/{book_id}/edit'):
        response = client.get(path)
        body = response.get_data(as_text=True)
        assert STYLESHEET in body, path
        assert body.count('<link') == 1, path
        assert '<script' not in body, path
        assert 'Set-Cookie' not in response.headers, path


def use_project_setting(modules, monkeypatch, value):
    """Loads the settings again with GOOGLE_CLOUD_PROJECT set to a value.

    Args:
        value: The value, or None to leave the variable unset.
    """
    if value is None:
        monkeypatch.delenv('GOOGLE_CLOUD_PROJECT', raising=False)
    else:
        monkeypatch.setenv('GOOGLE_CLOUD_PROJECT', value)
    importlib.reload(modules['firestore'])
    importlib.reload(modules['storage'])


def check_every_call(client_cls, expected):
    """Checks that a client class was called, each time in the same way."""
    assert client_cls.call_count > 0
    assert client_cls.call_args_list == [expected] * client_cls.call_count


def test_project_setting_reaches_both_clients(
        client, modules, monkeypatch, firestore_client_cls,
        storage_client_cls):
    use_project_setting(modules, monkeypatch, 'configured-project-id')

    book_id = add_book(
        client, {'title': 'Configured'}, ('cover.png', 'image/png', PNG))
    assert client.get(f'/books/{book_id}/image').status_code == 200

    check_every_call(firestore_client_cls, mock.call(
        project='configured-project-id', database='(default)'))
    check_every_call(
        storage_client_cls, mock.call(project='configured-project-id'))
    storage_client_cls.return_value.bucket.assert_called_with(
        'configured-project-id_bucket')


def check_clients_are_given_no_project(
        client, firestore_client_cls, storage_client_cls):
    book_id = add_book(
        client, {'title': 'Not configured'}, ('cover.png', 'image/png', PNG))
    assert client.get(f'/books/{book_id}/image').status_code == 200

    # None is what the Firestore client takes when no project is passed. The
    # Cloud Storage client treats None as "no project", so it gets no
    # argument.
    check_every_call(
        firestore_client_cls, mock.call(project=None, database='(default)'))
    check_every_call(storage_client_cls, mock.call())
    # The bucket is named after the project that the client found.
    storage_client_cls.return_value.bucket.assert_called_with(
        f'{PROJECT_ID}_bucket')


def test_clients_find_the_project_when_the_setting_is_unset(
        client, modules, monkeypatch, firestore_client_cls,
        storage_client_cls):
    use_project_setting(modules, monkeypatch, None)

    check_clients_are_given_no_project(
        client, firestore_client_cls, storage_client_cls)


def test_clients_find_the_project_when_the_setting_is_empty(
        client, modules, monkeypatch, firestore_client_cls,
        storage_client_cls):
    use_project_setting(modules, monkeypatch, '')

    check_clients_are_given_no_project(
        client, firestore_client_cls, storage_client_cls)
