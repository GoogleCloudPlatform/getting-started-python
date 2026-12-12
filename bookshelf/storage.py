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

"""Keeps cover images in a private Cloud Storage bucket.

Only the app reads from the bucket. Browsers get a cover from the app, not
from Cloud Storage.
"""

import os
import re
import secrets

from google.api_core import exceptions
from google.cloud import storage

# The project that holds the bucket. When GOOGLE_CLOUD_PROJECT is not set,
# the client library finds the project from the environment.
PROJECT_ID = os.environ.get('GOOGLE_CLOUD_PROJECT')

# The largest cover the app accepts, in bytes.
MAX_BYTES = 2 * 1024 * 1024

# The image types the app accepts, and the extension stored for each.
EXTENSIONS = {
    'image/jpeg': 'jpg',
    'image/png': 'png',
    'image/gif': 'gif',
    'image/webp': 'webp',
}

# The names that upload_file() gives to objects.
_OBJECT_NAME = re.compile(r'[0-9a-f]{32}\.([a-z]+)')


class InvalidUpload(ValueError):
    """An upload that is not an acceptable cover image."""


def _detect_type(contents: bytes) -> str | None:
    """Returns the image type that the first bytes of a file identify."""
    if contents.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if contents.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if contents.startswith((b'GIF87a', b'GIF89a')):
        return 'image/gif'
    if contents[:4] == b'RIFF' and contents[8:12] == b'WEBP':
        return 'image/webp'
    return None


def _bucket() -> storage.Bucket:
    """Returns the bucket that holds the covers."""
    # [START bookshelf_cloud_storage_client]
    if PROJECT_ID:
        client = storage.Client(project=PROJECT_ID)
    else:
        # The client library finds the project from the environment.
        client = storage.Client()
    bucket_id = f'{client.project}_bucket'
    bucket = client.bucket(bucket_id)
    # [END bookshelf_cloud_storage_client]
    return bucket


def upload_file(contents: bytes) -> str:
    """Stores an image and returns the name of the new object.

    Args:
        contents: The bytes of the uploaded file.

    Raises:
        InvalidUpload: If the file is not an acceptable image.
    """
    if len(contents) > MAX_BYTES:
        raise InvalidUpload('Invalid image upload.')

    # Detect the type from the file's contents. The name and type sent by
    # the browser are chosen by the visitor and cannot be trusted.
    content_type = _detect_type(contents)
    if content_type is None:
        raise InvalidUpload('Invalid image upload.')

    # Choose the object name on the server so that an upload can never
    # overwrite another object in the bucket.
    object_name = f'{secrets.token_hex(16)}.{EXTENSIONS[content_type]}'

    blob = _bucket().blob(object_name)

    # The object stays private. The app sends it to the browser.
    blob.upload_from_string(contents, content_type=content_type)

    return object_name


def content_type(object_name: str) -> str | None:
    """Returns the content type of a stored cover.

    Returns None if the object name is not one that upload_file() creates.
    The extension was chosen from the image's detected type when the cover
    was stored, so it gives the type without a request to Cloud Storage.
    """
    match = _OBJECT_NAME.fullmatch(object_name)
    if not match:
        return None
    for image_type, extension in EXTENSIONS.items():
        if extension == match.group(1):
            return image_type
    return None


def read_file(object_name: str) -> bytes | None:
    """Returns the bytes of a stored cover.

    Returns None if the object is gone or the name is not one that
    upload_file() creates.
    """
    if content_type(object_name) is None:
        return None
    try:
        return _bucket().blob(object_name).download_as_bytes()
    except exceptions.NotFound:
        return None


def delete_file(object_name: str) -> None:
    """Deletes a stored cover.

    A name that upload_file() does not create is left alone. A book document
    that was changed outside the app to name some other object in the bucket
    cannot make the app delete that object.
    """
    if content_type(object_name) is None:
        return
    try:
        _bucket().blob(object_name).delete()
    except exceptions.NotFound:
        # The object is already gone.
        pass
