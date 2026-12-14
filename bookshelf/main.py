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

# NOTE: This is a demo app for a tutorial, not a production app. It has no
# sign-in, so anyone who can reach it can add, change, and delete books.
# Deploy it so that only you can reach it. A production app would also need
# user accounts, permissions, and limits on how much each user can upload.

import json
import re
import sys
import traceback
from urllib.parse import urlsplit

import firestore
from flask import Flask, redirect, render_template, request, Response
import storage

# The number of books on one page of the list.
PAGE_SIZE = 10

# The fields a visitor can set from the form, and the longest value each one
# accepts, in bytes.
FIELD_LIMITS = {
    'title': 200,
    'author': 200,
    'published_date': 100,
    'description': 5000,
}

# Firestore generates document IDs from letters and digits, and accepts IDs
# of up to 1,500 bytes. Matching that here keeps other characters, and IDs
# that Firestore would refuse, out of document paths.
BOOK_ID = re.compile(r'[A-Za-z0-9]{1,1500}')

# Request methods that only read data.
SAFE_METHODS = ('GET', 'HEAD', 'OPTIONS')


class BookshelfApp(Flask):
    """A Flask app that reports each unhandled exception once."""

    def log_exception(self, exc_info):
        # Flask logs the exception here as plain text. The 500 handler in
        # this file writes the error report, so a second log is not needed.
        pass


app = BookshelfApp(__name__)

# Refuse a request that says it is larger than this, before reading it.
app.config['MAX_CONTENT_LENGTH'] = 8 * 1024 * 1024

# Answer every unhandled exception with the 500 handler in this file, also
# when Flask runs in debug mode, so that no response has an exception's text.
app.config['PROPAGATE_EXCEPTIONS'] = False


class UnsupportedField(ValueError):
    """A submitted form that has something other than the book fields."""


class FieldTooLong(ValueError):
    """A submitted form with more text in a field than the app accepts."""


def text(message: str, status: int) -> Response:
    """Returns a plain text response."""
    return Response(message, status=status, mimetype='text/plain')


def write_log(severity: str, message: str, **fields) -> None:
    """Writes one entry to Cloud Logging.

    Cloud Run sends each line written to stderr to Cloud Logging, and reads
    the severity and message from a line that is a JSON object.
    """
    entry = {'severity': severity, 'message': message, **fields}
    print(json.dumps(entry), file=sys.stderr, flush=True)


def is_from_this_site() -> bool:
    """Returns whether the current request was sent by this app's own pages.

    Browsers say where a request came from in the Sec-Fetch-Site and Origin
    headers, and a web page cannot change those headers. The check needs no
    session, cookie, or secret.
    """
    # Current browsers send Sec-Fetch-Site. "same-origin" is a page of this
    # app, and "none" is the visitor (an address typed, a bookmark).
    site = request.headers.get('Sec-Fetch-Site', '')
    if site:
        return site in ('same-origin', 'none')

    # Older browsers send only Origin. A request with neither header is not
    # from a browser (for example, curl), so it is not a forgery.
    origin = request.headers.get('Origin', '')
    if not origin:
        return True

    # Compare the host and port of the sending page with the host and port
    # that the request was sent to.
    try:
        parts = urlsplit(origin)
        host, port = parts.hostname, parts.port
    except ValueError:
        return False
    if not host:
        return False
    if ':' in host:
        # An IPv6 address is in brackets in the Host header.
        host = f'[{host}]'
    origin_host = f'{host}:{port}' if port else host
    return origin_host.lower() == request.headers.get('Host', '').lower()


@app.before_request
def refuse_cross_site_requests():
    """Refuses requests that change data when another website sent them.

    Without this check, a page on any website could submit the app's forms
    from a visitor's browser (cross-site request forgery).
    """
    if request.method in SAFE_METHODS or is_from_this_site():
        return None
    return text('Cross-site request refused.', 403)


def find_book(book_id: str) -> dict | None:
    """Returns the book with this ID, or None if there is none."""
    if not BOOK_ID.fullmatch(book_id):
        return None
    return firestore.read(book_id)


def book_fields() -> dict[str, str]:
    """Returns the book fields in the submitted form.

    Only the fields of the form are accepted, and only as text. This keeps a
    visitor from setting fields that the app manages, such as the name of the
    cover's object.

    Raises:
        UnsupportedField: If the form has anything else.
        FieldTooLong: If a field has too much text.
    """
    fields = {}
    for name, values in request.form.lists():
        if name not in FIELD_LIMITS or len(values) != 1:
            raise UnsupportedField()
        if len(values[0].encode('utf-8')) > FIELD_LIMITS[name]:
            raise FieldTooLong()
        fields[name] = values[0]
    return fields


# [START upload_image_file]
def upload_image_file() -> str | None:
    """Stores the uploaded cover image in Cloud Storage.

    Returns the name of the new object, or None if the visitor did not
    choose a file.
    """
    img = request.files.get('image')
    if not img:
        return None

    # Read one byte more than the limit, so that a file that is too large is
    # refused without reading the rest of it.
    contents = img.read(storage.MAX_BYTES + 1)

    return storage.upload_file(contents)
