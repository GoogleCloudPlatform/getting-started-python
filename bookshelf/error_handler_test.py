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

"""Tests for the 500 error handler.

These tests replace the Cloud Logging and Error Reporting clients, so they
run without Google Cloud credentials.
"""

from unittest import mock

import google.cloud.logging
import pytest
from werkzeug.test import Client


@pytest.fixture
def main_module():
    # main.py creates a Cloud Logging client when it is imported. Replace the
    # client class so that the import does not need credentials.
    with mock.patch.object(
            google.cloud.logging, 'Client', autospec=True, spec_set=True):
        import main
    return main


@pytest.fixture
def error_client(main_module):
    with mock.patch.object(
            main_module.error_reporting, 'Client', autospec=True,
            spec_set=True) as client_cls:
        yield client_cls.return_value


def test_server_error_omits_exception_text(main_module, error_client):
    markup = '<img src=x onerror=alert(1)>'

    with main_module.app.test_request_context('/'):
        body, status = main_module.server_error(Exception(markup))

    assert status == 500
    assert markup not in body
    assert 'An internal error occurred' in body


def test_server_error_reports_exception(main_module, error_client):
    with main_module.app.test_request_context('/books/example-book-id'):
        main_module.server_error(Exception('example failure'))

    error_client.report_exception.assert_called_once()
    http_context = error_client.report_exception.call_args.kwargs[
        'http_context']
    assert http_context.url == 'http://localhost/books/example-book-id'


def test_unhandled_exception_returns_fixed_message(main_module, error_client):
    # Flask's own test client reads werkzeug.__version__, which Werkzeug 3
    # no longer has. Werkzeug's client works with both.
    response = Client(main_module.app).get('/errors')

    assert response.status_code == 500
    body = response.get_data(as_text=True)
    assert body == 'An internal error occurred. See logs for full stacktrace.'
    assert 'intentional exception' not in body
    error_client.report_exception.assert_called_once()
