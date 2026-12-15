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

"""Checks of a running copy of the app, made over HTTP only.

The checks add, change, and delete books in the Firestore database and the
bucket that the running app uses. They remove the books that they add.

Environment variables:
    BOOKSHELF_URL: The address of the app, for example the URL printed by
        `gcloud run deploy`, or http://localhost:8080. Without it, every
        check is skipped.
    BOOKSHELF_ID_TOKEN: An identity token, if the service requires
        authentication: `gcloud auth print-identity-token`.
"""

import os
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request

import pytest

BASE_URL = os.environ.get('BOOKSHELF_URL', '').rstrip('/')
ID_TOKEN = os.environ.get('BOOKSHELF_ID_TOKEN', '')

pytestmark = pytest.mark.skipif(
    not BASE_URL, reason='BOOKSHELF_URL is not set.')

BOUNDARY = 'bookshelf-check-boundary'

with open(os.path.join(os.path.dirname(__file__), 'images',
                       'moby-dick.png'), 'rb') as cover_file:
    PNG = cover_file.read()

COVER = ('cover.png', 'image/png', PNG)

# A file input that the visitor left empty, as a browser sends it.
EMPTY_IMAGE = ('', 'application/octet-stream', b'')

STYLESHEET = (
    '<link rel="stylesheet" href="https://maxcdn.bootstrapcdn.com/bootstrap/'
    '3.3.2/css/bootstrap.min.css" integrity="sha384-Tfj13fqQQqqzQFuaZ81WDzmmO'
    'U610WeS08VMuHmElK5oI2f7NwojuL6VupYXR/jK" crossorigin="anonymous">')

FIXED_ERROR_PAGE = 'An internal error occurred. See logs for full stacktrace.'


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Returns redirects to the caller instead of following them."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


class Reply:
    def __init__(self, status, headers, body):
        self.status = status
        self.headers = headers
        self.body = body
        self.text = body.decode('utf-8', errors='replace')


def send(method, path, fields=None, image=None, headers=None, token=True):
    """Sends one request to the app.

    Args:
        fields: Form fields to post, as a dict or a list of (name, value)
            pairs.
        image: The "image" file part: (filename, content type, contents).
            With it, the form is sent as multipart/form-data.
        headers: Extra request headers.
        token: Whether to send the identity token.
    """
    request_headers = dict(headers or {})
    if token and ID_TOKEN:
        request_headers['Authorization'] = f'Bearer {ID_TOKEN}'

    pairs = list(fields.items() if isinstance(fields, dict) else fields or [])
    data = None
    if image is not None:
        data = b''
        for name, value in pairs:
            data += (
                f'--{BOUNDARY}\r\n'
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                f'{value}\r\n').encode('utf-8')
        filename, content_type, contents = image
        data += (
            f'--{BOUNDARY}\r\n'
            f'Content-Disposition: form-data; name="image"; '
            f'filename="{filename}"\r\n'
            f'Content-Type: {content_type}\r\n\r\n').encode('utf-8')
        data += contents + b'\r\n' + f'--{BOUNDARY}--\r\n'.encode('utf-8')
        request_headers['Content-Type'] = (
            f'multipart/form-data; boundary={BOUNDARY}')
    elif method == 'POST':
        data = urllib.parse.urlencode(pairs).encode('utf-8')
        request_headers['Content-Type'] = 'application/x-www-form-urlencoded'

    request = urllib.request.Request(
        BASE_URL + path, data=data, headers=request_headers, method=method)
    try:
        with _opener.open(request, timeout=120) as response:
            return Reply(response.status, response.headers, response.read())
    except urllib.error.HTTPError as error:
        # Redirects and error responses are returned to the check as they
        # are.
        return Reply(error.code, error.headers, error.read())


@pytest.fixture
def book_ids():
    """Collects the IDs of the books a check adds, and deletes them after."""
    ids = []
    yield ids
    for book_id in ids:
        send('POST', f'/books/{book_id}/delete')


@pytest.fixture
def marker():
    """Text that is new for each check, so that checks do not collide."""
    return secrets.token_hex(6)


