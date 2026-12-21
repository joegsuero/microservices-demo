#!/bin/sh
# Prepares .wheels/: every dependency as a wheel, to build the image offline
# (machines whose containers can't reach PyPI, like the CI one).
#
#   scripts/wheels.sh [path-to-a-remote-framework-clone]
#   docker compose build --build-arg PIP_ARGS="--no-index --find-links /wheels"
#
# With network access it isn't needed: `docker compose build` installs from PyPI and GitHub.
set -eu
cd "$(dirname "$0")/.."
rm -rf .wheels && mkdir .wheels
if [ $# -ge 1 ]; then
    # The framework from a local clone, at the commit requirements.txt pins.
    pip wheel --no-deps -w .wheels "$1"
    grep -v '^remote-framework' requirements.txt > .wheels/requirements-without-framework.txt
    extras="$(sed -n 's/^remote-framework\[\([^]]*\)\].*/\1/p' requirements.txt)"
    echo "remote-framework[$extras]" >> .wheels/requirements-without-framework.txt
    pip wheel -w .wheels --find-links .wheels -r .wheels/requirements-without-framework.txt
else
    pip wheel -w .wheels -r requirements.txt
fi
