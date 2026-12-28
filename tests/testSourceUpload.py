#!/usr/bin/env python3
"""Test cases for the 'Upload to PPA' page (wizbin.source_upload).

Covers the pure logic of the page: _parseControlFields (the .changes
preview parser) and the Ubuntu/Debian series invariants shared with the
Build page.
"""

import os
import sys
import tempfile
import types
import unittest

_DIR_TESTS = os.path.dirname(os.path.realpath(__file__))
_DIR_APP = os.path.dirname(_DIR_TESTS)
sys.path.insert(0, _DIR_APP)
sys.path.insert(0, os.path.join(_DIR_APP, "lib"))

try:
  import wx  # noqa: F401
  _WX_STUB = not hasattr(wx, "__file__")

except ImportError:
  _WX_STUB = True

if _WX_STUB:
  # Idempotent stub: safe even if another test module already created it
  if "wx" not in sys.modules:
    class _Dummy:
      def __init__(self, *args, **kwargs): pass
      def __getattr__(self, name): return _Dummy()
      def __call__(self, *args, **kwargs): return _Dummy()

    _wx = types.ModuleType("wx")
    _wx.__version__ = "4.0.7"
    _wx.MAJOR_VERSION = 4
    _wx.MINOR_VERSION = 0
    _wx.RELEASE_VERSION = 7
    setattr(_wx, "__getattr__", lambda name: (_Dummy if not name.startswith("__") else None))
    sys.modules["wx"] = _wx

  def _submodule(name, **attrs):
    if name in sys.modules:
      return sys.modules[name]
    mod = types.ModuleType(name)
    setattr(mod, "__getattr__", lambda attr: (_Dummy if not attr.startswith("__") else None))
    for key, value in attrs.items():
      setattr(mod, key, value)
    sys.modules[name] = mod
    return mod

  _submodule("wx.lib")
  _submodule("wx.adv")
  _submodule("wx.richtext")
  _submodule("wx.svg")
  _submodule("wx.html2")
  _submodule("wx.lib.scrolledpanel",
      ScrolledPanel=_Dummy, SetupScrolling=lambda *a, **k: None)
  _submodule("wx.lib.newevent",
      NewCommandEvent=lambda *a, **k: (0, _Dummy), NewEvent=lambda *a, **k: (0, _Dummy))
  _submodule("wx.lib.mixins")
  _submodule("wx.lib.mixins.listctrl",
      ListCtrlAutoWidthMixin=_Dummy)

from dbr.config import DEFAULT_PPA_TARGET
from dbr.sourcebuild import DISTRIBUTION_CODENAMES
from wizbin.source_ppa import DEBIAN_RELEASES, PPA_GENERIC_SERIES, UBUNTU_SERIES
from wizbin.source_upload import (_parseChangelogHead, _parseControlFields,
    _prefillableDistribution, _updateControlVersion, _versionForDistribution)

CHANGES = """Format: 1.8
Source: toypkg
Binary: toypkg
Architecture: source
Version: 1.0~noble
Distribution: noble
Maintainer: Test User <test@example.com>
Changes:
 toypkg (1.0~noble) noble; urgency=medium
 .
   * Initial release.
Files:
 12345 300 devel toypkg_1.0~noble.tar.xz
Checksums-Sha256:
 abcdef 300 toypkg_1.0~noble.tar.xz

-----BEGIN PGP SIGNATURE-----

fake signature block
"""


def write_changes(tmp, text=CHANGES):
  path = os.path.join(tmp, "toypkg_1.0~noble_source.changes")
  with open(path, "w") as f:
    f.write(text)
  return path