def add_book(book_ids, fields, image=None, headers=None):
    """Adds a book through the form and returns its ID."""
    reply = send('POST', '/books/add', fields, image, headers)
    assert reply.status == 302, reply.text
    match = re.fullmatch(
        r'/books/([A-Za-z0-9]+)', reply.headers['Location'])
    assert match, reply.headers['Location']
    book_ids.append(match.group(1))
    return match.group(1)


def list_pages():
    """Yields the text of each page of the list, following the More links."""
    path = '/'
    for _ in range(200):
        reply = send('GET', path)
        assert reply.status == 200, path
        yield reply.text
        more = re.search(
            r'href="\?page_token=([A-Za-z0-9]+)">More', reply.text)
        if not more:
            return
        path = f'/?page_token={more.group(1)}'


def list_contains(text):
    return any(text in page for page in list_pages())


def test_home_page_and_add_form():
    home = send('GET', '/')
    assert home.status == 200
    assert 'Add book' in home.text

    form = send('GET', '/books/add')
    assert form.status == 200
    assert 'name="title"' in form.text
    for name in ('image_url', 'imageUrl', 'image_object_name'):
        assert name not in form.text


@pytest.mark.skipif(not ID_TOKEN, reason='BOOKSHELF_ID_TOKEN is not set.')
def test_request_without_a_token_is_refused():
    assert send('GET', '/', token=False).status == 403


def test_pages_load_one_stylesheet_and_no_script(book_ids, marker):
    book_id = add_book(book_ids, {'title': f'Any book {marker}'})

    for path in ('/', '/books/add', f'/books/{book_id}',
                 f'/books/{book_id}/edit'):
        reply = send('GET', path)
        assert STYLESHEET in reply.text, path
        assert reply.text.count('<link') == 1, path
        assert '<script' not in reply.text, path
        assert 'placekitten.com' not in reply.text, path
        assert reply.headers.get('Set-Cookie') is None, path


def test_create_and_get_a_book(book_ids, marker):
    book_id = add_book(book_ids, {
        'title': f'Moby Dick {marker}',
        'author': 'Herman Melville',
        'published_date': '1851',
        'description': '',
    }, EMPTY_IMAGE)

    reply = send('GET', f'/books/{book_id}')
    assert reply.status == 200
    assert f'Moby Dick {marker}' in reply.text
    assert 'Herman Melville' in reply.text
    assert '1851' in reply.text
    assert '<img' not in reply.text
    assert send('GET', f'/books/{book_id}/image').status == 404
    assert list_contains(f'Moby Dick {marker}')


def test_unknown_book_returns_404():
    assert send('GET', '/books/doesNotExist123').status == 404
    assert send('GET', '/books/doesNotExist123/edit').status == 404
    assert send('GET', '/books/doesNotExist123/image').status == 404
    edit = send('POST', '/books/doesNotExist123/edit', {'title': 'x'})
    assert edit.status == 404
    assert send('POST', '/books/doesNotExist123/delete').status == 404
    # Editing a book that does not exist does not create it.
    assert send('GET', '/books/doesNotExist123').status == 404

    markup = send('GET', '/books/%3Cscript%3Ealert(1)%3C%2Fscript%3E')
    assert markup.status == 404
    assert '<script>alert(1)' not in markup.text


def test_list_pages_through_the_books(book_ids, marker):
    for number in range(1, 12):
        add_book(book_ids, {'title': f'Paging {marker} {number:02d}'})

    found = []
    pages = 0
    for page in list_pages():
        pages += 1
        on_this_page = re.findall(rf'<h4>(Paging {marker} \d\d)</h4>', page)
        assert len(on_this_page) <= 10
        found += on_this_page

    assert found == [
        f'Paging {marker} {number:02d}' for number in range(1, 12)]
    assert pages >= 2


def test_edit_keeps_the_fields_that_the_form_did_not_send(book_ids, marker):
    book_id = add_book(book_ids, {
        'title': f'Before {marker}', 'author': 'Original Author'})

    form = send('GET', f'/books/{book_id}/edit')
    assert form.status == 200
    assert f'value="Before {marker}"' in form.text
    assert 'value="Original Author"' in form.text

    edit = send('POST', f'/books/{book_id}/edit', {
        'title': f'After {marker}', 'description': '**New**'})
    assert edit.status == 302
    assert edit.headers['Location'] == f'/books/{book_id}'

    reply = send('GET', f'/books/{book_id}')
    assert f'After {marker}' in reply.text
    assert '**New**' in reply.text
    assert 'Original Author' in reply.text


