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

"""Test configuration that must run before tests/conftest.py imports config."""

import binascii
import os

# config.py requires FLASK_SECRET_KEY and has no default. Use a random key for
# each test run unless the caller already provided one.
os.environ.setdefault(
    'FLASK_SECRET_KEY', binascii.hexlify(os.urandom(32)).decode('ascii'))
