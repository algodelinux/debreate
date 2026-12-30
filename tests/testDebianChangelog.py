"""Regression tests for generated Debian changelog entries."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

_DIR_TESTS = os.path.dirname(os.path.realpath(__file__))
_DIR_APP = os.path.dirname(_DIR_TESTS)
sys.path.insert(0, os.path.join(_DIR_APP, "lib"))

from libdbr.misc import formatDebianChanges


_INFO = {
    "package": "debreate",
    "version": "2.12",
    "dist": "jammy",
    "urgency": "low",
    "author": "Esteban Manuel Navas Martín",
    "email": "esteban@algodelinux.com",
    }
_DATE = "Wed, 30 Dec 2026 12:11:38 +0000"
_TRAILER = " -- {} <{}>  {}".format(_INFO["author"], _INFO["email"], _DATE)


def _formatChangelog():
  with mock.patch("libdbr.misc.dateinfo.getDebianizedDate", return_value=_DATE):
    return formatDebianChanges("- Fix: preserve the complete trailer", _INFO)


class TestDebianChangelog(unittest.TestCase):
  def test_long_trailer_stays_on_one_line(self):
    lines = _formatChangelog().splitlines()

    self.assertEqual(lines[-1], _TRAILER)
    self.assertEqual(sum(line.startswith(" -- ") for line in lines), 1)

  @unittest.skipUnless(shutil.which("dpkg-parsechangelog"), "requires dpkg-parsechangelog")
  def test_dpkg_parses_generated_changelog(self):
    with tempfile.TemporaryDirectory(prefix="debreate-changelog-test-") as temp_dir:
      changelog = os.path.join(temp_dir, "changelog")
      with open(changelog, "w", encoding="utf-8") as output:
        output.write(_formatChangelog())
      result = subprocess.run(["dpkg-parsechangelog", "-l", changelog],
          capture_output=True, text=True)

    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertIn("Source: debreate", result.stdout)
    self.assertIn("Version: 2.12", result.stdout)
    self.assertIn("Distribution: jammy", result.stdout)
    self.assertIn("Maintainer: Esteban Manuel Navas Martín <esteban@algodelinux.com>", result.stdout)


def init():
  """Run this module with Debreate's test harness."""
  loader = unittest.TestLoader()
  suite = loader.loadTestsFromModule(sys.modules[__name__])
  runner = unittest.TextTestRunner(verbosity=1)
  result = runner.run(suite)
  return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
  unittest.main(verbosity=2)