def test_cover_is_served_by_the_app(book_ids, marker):
    book_id = add_book(book_ids, {'title': f'With cover {marker}'}, COVER)

    page = send('GET', f'/books/{book_id}')
    assert page.status == 200
    assert f'src="/books/{book_id}/image"' in page.text
    assert 'storage.googleapis.com' not in page.text

    image = send('GET', f'/books/{book_id}/image')
    assert image.status == 200
    assert image.headers['Content-Type'].startswith('image/png')
    assert image.headers['X-Content-Type-Options'] == 'nosniff'
    assert image.body == PNG

    # Saving the form without choosing a file keeps the cover.
    edit = send('POST', f'/books/{book_id}/edit',
                {'title': f'Kept {marker}'}, EMPTY_IMAGE)
    assert edit.status == 302
    assert send('GET', f'/books/{book_id}/image').body == PNG

    # A new cover replaces it.
    other = PNG + b'\0'
    edit = send('POST', f'/books/{book_id}/edit', {},
                ('cover.png', 'image/png', other))
    assert edit.status == 302
    assert send('GET', f'/books/{book_id}/image').body == other


def test_delete_removes_the_book(book_ids, marker):
    for image in (COVER, EMPTY_IMAGE):
        book_id = add_book(book_ids, {'title': f'Delete me {marker}'}, image)

        delete = send('POST', f'/books/{book_id}/delete')

        assert delete.status == 303
        assert delete.headers['Location'] == '/'
        assert send('GET', f'/books/{book_id}').status == 404
        assert send('GET', f'/books/{book_id}/image').status == 404


def test_delete_by_get_is_refused(book_ids, marker):
    book_id = add_book(book_ids, {'title': f'Still here {marker}'})

    assert send('GET', f'/books/{book_id}/delete').status == 405
    assert send('GET', f'/books/{book_id}').status == 200


@pytest.mark.parametrize('contents, filename, content_type', [
    pytest.param(
        b'<html><body><script>alert(1)</script></body></html>',
        'cover.png', 'image/png', id='html'),
    pytest.param(
        b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script>'
        b'</svg>', 'cover.svg', 'image/svg+xml', id='svg'),
    pytest.param(
        PNG + b'\0' * (2 * 1024 * 1024), 'cover.png', 'image/png',
        id='oversized'),
    pytest.param(
        b'not an image', '<img src=x onerror=alert(1)>.png', 'image/png',
        id='markup-in-name'),
])
def test_rejects_an_upload_that_is_not_an_accepted_image(
        marker, contents, filename, content_type):
    title = f'Not accepted {marker}'

    reply = send('POST', '/books/add', {'title': title},
                 (filename, content_type, contents))

    assert reply.status == 400
    assert reply.text == 'Invalid image upload.'
    assert not list_contains(title)


def test_accepts_a_cover_just_under_the_limit(book_ids, marker):
    contents = PNG + b'\0' * (1900 * 1024 - len(PNG))

    book_id = add_book(book_ids, {'title': f'Large cover {marker}'},
                       ('cover.png', 'image/png', contents))

    image = send('GET', f'/books/{book_id}/image')
    assert image.status == 200
    assert image.body == contents


def test_ignores_the_name_and_type_sent_with_an_upload(book_ids, marker):
    book_id = add_book(book_ids, {'title': f'Hostile name {marker}'},
                       ('../../evil.php', 'text/plain', PNG))

    image = send('GET', f'/books/{book_id}/image')
    assert image.status == 200
    assert image.headers['Content-Type'].startswith('image/png')


@pytest.mark.parametrize('fields', [
    {'image_object_name': 'bookshelf-check.txt'},
    {'image_url': 'https://example.com/x'},
    {'imageUrl': 'https://example.com/x'},
    {'id': 'x'},
    [('title[0]', 'a'), ('title[1]', 'b')],
    [('title', 'a'), ('title', 'b')],
])
def test_add_rejects_a_field_the_form_does_not_have(marker, fields):
    title = f'Extra field {marker}'
    pairs = list(fields.items() if isinstance(fields, dict) else fields)

    reply = send('POST', '/books/add', [('title', title)] + pairs)

    assert reply.status == 400
    assert reply.text == 'Unsupported form field.'
    assert not list_contains(title)


