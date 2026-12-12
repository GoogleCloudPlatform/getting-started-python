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

"""Fixtures for the tests that run without Google Cloud credentials."""

import importlib
import sys

import pytest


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
def main_module(modules):
    return modules['main']


@pytest.fixture
def client(main_module):
    return main_module.app.test_client()
