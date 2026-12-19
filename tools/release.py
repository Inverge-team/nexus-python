"""Prepare a release on dev — the one place a version is bumped.

    python tools/release.py minor      # 1.12.0 → 1.13.0  (new features)
    python tools/release.py patch      # 1.12.0 → 1.12.1  (fixes)
    python tools/release.py major      # 1.12.0 → 2.0.0   (breaking changes)
    python tools/release.py 1.13.0rc1  # an exact (PEP 440) version

Sets ``version`` in pyproject.toml and ``__version__`` in nexus/_version.py, and
renames CHANGELOG.md's ``## [Unreleased]`` section to ``## [<version>] — <today>``.
Then commit, push dev and merge dev → main: release.yml tests and publishes it.
Refuses without release notes under ``## [Unreleased]``.
"""

from __future__ import annotations

import datetime
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = ROOT / "pyproject.toml"
VERSION_PY = ROOT / "nexus" / "_version.py"
CHANGELOG = ROOT / "CHANGELOG.md"


def die(msg: str) -> None:
    sys.stderr.write(msg + "\n")
    sys.exit(1)


def main(argv: list) -> None:
    if len(argv) != 1:
        die("Usage: python tools/release.py patch|minor|major|<version>")
    pyproject = PYPROJECT.read_text(encoding="utf-8")
    m = re.search(r'^version\s*=\s*"(\d+)\.(\d+)\.(\d+)[^"]*"', pyproject, re.M)
    if not m:
        die("No x.y.z version in pyproject.toml.")
    major, minor, patch = (int(m.group(i)) for i in (1, 2, 3))
    bump = argv[0]
    nxt = {"major": "%d.0.0" % (major + 1), "minor": "%d.%d.0" % (major, minor + 1), "patch": "%d.%d.%d" % (major, minor, patch + 1)}.get(bump, bump)
    if not re.match(r"^\d+\.\d+\.\d+((a|b|rc)\d+|\.dev\d+)?$", nxt):
        die('Unknown bump "%s" — use patch, minor, major or a version.' % bump)
    current = re.search(r'^version\s*=\s*"([^"]+)"', pyproject, re.M).group(1)
    if nxt == current:
        die("pyproject.toml is already %s." % nxt)

    changelog = CHANGELOG.read_text(encoding="utf-8")
    if not re.search(r"^## \[Unreleased\]\s*$", changelog, re.M):
        die('CHANGELOG.md has no "## [Unreleased]" section. Write the release notes under one at the top first.')
    if re.search(r"^## \[%s\]" % re.escape(nxt), changelog, re.M):
        die('CHANGELOG.md already has a "## [%s]" section.' % nxt)
    version_py = VERSION_PY.read_text(encoding="utf-8")
    if not re.search(r'^__version__ = "[^"]*"', version_py, re.M):
        die("__version__ not found in nexus/_version.py.")

    PYPROJECT.write_text(re.sub(r'^version\s*=\s*"[^"]+"', 'version = "%s"' % nxt, pyproject, count=1, flags=re.M), encoding="utf-8")
    VERSION_PY.write_text(re.sub(r'^__version__ = "[^"]*"', '__version__ = "%s"' % nxt, version_py, count=1, flags=re.M), encoding="utf-8")
    today = datetime.date.today().isoformat()
    CHANGELOG.write_text(re.sub(r"^## \[Unreleased\]\s*$", "## [%s] — %s" % (nxt, today), changelog, count=1, flags=re.M), encoding="utf-8")
    print("%s → %s (pyproject.toml, nexus/_version.py, CHANGELOG.md)." % (current, nxt))
    print("Next: commit, push dev, merge dev → main — release.yml tests and publishes it.")


if __name__ == "__main__":
    main(sys.argv[1:])