# [END upload_image_file]


@app.route('/')
def list():
    # The page token is the ID of the last book on the previous page.
    token = request.args.get('page_token', '')
    after_book_id = token if BOOK_ID.fullmatch(token) else None

    # Ask for one book more than a page holds, to learn whether there is a
    # next page.
    books = firestore.next_page(
        limit=PAGE_SIZE + 1, after_book_id=after_book_id)
    has_more = len(books) > PAGE_SIZE
    books = books[:PAGE_SIZE]
    next_page_token = books[-1]['id'] if has_more else None

    return render_template(
        'list.html', books=books, next_page_token=next_page_token)


@app.route('/books/<book_id>')
def view(book_id: str):
    book = find_book(book_id)
    if book is None:
        return text('Book not found.', 404)

    return render_template('view.html', book=book)


@app.route('/books/<book_id>/image')
def image(book_id: str):
    """Sends a book's cover image from Cloud Storage to the browser."""
    # Send only an object that the app stored as a cover. A book that names
    # some other object does not make that object readable.
    book = find_book(book_id)
    object_name = book[firestore.COVER_FIELD] if book else None
    contents = storage.read_file(object_name) if object_name else None
    if contents is None:
        return text('Image not found.', 404)

    response = Response(contents, mimetype=storage.content_type(object_name))
    # Tell the browser to treat the response as this image type only.
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


@app.route('/books/add', methods=['GET', 'POST'])
def add():
    if request.method == 'POST':
        # A form or a file that the app does not accept raises an exception,
        # which one of the 400 handlers in this file answers.
        data = book_fields()
        object_name = upload_image_file()

        # Store every book field, so that each book document has the same
        # shape.
        for field in firestore.TEXT_FIELDS:
            data.setdefault(field, '')
        if object_name:
            data[firestore.COVER_FIELD] = object_name

        book_id = firestore.create(data)

        return redirect(f'/books/{book_id}')

    return render_template('form.html', action='Add', book={})


@app.route('/books/<book_id>/edit', methods=['GET', 'POST'])
def edit(book_id: str):
    book = find_book(book_id)
    if book is None:
        return text('Book not found.', 404)

    if request.method == 'POST':
        # A form or a file that the app does not accept raises an exception,
        # which one of the 400 handlers in this file answers.
        data = book_fields()
        object_name = upload_image_file()

        if object_name:
            data[firestore.COVER_FIELD] = object_name

        # Fields missing from the form keep their stored values.
        firestore.update(book['id'], data)

        # After a new cover is stored, no book refers to the previous one.
        if object_name and book[firestore.COVER_FIELD]:
            storage.delete_file(book[firestore.COVER_FIELD])

        return redirect(f"/books/{book['id']}")

    return render_template('form.html', action='Edit', book=book)


@app.route('/books/<book_id>/delete', methods=['POST'])
def delete(book_id: str):
    """Deletes a book and its cover image."""
    book = find_book(book_id)
    if book is None:
        return text('Book not found.', 404)

    firestore.delete(book['id'])

    # Delete only the object that the app stored for this book.
    if book[firestore.COVER_FIELD]:
        storage.delete_file(book[firestore.COVER_FIELD])

    return redirect('/', code=303)


@app.route('/logs')
def logs():
    """Writes an entry of severity NOTICE to Cloud Logging."""
    write_log('NOTICE', 'Hey, you triggered a custom log entry. Good job!')
    return redirect('/')


@app.route('/errors')
def errors():
    """Raises an exception, to show how errors are reported."""
    raise Exception('This is an intentional exception.')


# The responses to a refused form are fixed messages. They do not use the
# text of the exception.
@app.errorhandler(UnsupportedField)
def unsupported_field(e):
    return text('Unsupported form field.', 400)


@app.errorhandler(FieldTooLong)
def field_too_long(e):
    return text('A form field is too long.', 400)


@app.errorhandler(storage.InvalidUpload)
def invalid_upload(e):
    return text('Invalid image upload.', 400)


@app.errorhandler(500)
def server_error(e):
    """Reports an unexpected exception to Error Reporting.

    A log entry with this "@type" field and a stack trace in its message is
    an error report.
    """
    # Flask passes an unhandled exception wrapped in an InternalServerError.
    error = getattr(e, 'original_exception', None) or e
    stack_trace = ''.join(traceback.format_exception(error))
    write_log(
        'ERROR',
        stack_trace,
        **{
            '@type': 'type.googleapis.com/google.devtools.'
                     'clouderrorreporting.v1beta1.ReportedErrorEvent',
            'context': {
                'httpRequest': {'method': request.method, 'url': request.url},
            },
        })

    # The response leaves out the exception. Its text can include request
    # data, and the page is served as HTML. Error Reporting has the details.
    return 'An internal error occurred. See logs for full stacktrace.', 500


# This is only used when running locally. When running live, gunicorn runs
# the application.
if __name__ == '__main__':
    app.run(host='127.0.0.1', port=8080)
