#!/usr/bin/env bash
# Create a local virtualenv and install this package, including pytest.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install -U pip
python -m pip install -e ".[dev]"
echo "Ready. Activate with: source .venv/bin/activate"
echo "Keys stay in the environment. Do not write them into the repo."
