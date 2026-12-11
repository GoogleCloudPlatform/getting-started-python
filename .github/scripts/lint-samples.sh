#!/usr/bin/env bash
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

# Runs flake8 on the sample directories named in SAMPLES.
#
# Run it from the root of the repository:
#
#   SAMPLES="bookshelf" FLAKE8_VERSION=... FLAKE8_IMPORT_ORDER_VERSION=... \
#     .github/scripts/lint-samples.sh

set -euo pipefail

read -r -a samples <<< "${SAMPLES:-}"
if [ "${#samples[@]}" -eq 0 ]; then
  echo "::error::SAMPLES is empty."
  exit 1
fi

for sample in "${samples[@]}"; do
  if [ ! -d "$sample" ]; then
    echo "::error::$sample is listed in SAMPLES but is not a directory."
    exit 1
  fi
done

python -m pip install --quiet \
  "flake8==${FLAKE8_VERSION}" \
  "flake8-import-order==${FLAKE8_IMPORT_ORDER_VERSION}"

# The same flake8 options as the lint session in noxfile.py.
flake8 --exclude=env,.nox,._config.py,.tox --import-order-style=google "${samples[@]}"
