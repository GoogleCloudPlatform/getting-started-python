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

# Runs the test files named in CREDENTIAL_FREE_TESTS, and lists the other
# test files in the sample directories named in SAMPLES.
#
# Run it from the root of the repository:
#
#   SAMPLES="bookshelf" CREDENTIAL_FREE_TESTS="bookshelf/error_handler_test.py" \
#     PYTEST_VERSION=... .github/scripts/test-samples.sh

set -euo pipefail

read -r -a samples <<< "${SAMPLES:-}"
read -r -a tests <<< "${CREDENTIAL_FREE_TESTS:-}"
if [ "${#samples[@]}" -eq 0 ]; then
  echo "::error::SAMPLES is empty."
  exit 1
fi

# List the test files that this script does not run.
while read -r found; do
  listed=0
  for test in "${tests[@]}"; do
    if [ "$found" = "$test" ]; then
      listed=1
    fi
  done
  if [ "$listed" -eq 0 ]; then
    echo "::notice::Not run, not listed in CREDENTIAL_FREE_TESTS: $found"
  fi
done < <(find "${samples[@]}" -name "*_test.py" | sort)

work_dir="${RUNNER_TEMP:-$(mktemp -d)}"
ran=0
failed=0
for test in "${tests[@]}"; do
  if [ ! -f "$test" ]; then
    echo "::error::$test is listed in CREDENTIAL_FREE_TESTS but does not exist."
    failed=1
    continue
  fi
  dir="$(dirname "$test")"
  echo "::group::$test"
  # Each test file gets a new virtual environment with its sample's own
  # requirements, as a reader would install them.
  python -m venv --clear "$work_dir/venv"
  "$work_dir/venv/bin/pip" install --quiet -r "$dir/requirements.txt" "pytest==${PYTEST_VERSION}"
  if ! (cd "$dir" && PYTHONPATH=. "$work_dir/venv/bin/python" -m pytest -p no:cacheprovider "$(basename "$test")"); then
    failed=1
  fi
  echo "::endgroup::"
  ran=$((ran + 1))
done

echo "Test files run: $ran"
if [ "$ran" -eq 0 ]; then
  echo "::error::No test files ran."
  exit 1
fi
exit "$failed"
