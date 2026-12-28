#!/bin/bash
# What the site is built from is locked: exact versions, each with its fingerprints. This is what moves it on.
#
#   bash scripts/renew-lock.sh           the newest version of everything the .in files allow
#   bash scripts/renew-lock.sh --keep    the same versions again, for after a line in an .in file changed
#
# On a branch, then read what changed and let the whole suite decide. A lock that is never renewed keeps old holes in,
# so GitHub does the same once a month and opens one pull request with it (.github/dependabot.yml).
# Needs pip-tools (pip install pip-tools), npm for the tools that make the style sheet, and docker for the image the site
# stands on. After tailwindcss moved, make the style sheet again (docs/CONTRIBUTING.md).
set -euo pipefail
cd "$(dirname "$0")/.."

newer=--upgrade
[ "${1:-}" = --keep ] && newer=
export CUSTOM_COMPILE_COMMAND="bash scripts/renew-lock.sh"
for list in requirements requirements-dev requirements-scan requirements-windows; do
    # shellcheck disable=SC2086
    pip-compile --quiet $newer --generate-hashes --strip-extras --allow-unsafe --no-emit-index-url \
        --output-file "$list.txt" "$list.in"
done

if [ -n "$newer" ] && command -v npm > /dev/null; then
    npm update --package-lock-only --ignore-scripts --no-fund --no-audit > /dev/null
fi
if [ -n "$newer" ] && command -v docker > /dev/null; then
    docker pull --quiet python:3.12-slim > /dev/null
    now=$(docker image inspect python:3.12-slim --format '{{index .RepoDigests 0}}')
    sed -E -i "s#^FROM python:3\.12-slim@sha256:[0-9a-f]{64}#FROM python:3.12-slim@${now#*@}#" Dockerfile docker/Dockerfile
fi
git diff --stat -- 'requirements*.txt' package-lock.json Dockerfile docker/Dockerfile
