"""Tests for release version consistency and publication safeguards."""

import os
import re
import sys
import unittest


_DIR_TESTS = os.path.dirname(os.path.realpath(__file__))
_DIR_APP = os.path.dirname(_DIR_TESTS)
sys.path.insert(0, os.path.join(_DIR_APP, "lib"))

from libdebreate import appinfo


def readFile(*parts):
  with open(os.path.join(_DIR_APP, *parts), "r", encoding="utf-8") as source:
    return source.read()


class TestReleaseVersion(unittest.TestCase):
  def setUp(self):
    config = readFile("build.conf")
    match = re.search(r"^version\s*=\s*(\S+)\s*$", config, flags=re.MULTILINE)
    assert match is not None
    self.version = match.group(1)

  def test_version_is_consistent_across_release_files(self):
    numeric_version = self.version.split("-", 1)[0]
    expected_tuple = tuple(int(part) for part in numeric_version.split("."))
    self.assertEqual(appinfo.getVersion(), expected_tuple)
    self.assertEqual(appinfo.getVersionString(), numeric_version)

    doxyfile = readFile("docs", "Doxyfile")
    project_number = re.search(r"^PROJECT_NUMBER\s*=\s*(\S+)", doxyfile,
        flags=re.MULTILINE)
    assert project_number is not None
    self.assertEqual(project_number.group(1), self.version)

    docs_changelog = readFile("docs", "changelog.txt")
    self.assertEqual(docs_changelog.splitlines()[0], self.version)

    debian_changelog = readFile("debian", "changelog")
    self.assertEqual(debian_changelog.splitlines()[0],
        "debreate ({}) unstable; urgency=medium".format(self.version))

    changelog = readFile("CHANGELOG.md")
    self.assertIn("## [{}] - ".format(self.version), changelog)

    template = readFile("locale", "debreate.pot")
    self.assertIn("Project-Id-Version: Debreate {}\\n".format(self.version), template)

  def test_debian_packaging_preserves_both_changelogs(self):
    rules = readFile("debian", "rules")
    self.assertIn("override_dh_installchangelogs:", rules)
    self.assertIn("debreate-changelog.txt", rules)

  def test_build_helper_uses_an_isolated_unsigned_build(self):
    script = readFile("scripts", "release-build.sh")
    self.assertIn('git -C "$ROOT" archive "$COMMIT"', script)
    self.assertIn("debuild -S -us -uc", script)
    self.assertIn("debuild -b -us -uc", script)
    self.assertIn("python3 build.py -t test", script)

  def test_upload_helper_cannot_publish_without_explicit_confirmation(self):
    script = readFile("scripts", "release-upload.sh")
    dry_run = script.index('if [[ "${DEBREATE_DRY_RUN:-0}" == "1" ]]')
    confirmation = script.index('if [[ "${DEBREATE_CONFIRM_UPLOAD:-}" != "YES" ]]')
    signing = script.index("debsign -k")
    upload = script.index('dput "$PPA"')
    self.assertLess(dry_run, signing)
    self.assertLess(dry_run, upload)
    self.assertLess(confirmation, signing)
    self.assertLess(confirmation, upload)

    ignore = readFile(".gitignore")
    self.assertIn("construye-deb-*.sh", ignore)
    self.assertIn("sube-ppa-*.sh", ignore)


def init():
  """Run this module with Debreate's test harness."""
  loader = unittest.TestLoader()
  suite = loader.loadTestsFromModule(sys.modules[__name__])
  runner = unittest.TextTestRunner(verbosity=1)
  result = runner.run(suite)
  return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
  unittest.main(verbosity=2)
