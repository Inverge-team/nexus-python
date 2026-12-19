"""The version the SDK reports is the package's own — tools/release.py bumps both."""

import re
import unittest
from pathlib import Path

from nexus._version import __version__

ROOT = Path(__file__).resolve().parent.parent


class VersionTest(unittest.TestCase):
    def test_version_matches_pyproject(self):
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertEqual(__version__, re.search(r'^version\s*=\s*"([^"]+)"', pyproject, re.M).group(1))

    def test_newest_changelog_section_is_unreleased_or_this_version(self):
        first = next(l for l in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8").splitlines() if l.startswith("## "))
        self.assertTrue(first.startswith("## [Unreleased]") or first.startswith("## [%s]" % __version__), first)


if __name__ == "__main__":
    unittest.main()
