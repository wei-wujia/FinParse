#!/usr/bin/env bash
set -euo pipefail
FINPARSE_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$FINPARSE_ROOT"
python3 -c 'import platform; os=platform.freedesktop_os_release(); assert os.get("ID")=="debian" and os.get("VERSION_CODENAME")=="bookworm", "Use the configured Debian Bookworm dev container"'
test -r /usr/share/keyrings/debian-archive-keyring.gpg
# Scope this invocation to Debian; do not edit, disable verification, or import
# keys for unrelated preinstalled repositories such as Yarn.
FINPARSE_APT_OPTIONS=(
  -o "Dir::Etc::sourcelist=$FINPARSE_ROOT/.devcontainer/debian.sources"
  -o "Dir::Etc::sourceparts=-"
)
sudo apt-get "${FINPARSE_APT_OPTIONS[@]}" update
sudo apt-get "${FINPARSE_APT_OPTIONS[@]}" install --yes --no-install-recommends libgl1 libglib2.0-0
python3 -m venv .venv
.venv/bin/python -m pip install --disable-pip-version-check -r requirements-lock.txt
.venv/bin/python -B run_source.py --init-only
.venv/bin/python -B -m unittest tests.test_http_policy tests.test_explicit_entry
