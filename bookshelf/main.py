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

import logging
import os
import re
import secrets

import firestore
from flask import current_app, flash, Flask, redirect, render_template
from flask import request, Response
from google.cloud import error_reporting
import google.cloud.logging
from markupsafe import Markup
import storage

# The number of books on one page of the list.
PAGE_SIZE = 10

# Firestore generates document IDs from letters and digits, and accepts IDs
# of up to 1,500 bytes. Matching that here keeps other characters, and IDs
# that Firestore would refuse, out of document paths.
BOOK_ID = re.compile(r'[A-Za-z0-9]{1,1500}')


# [START upload_image_file]
def upload_image_file(img):
    """
    Upload the user-uploaded file to Google Cloud Storage and retrieve its
    publicly-accessible URL.
    """
    if not img:
        return None

    public_url = storage.upload_file(
        img.read(),
        img.filename,
        img.content_type
    )

    current_app.logger.info(
        'Uploaded file %s as %s.', img.filename, public_url)

    return public_url
# [END upload_image_file]


app = Flask(__name__)
# Flask signs session cookies with SECRET_KEY, so it must never be a value
# published in source code. Set the FLASK_SECRET_KEY environment variable to
# a long random value shared by every instance of the app. If it isn't set,
# a random key is generated for this process only: sessions (used here for
# flashed messages) then don't survive restarts and aren't shared between
# instances.
app.config.update(
    SECRET_KEY=os.environ.get('FLASK_SECRET_KEY') or secrets.token_hex(32),
    MAX_CONTENT_LENGTH=8 * 1024 * 1024,
    ALLOWED_EXTENSIONS=set(['png', 'jpg', 'jpeg', 'gif'])
)

app.debug = False
app.testing = False

# Configure logging
if not app.testing:
    logging.basicConfig(level=logging.INFO)
    client = google.cloud.logging.Client()
    # Attaches a Google Stackdriver logging handler to the root logger
    client.setup_logging()


def text(message: str, status: int) -> Response:
    """Returns a plain text response."""
    return Response(message, status=status, mimetype='text/plain')


def find_book(book_id: str) -> dict | None:
    """Returns the book with this ID, or None if there is none."""
    if not BOOK_ID.fullmatch(book_id):
        return None
    return firestore.read(book_id)


@app.route('/')
def list():
    # The page token is the ID of the last book on the previous page.
    token = request.args.get('page_token', '')
    after_book_id = token if BOOK_ID.fullmatch(token) else None

    books = firestore.next_page(limit=PAGE_SIZE, after_book_id=after_book_id)

    # A full page means there might be more books after the last one.
    next_page_token = books[-1]['id'] if len(books) == PAGE_SIZE else None

    return render_template(
        'list.html', books=books, next_page_token=next_page_token)


@app.route('/books/<book_id>')
def view(book_id: str):
    book = find_book(book_id)
    if book is None:
        return text('Book not found.', 404)

    return render_template('view.html', book=book)


@app.route('/books/add', methods=['GET', 'POST'])
def add():
    if request.method == 'POST':
        data = request.form.to_dict(flat=True)

        # Store every book field, so that each book document has the same
        # shape.
        for field in firestore.TEXT_FIELDS:
            data.setdefault(field, '')

        # If an image was uploaded, update the data to point to the new image.
        image_url = upload_image_file(request.files.get('image'))

        if image_url:
            data['imageUrl'] = image_url

        book_id = firestore.create(data)

        return redirect(f'/books/{book_id}')

    return render_template('form.html', action='Add', book={})


@app.route('/books/<book_id>/edit', methods=['GET', 'POST'])
def edit(book_id: str):
    book = find_book(book_id)
    if book is None:
        return text('Book not found.', 404)

    if request.method == 'POST':
        data = request.form.to_dict(flat=True)

        # If an image was uploaded, update the data to point to the new image.
        image_url = upload_image_file(request.files.get('image'))

        if image_url:
            data['imageUrl'] = image_url

        # Fields missing from the form keep their stored values.
        firestore.update(book['id'], data)

        return redirect(f"/books/{book['id']}")

    return render_template('form.html', action='Edit', book=book)


@app.route('/books/<book_id>/delete')
def delete(book_id: str):
    book = find_book(book_id)
    if book is None:
        return text('Book not found.', 404)

    firestore.delete(book['id'])
    return redirect('/')


@app.route('/logs')
def logs():
    logging.info('Hey, you triggered a custom log entry. Good job!')
    flash(Markup('''You triggered a custom log entry. You can view it in the
        <a href="https://console.cloud.google.com/logs">Cloud Console</a>'''))
    return redirect('/')


@app.route('/errors')
def errors():
    raise Exception('This is an intentional exception.')


# Add an error handler that reports exceptions to Stackdriver Error
# Reporting. Note that this error handler is only used when debug
# is False
@app.errorhandler(500)
def server_error(e):
    client = error_reporting.Client()
    client.report_exception(
        http_context=error_reporting.build_flask_context(request))
    # The response leaves out the exception. Its text can include request
    # data, and the page is served as HTML. Error Reporting has the details.
    return 'An internal error occurred. See logs for full stacktrace.', 500


# This is only used when running locally. When running live, gunicorn runs
# the application.
if __name__ == '__main__':
    app.run(host='127.0.0.1', port=8080, debug=True)