def test_edit_rejects_a_field_the_form_does_not_have(book_ids, marker):
    book_id = add_book(book_ids, {'title': f'Extra field on edit {marker}'})

    reply = send('POST', f'/books/{book_id}/edit',
                 {'image_object_name': 'bookshelf-check.txt'})

    assert reply.status == 400
    assert '<img' not in send('GET', f'/books/{book_id}').text


@pytest.mark.parametrize('name, limit', [
    ('title', 200),
    ('author', 200),
    ('published_date', 100),
    ('description', 5000),
])
def test_field_length_limits(book_ids, marker, name, limit):
    too_long = send('POST', '/books/add', {
        'title': f'Too long {marker}',
        name: f'x{marker}'.ljust(limit + 1, 'a'),
    })
    assert too_long.status == 400
    assert too_long.text == 'A form field is too long.'
    assert not list_contains(f'x{marker}')
    assert not list_contains(f'Too long {marker}')

    add_book(book_ids, {
        'title': f'At the limit {marker}',
        name: marker.ljust(limit, 'a'),
    })


def test_pages_escape_stored_text(book_ids, marker):
    script = f'<script>alert("{marker}")</script>'
    breakout = f'"><img src=x onerror=alert(\'{marker}\')>'
    book_id = add_book(book_ids, {
        'title': script,
        'author': breakout,
        'published_date': breakout,
        'description': f'</textarea>{script}',
    })

    for path in (f'/books/{book_id}', f'/books/{book_id}/edit'):
        text = send('GET', path).text
        assert script not in text, path
        assert breakout not in text, path
        assert '&lt;script&gt;alert(' in text, path

    shown = False
    for page in list_pages():
        assert script not in page
        assert breakout not in page
        if f'/books/{book_id}"' in page:
            assert '&lt;script&gt;alert(' in page
            shown = True
    assert shown, 'The book was not found in the list.'


def test_refuses_a_form_sent_from_another_site(book_ids, marker):
    title = f'Cross-site {marker}'
    book_id = add_book(book_ids, {'title': f'Target {marker}'})

    for headers in (
            {'Sec-Fetch-Site': 'cross-site'},
            {'Sec-Fetch-Site': 'same-site'},
            {'Sec-Fetch-Site': 'cross-site', 'Origin': BASE_URL},
            {'Origin': 'https://attacker.example'},
            {'Origin': 'null'}):
        add = send('POST', '/books/add', {'title': title}, headers=headers)
        assert add.status == 403, headers
        edit = send('POST', f'/books/{book_id}/edit', {'title': title},
                    headers=headers)
        assert edit.status == 403, headers
        delete = send('POST', f'/books/{book_id}/delete', headers=headers)
        assert delete.status == 403, headers

    assert not list_contains(title)
    assert send('GET', f'/books/{book_id}').status == 200

    # Reading a page from another site is allowed, for example by a link.
    read = send('GET', '/', headers={'Sec-Fetch-Site': 'cross-site'})
    assert read.status == 200


def test_accepts_a_form_sent_from_the_apps_own_pages(book_ids, marker):
    for headers in (
            {'Sec-Fetch-Site': 'same-origin'},
            {'Sec-Fetch-Site': 'same-origin', 'Origin': BASE_URL},
            {'Origin': BASE_URL},
            {}):
        book_id = add_book(
            book_ids, {'title': f'Same site {marker}'}, headers=headers)
        delete = send('POST', f'/books/{book_id}/delete', headers=headers)
        assert delete.status == 303, headers


def test_logs_route_redirects_to_the_home_page():
    reply = send('GET', '/logs')

    assert reply.status == 302
    assert reply.headers['Location'] == '/'
    assert reply.headers.get('Set-Cookie') is None


def test_errors_route_returns_the_fixed_error_page():
    reply = send('GET', '/errors')

    assert reply.status == 500
    assert reply.text == FIXED_ERROR_PAGE