class ParseControlFields(unittest.TestCase):
  def setUp(self):
    self._tmp = tempfile.mkdtemp(prefix="sourceupload_test_")

  def test_basic_fields(self):
    fields = _parseControlFields(write_changes(self._tmp))
    self.assertEqual(fields["Source"], "toypkg")
    self.assertEqual(fields["Version"], "1.0~noble")
    self.assertEqual(fields["Distribution"], "noble")
    self.assertEqual(fields["Architecture"], "source")

  def test_files_become_list(self):
    fields = _parseControlFields(write_changes(self._tmp))
    self.assertIsInstance(fields["Files"], list)
    self.assertEqual(len(fields["Files"]), 1)
    self.assertTrue(fields["Files"][0].endswith("toypkg_1.0~noble.tar.xz"))

  def test_stops_at_first_blank_line(self):
    # The signature block after the first paragraph is ignored
    fields = _parseControlFields(write_changes(self._tmp))
    self.assertNotIn("-----BEGIN PGP SIGNATURE-----", str(fields))
    self.assertNotIn("fake signature block", str(fields))

  def test_multiple_continuations(self):
    text = ("Files:\n aaa 1 devel a.tar.xz\n bbb 2 devel b.tar.xz\n"
        "Checksums-Sha256:\n ccc 1 a.tar.xz\n ddd 2 b.tar.xz\n")
    fields = _parseControlFields(write_changes(self._tmp, text))
    self.assertEqual(len(fields["Files"]), 2)
    self.assertEqual(len(fields["Checksums-Sha256"]), 2)

  def test_value_with_inline_continuation(self):
    # A field whose value starts on the header line, then continues
    text = "Changes: first line\n continued change\n"
    fields = _parseControlFields(write_changes(self._tmp, text))
    self.assertIsInstance(fields["Changes"], list)
    self.assertEqual(fields["Changes"][0], "first line")
    self.assertEqual(fields["Changes"][1], "continued change")

  def test_signed_changes_preamble(self):
    # debsign writes a clearsigned preamble; its blank separator line
    # must not end the metadata paragraph
    text = ("-----BEGIN PGP SIGNED MESSAGE-----\nHash: SHA512\n\n"
        "Format: 1.8\nSource: toypkg\nVersion: 1.0~noble\n"
        "Distribution: noble\nFiles:\n"
        " 123 300 devel toypkg_1.0~noble.tar.xz\n\n"
        "-----BEGIN PGP SIGNATURE-----\njunk\n")
    fields = _parseControlFields(write_changes(self._tmp, text))
    self.assertEqual(fields["Source"], "toypkg")
    self.assertEqual(fields["Version"], "1.0~noble")
    self.assertEqual(fields["Distribution"], "noble")
    self.assertIsInstance(fields["Files"], list)
    self.assertNotIn("Hash", fields)
    self.assertNotIn("-----BEGIN PGP SIGNATURE-----", str(fields))

  def test_missing_file_returns_empty(self):
    self.assertEqual(_parseControlFields(os.path.join(self._tmp, "no.changes")), {})

  def test_multi_paragraph_dsc(self):
    text = ("Format: 3.0 (native)\nSource: toypkg\nVersion: 1.0\n\n"
        "Files:\n aaa 1 devel toypkg.tar.xz\n")
    fields = _parseControlFields(write_changes(self._tmp, text))
    self.assertEqual(fields["Source"], "toypkg")
    self.assertNotIn("Files", fields)


class PPAConfig(unittest.TestCase):
  def test_default_ppa_target_format(self):
    self.assertRegex(DEFAULT_PPA_TARGET, r"^ppa:[a-z0-9][a-z0-9-]+/[a-z0-9][a-z0-9+-]*$")


class SeriesInvariants(unittest.TestCase):
  def test_generic_series_are_ubuntu(self):
    for series in PPA_GENERIC_SERIES:
      self.assertIn(series, UBUNTU_SERIES)

  def test_ubuntu_series_are_strippable_codenames(self):
    # A version sealed '~<series>' must be stripped back to its base when
    # the package is reused as a build base
    for series in UBUNTU_SERIES:
      self.assertIn(series, DISTRIBUTION_CODENAMES, series)

  def test_debian_releases_are_strippable_codenames(self):
    for series in DEBIAN_RELEASES:
      self.assertIn(series, DISTRIBUTION_CODENAMES, series)

  def test_generic_series_distinct(self):
    self.assertNotIn("unstable", UBUNTU_SERIES)
    for series in ("noble", "jammy"):
      self.assertNotIn(series, PPA_GENERIC_SERIES)


CHANGELOG = """debreate (2.0.1) noble; urgency=medium

  * New release.

 -- Esteban Manuel Navas Martin <algodelinux@gmail.com>  Sat, 12 Dec 2026 10:00:00 +0100

debreate (2.0) noble; urgency=medium

  * Old entry.
"""


class ParseChangelogHead(unittest.TestCase):
  """The 'Generate Changes File' dialog prefills from debian/changelog."""

  def setUp(self):
    self._tmp = tempfile.mkdtemp(prefix="sourceupload_cl_test_")

  def _write(self, text):
    path = os.path.join(self._tmp, "changelog")
    with open(path, "w") as f:
      f.write(text)
    return path

  def test_top_entry_parsed(self):
    version, distribution, message = _parseChangelogHead(self._write(CHANGELOG))
    self.assertEqual(version, "2.0.1")
    self.assertEqual(distribution, "noble")
    self.assertEqual(message, "* New release.")

  def test_epoch_and_suffix_versions(self):
    head = "pkg (1:2.0~noble1) jammy; urgency=low\n\n  * Fix.\n\n -- X <x@y>  Mon, 1 Jan 2026 00:00:00 +0100\n"
    version, distribution, message = _parseChangelogHead(self._write(head))
    self.assertEqual(version, "1:2.0~noble1")
    self.assertEqual(distribution, "jammy")
    self.assertEqual(message, "* Fix.")

  def test_multi_line_message(self):
    head = "pkg (0.8) unstable; urgency=high\n\n  * First.\n  * Second.\n\n -- X <x@y>  Mon, 1 Jan 2026 00:00:00 +0100\n"
    version, _, message = _parseChangelogHead(self._write(head))
    self.assertEqual(version, "0.8")
    self.assertEqual(message, "* First.\n* Second.")

  def test_comments_before_entry(self):
    head = "# comment\n\npkg (1.0) trixie; urgency=medium\n\n  * Msg.\n\n -- X <x@y>  Mon, 1 Jan 2026 00:00:00 +0100\n"
    version, distribution, _ = _parseChangelogHead(self._write(head))
    self.assertEqual(version, "1.0")
    self.assertEqual(distribution, "trixie")

  def test_no_entry_returns_none(self):
    self.assertIsNone(_parseChangelogHead(self._write("random text\nno changelog here\n")))

  def test_missing_file_returns_none(self):
    self.assertIsNone(_parseChangelogHead(os.path.join(self._tmp, "missing")))

