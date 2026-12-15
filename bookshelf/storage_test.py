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

"""Tests for storage.py.

These tests run without Google Cloud credentials. The fixtures in conftest.py
replace the Cloud Storage client.
"""

import importlib
import re
from unittest import mock

import pytest

# The project that the Cloud Storage client in conftest.py reports when the
# app does not name one.
PROJECT_ID = 'example-project-id'

PNG = b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR'
COVER_NAME = '0123456789abcdef0123456789abcdef.png'

# Names that upload_file() does not create.
OTHER_NAMES = [
    'bookshelf-check.txt',
    '0123456789abcdef0123456789abcdef.txt',
    '0123456789ABCDEF0123456789ABCDEF.png',
    '0123456789abcdef0123456789abcdef.png\n',
    'covers/0123456789abcdef0123456789abcdef.png',
    '0123456789abcdef.png',
    '',
]


@pytest.fixture
def covers_module(modules, covers):
    return modules['storage']


def test_upload_file_stores_a_private_object_in_the_project_bucket(
        covers_module, covers, storage_client_cls):
    object_name = covers_module.upload_file(PNG)

    assert re.fullmatch(r'[0-9a-f]{32}\.png', object_name)
    # With no project argument, the client finds the project, and the bucket
    # is named after it.
    storage_client_cls.assert_called_once_with()
    client = storage_client_cls.return_value
    client.bucket.assert_called_once_with(f'{PROJECT_ID}_bucket')
    covers.bucket.blob.assert_called_once_with(object_name)
    assert covers.objects == {object_name: (PNG, 'image/png')}
    blob, = covers.blobs
    blob.make_public.assert_not_called()


def test_project_setting_is_passed_to_the_client(
        covers_module, covers, storage_client_cls, monkeypatch):
    monkeypatch.setenv('GOOGLE_CLOUD_PROJECT', 'configured-project-id')
    importlib.reload(covers_module)
    covers.objects[COVER_NAME] = (PNG, 'image/png')

    covers_module.upload_file(PNG)
    covers_module.read_file(COVER_NAME)
    covers_module.delete_file(COVER_NAME)

    assert storage_client_cls.call_args_list == [
        mock.call(project='configured-project-id')] * 3
    client = storage_client_cls.return_value
    assert client.bucket.call_args_list == [
        mock.call('configured-project-id_bucket')] * 3


def test_empty_project_setting_is_not_passed_to_the_client(
        covers_module, covers, storage_client_cls, monkeypatch):
    monkeypatch.setenv('GOOGLE_CLOUD_PROJECT', '')
    importlib.reload(covers_module)

    covers_module.upload_file(PNG)

    storage_client_cls.assert_called_once_with()
    client = storage_client_cls.return_value
    client.bucket.assert_called_once_with(f'{PROJECT_ID}_bucket')


def test_upload_file_gives_each_object_a_new_name(covers_module, covers):
    names = {covers_module.upload_file(PNG) for _ in range(5)}

    assert len(names) == 5
    assert set(covers.objects) == names


@pytest.mark.parametrize('contents, object_type, extension', [
    pytest.param(
        b'\xff\xd8\xff\xe0\x00\x10JFIF\x00', 'image/jpeg', 'jpg', id='jpeg'),
    pytest.param(PNG, 'image/png', 'png', id='png'),
    pytest.param(b'GIF87a\x01\x00\x01\x00', 'image/gif', 'gif', id='gif87a'),
    pytest.param(b'GIF89a\x01\x00\x01\x00', 'image/gif', 'gif', id='gif89a'),
    pytest.param(
        b'RIFF\x1a\x00\x00\x00WEBPVP8 ', 'image/webp', 'webp', id='webp'),
])
def test_upload_file_detects_the_type_from_the_contents(
        covers_module, covers, contents, object_type, extension):
    object_name = covers_module.upload_file(contents)

    assert object_name.endswith(f'.{extension}')
    assert covers.objects[object_name] == (contents, object_type)
    assert covers_module.content_type(object_name) == object_type


@pytest.mark.parametrize('contents', [
    pytest.param(b'', id='empty'),
    pytest.param(b'not an image', id='text'),
    pytest.param(
        b'<html><body><script>alert(1)</script></body></html>', id='html'),
    pytest.param(b'<svg xmlns="http://www.w3.org/2000/svg"></svg>', id='svg'),
    pytest.param(b'RIFF\x24\x00\x00\x00WAVEfmt ', id='wav'),
    pytest.param(b'GIF88a\x01\x00\x01\x00', id='gif88a'),
    pytest.param(PNG + b'\0' * (2 * 1024 * 1024), id='oversized'),
])
def test_upload_file_rejects_other_contents(
        covers_module, covers, storage_client_cls, contents):
    with pytest.raises(covers_module.InvalidUpload) as raised:
        covers_module.upload_file(contents)

    assert str(raised.value) == 'Invalid image upload.'
    storage_client_cls.assert_not_called()
    assert covers.objects == {}


def test_read_file_returns_the_contents(covers_module, covers):
    covers.objects[COVER_NAME] = (PNG, 'image/png')

    assert covers_module.read_file(COVER_NAME) == PNG
    covers.bucket.blob.assert_called_once_with(COVER_NAME)


def test_read_file_returns_none_when_the_object_is_gone(covers_module):
    assert covers_module.read_file(COVER_NAME) is None


def test_delete_file_deletes_the_object(covers_module, covers):
    covers.objects[COVER_NAME] = (PNG, 'image/png')

    covers_module.delete_file(COVER_NAME)

    assert covers.objects == {}
    covers.bucket.blob.assert_called_once_with(COVER_NAME)


def test_delete_file_accepts_an_object_that_is_already_gone(
        covers_module, covers):
    covers_module.delete_file(COVER_NAME)

    blob, = covers.blobs
    blob.delete.assert_called_once_with()


@pytest.mark.parametrize('object_name', OTHER_NAMES)
def test_only_names_that_upload_file_creates_are_read_or_deleted(
        covers_module, covers, storage_client_cls, object_name):
    covers.objects[object_name] = (b'not a cover', 'text/plain')

    assert covers_module.content_type(object_name) is None
    assert covers_module.read_file(object_name) is None
    covers_module.delete_file(object_name)

    storage_client_cls.assert_not_called()
    assert covers.objects == {object_name: (b'not a cover', 'text/plain')}
