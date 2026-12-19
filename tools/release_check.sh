#!/usr/bin/env bash
# Is there something to release, and is it ready? Used by release.yml (on main)
# and release-check.yml (on pull requests into main), so a merge can never
# again finish green without publishing the code it carries.
#
#   tools/release_check.sh [ref]      # ref = the commit to check (default HEAD)
#
# `result=release` — pyproject's version has no v<version> tag yet and
#   CHANGELOG.md has its `## [<version>]` section (and no `## [Unreleased]` above it)
# `result=nothing` — the version is already released and no package code changed
#   since its tag (README / docs / CI / tests only)
# Exits 1 when package code (nexus/, pyproject.toml) changed since the released
# tag without a version bump, or the CHANGELOG isn't ready. Needs the tags
# fetched (actions/checkout: fetch-depth 0).
set -euo pipefail
REF="${1:-HEAD}"
cd "$(dirname "$0")/.."

out() { echo "$1=$2"; [ -n "${GITHUB_OUTPUT:-}" ] && echo "$1=$2" >> "$GITHUB_OUTPUT"; return 0; }
fail() { echo "::error::$1"; exit 1; }

VERSION=$(git show "$REF:pyproject.toml" | sed -n 's/^version *= *"\(.*\)"/\1/p' | head -1)
[ -n "$VERSION" ] || fail "No version in pyproject.toml."
TAG="v$VERSION"
out version "$VERSION"

if git rev-parse -q --verify "refs/tags/$TAG" >/dev/null; then
  CHANGED=$(git diff --name-only "$TAG" "$REF" -- nexus pyproject.toml || true)
  if [ -n "$CHANGED" ]; then
    echo "Package files changed since $TAG:"
    echo "$CHANGED" | sed 's/^/  /' | head -30
    fail "The package changed since $TAG, but pyproject.toml still says $VERSION, so nothing would be published. On dev run: python tools/release.py patch|minor|major — it bumps the version and dates CHANGELOG's [Unreleased] section — then merge again."
  fi
  echo "::notice::$TAG is already released and no package code changed since — nothing to publish."
  out result nothing
  exit 0
fi

CHANGELOG=$(git show "$REF:CHANGELOG.md")
FIRST=$(echo "$CHANGELOG" | grep -m1 -E '^## ' || true)
case "$FIRST" in "## [Unreleased]"*) fail "CHANGELOG.md still starts with '## [Unreleased]'. Run python tools/release.py — it renames it to '## [$VERSION] — <date>'." ;; esac
echo "$CHANGELOG" | grep -qE "^## \[$(printf '%s' "$VERSION" | sed 's/\./\\./g')\]" || fail "CHANGELOG.md has no '## [$VERSION]' section for the new version."
echo "::notice::Ready to release $VERSION."
out result release
