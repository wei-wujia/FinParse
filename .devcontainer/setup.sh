#!/usr/bin/env bash
set -euo pipefail
sudo apt-get update
sudo apt-get install --yes --no-install-recommends libgl1 libglib2.0-0
python3 -m venv .venv
.venv/bin/python -m pip install --disable-pip-version-check -r requirements-lock.txt
.venv/bin/python -B run_source.py --init-only
.venv/bin/python -B -m unittest tests.test_http_policy tests.test_explicit_entry
