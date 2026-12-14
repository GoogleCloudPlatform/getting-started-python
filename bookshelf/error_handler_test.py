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

These tests run without Google Cloud credentials.
"""

import importlib
import json

import pytest

REPORTED_ERROR_EVENT = (
    'type.googleapis.com/google.devtools.clouderrorreporting.v1beta1.'
    'ReportedErrorEvent')


def log_entries(capsys):
    """Returns the JSON objects among the lines written to stderr."""
    lines = capsys.readouterr().err.splitlines()
    return [json.loads(line) for line in lines if line.startswith('{')]


def test_server_error_omits_exception_text(main_module):
    markup = '<img src=x onerror=alert(1)>'

    with main_module.app.test_request_context('/'):
        body, status = main_module.server_error(Exception(markup))

    assert status == 500
    assert markup not in body
    assert 'An internal error occurred' in body


def test_server_error_reports_exception(main_module, capsys):
    with main_module.app.test_request_context('/books/example-book-id'):
        main_module.server_error(Exception('example failure'))

    entry, = log_entries(capsys)
    assert entry['severity'] == 'ERROR'
    assert entry['@type'] == REPORTED_ERROR_EVENT
    assert 'Exception: example failure' in entry['message']
    assert entry['context']['httpRequest'] == {
        'method': 'GET',
        'url': 'http://localhost/books/example-book-id',
    }


def test_unhandled_exception_returns_fixed_message(client, capsys):
    response = client.get('/errors')

    assert response.status_code == 500
    body = response.get_data(as_text=True)
    assert body == 'An internal error occurred. See logs for full stacktrace.'
    assert 'intentional exception' not in body
    assert 'Traceback' not in body

    entry, = log_entries(capsys)
    assert entry['severity'] == 'ERROR'
    assert entry['@type'] == REPORTED_ERROR_EVENT
    assert entry['message'].startswith('Traceback (most recent call last):')
    assert 'Exception: This is an intentional exception.' in entry['message']
    assert entry['context']['httpRequest']['url'] == 'http://localhost/errors'


def test_unhandled_exception_is_logged_once(client, capsys, caplog):
    response = client.get('/errors')

    assert response.status_code == 500
    # The error report is the only thing written. A second, plain text log
    # of the same exception would count as a second error.
    assert len(log_entries(capsys)) == 1
    assert caplog.records == []


def test_expected_responses_are_not_reported(client, capsys):
    assert client.get('/books/not-an-id').status_code == 404
    assert client.get('/no-such-page').status_code == 404
    assert client.post('/logs').status_code == 405

    assert log_entries(capsys) == []


def check_errors_route_returns_the_fixed_message(app, capsys):
    response = app.test_client().get('/errors')

    assert response.status_code == 500
    body = response.get_data(as_text=True)
    assert body == 'An internal error occurred. See logs for full stacktrace.'

    # The exception is still reported.
    entry, = log_entries(capsys)
    assert entry['@type'] == REPORTED_ERROR_EVENT
    assert 'Exception: This is an intentional exception.' in entry['message']


@pytest.mark.parametrize('mode', ['debug', 'testing'])
def test_debug_and_testing_modes_keep_the_fixed_message(
        main_module, capsys, mode):
    # In these modes Flask passes an unhandled exception on, to a debugger
    # that shows it, unless the app turns that off.
    setattr(main_module.app, mode, True)

    check_errors_route_returns_the_fixed_message(main_module.app, capsys)


def test_flask_debug_variable_keeps_the_fixed_message(
        main_module, monkeypatch, capsys):
    monkeypatch.setenv('FLASK_DEBUG', '1')
    importlib.reload(main_module)
    assert main_module.app.debug

    check_errors_route_returns_the_fixed_message(main_module.app, capsys)