class PrefillableDistribution(unittest.TestCase):
  """Only a concrete Ubuntu series is prefilled in the changes dialog.

  A generic series ('ubuntu', 'devel') or a Debian release would seal a
  .changes that the PPA upload rejects ('The target series is not
  concrete enough' / 'dput only accepts Ubuntu series').
  """

  def test_concrete_ubuntu_series_prefilled(self):
    for series in ("noble", "jammy", "focal"):
      self.assertEqual(_prefillableDistribution(series), series)

  def test_generic_series_not_prefilled(self):
    for series in PPA_GENERIC_SERIES:
      self.assertIsNone(_prefillableDistribution(series))

  def test_debian_releases_not_prefilled(self):
    for release in DEBIAN_RELEASES:
      self.assertIsNone(_prefillableDistribution(release))

  def test_unknown_and_empty_not_prefilled(self):
    self.assertIsNone(_prefillableDistribution("UNRELEASED"))
    self.assertIsNone(_prefillableDistribution("custom"))
    self.assertIsNone(_prefillableDistribution(""))

class VersionForDistribution(unittest.TestCase):
  """The dialog seals the version for the selected target series.

  A '~codename' suffix pointing at another series (with or without
  revision) is replaced by the new one; a suffix that is not a known
  codename is preserved. Only concrete Ubuntu series add a suffix.
  """

  def test_appends_missing_suffix(self):
    self.assertEqual(_versionForDistribution("2.0.1", "noble"), "2.0.1~noble")
    self.assertEqual(_versionForDistribution("1:2.0", "jammy"), "1:2.0~jammy")

  def test_other_series_suffix_replaced(self):
    self.assertEqual(_versionForDistribution("2.0.1~noble", "jammy"), "2.0.1~jammy")
    self.assertEqual(_versionForDistribution("2.0.1~noble1", "jammy"), "2.0.1~jammy")

  def test_switching_back_forth_does_not_pile_up(self):
    version = _versionForDistribution("2.0.1", "noble")
    version = _versionForDistribution(version, "jammy")
    version = _versionForDistribution(version, "noble")
    self.assertEqual(version, "2.0.1~noble")

  def test_only_concrete_ubuntu_series_add_suffix(self):
    self.assertEqual(_versionForDistribution("2.0.1", "unstable"), "2.0.1")
    self.assertEqual(_versionForDistribution("2.0.1", "ubuntu"), "2.0.1")
    self.assertEqual(_versionForDistribution("2.0.1~noble1", "unstable"), "2.0.1")

  def test_non_codename_suffix_still_gets_series(self):
    self.assertEqual(_versionForDistribution("2.0.1~beta1", "noble"), "2.0.1~beta1~noble")

  def test_empty_version(self):
    self.assertEqual(_versionForDistribution("", "noble"), "")

class UpdateControlVersion(unittest.TestCase):
  """The dialog version is applied to the control-style files that carry one."""

  def setUp(self):
    self._tmp = tempfile.mkdtemp(prefix="sourceupload_ctrl_test_")

  def _write(self, text):
    path = os.path.join(self._tmp, "control")
    with open(path, "w") as f:
      f.write(text)
    return path

  def test_updates_stale_version(self):
    path = self._write("Source: toypkg\nSection: utils\nVersion: 1.0\n")
    self.assertEqual(_updateControlVersion(path, "2.0~noble"), "1.0")
    with open(path) as f:
      self.assertIn("Version: 2.0~noble", f.read().splitlines())

  def test_same_version_untouched(self):
    path = self._write("Source: toypkg\nVersion: 1.0\n")
    self.assertIsNone(_updateControlVersion(path, "1.0"))
    with open(path) as f:
      self.assertIn("Version: 1.0", f.read().splitlines())

  def test_no_version_field_untouched(self):
    path = self._write("Source: toypkg\nSection: utils\n")
    self.assertIsNone(_updateControlVersion(path, "2.0"))
    with open(path) as f:
      self.assertNotIn("Version:", f.read())

  def test_missing_file(self):
    self.assertIsNone(_updateControlVersion(os.path.join(self._tmp, "missing"), "1.0"))

def init():
  """Entry point for build.py's own test harness (libdbr.unittest.runTest).

  Runs the unittest suite and returns 0 on success, 1 on failure.
  """
  loader = unittest.TestLoader()
  suite = loader.loadTestsFromModule(sys.modules[__name__])
  runner = unittest.TextTestRunner(verbosity=1)
  result = runner.run(suite)
  return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
  unittest.main(verbosity=2)
