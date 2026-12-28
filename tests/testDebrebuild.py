#!/usr/bin/env python3
"""Test cases for rebuilding a source package from a binary (dbr.debrebuild).

Covers _splitMaintainer, _readShippedChangelog, readDebInfo,
writeProjectFile (the .dbp project format) and prepareSourceFromDeb end to
end, using a synthetic binary package built with dpkg-deb. Includes the
regression case of a shipped changelog that begins with blank lines.
"""

import gzip
import os
import shutil
import subprocess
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

import dbr.debrebuild as debrebuild
from dbr.debrebuild import (_readShippedChangelog, _splitMaintainer,
    prepareSourceFromDeb, readDebInfo, writeProjectFile)

CHANGELOG = (
    "toypkg (1.0) noble; urgency=medium\n"
    "\n"
    "  * Initial release.\n"
    "\n"
    " -- Test User <test@example.com>  Thu, 10 Dec 2026 12:00:00 +0100\n")


def make_deb(path, name="toypkg", version="1.0", blank_changelog=False,
    with_postinst=True, with_copyright=True, with_exec=True):
  """Builds a real .deb with dpkg-deb; returns its path."""
  staging = tempfile.mkdtemp(prefix="debrebuild_test_pkg_")

  os.makedirs(os.path.join(staging, "DEBIAN"))
  os.makedirs(os.path.join(staging, "usr", "bin"))
  os.makedirs(os.path.join(staging, "usr", "share", "doc", name))

  with open(os.path.join(staging, "DEBIAN", "control"), "w") as f:
    f.write("Package: {}\n".format(name))
    f.write("Version: {}\n".format(version))
    f.write("Section: utils\n")
    f.write("Priority: optional\n")
    f.write("Architecture: all\n")
    f.write("Maintainer: Test User <test@example.com>\n")
    f.write("Depends: python3\n")
    f.write("Description: Toy package for tests\n A longer description line.\n")

  if with_postinst:
    with open(os.path.join(staging, "DEBIAN", "postinst"), "w") as f:
      f.write("#!/bin/sh\nexit 0\n")
    os.chmod(os.path.join(staging, "DEBIAN", "postinst"), 0o755)

  changelog_text = ("\n" + CHANGELOG) if blank_changelog else CHANGELOG
  with gzip.open(os.path.join(staging, "usr", "share", "doc", name,
      "changelog.Debian.gz"), "wt") as f:
    f.write(changelog_text)

  if with_copyright:
    with open(os.path.join(staging, "usr", "share", "doc", name, "copyright"), "w") as f:
      f.write("Format: fake\nCopyright: test\n")

  if with_exec:
    script = os.path.join(staging, "usr", "bin", "toyscript")
    with open(script, "w") as f:
      f.write("#!/bin/sh\necho toy\n")
    os.chmod(script, 0o755)

  subprocess.run(("dpkg-deb", "--root-owner-group", "-b", staging, path),
      check=True, stdout=subprocess.DEVNULL)

  import shutil
  shutil.rmtree(staging)
  return path


class SplitMaintainer(unittest.TestCase):
  def test_name_and_email(self):
    self.assertEqual(_splitMaintainer("Test User <t@example.com>"), ("Test User", "t@example.com"))

  def test_bare_email(self):
    name, email = _splitMaintainer("<t@example.com>")
    self.assertEqual(email, "t@example.com")

  def test_garbage_falls_back(self):
    name, email = _splitMaintainer("")
    self.assertEqual(email, "unknown@example.com")


class ReadShippedChangelog(unittest.TestCase):
  def test_gz_and_plain(self):
    tmp = tempfile.mkdtemp(prefix="debrebuild_changelog_")
    doc = os.path.join(tmp, "usr", "share", "doc", "p")
    os.makedirs(doc)
    with gzip.open(os.path.join(doc, "changelog.gz"), "wt") as f:
      f.write("gz changelog")
    self.assertIn("gz changelog", _readShippedChangelog(tmp, "p"))

    os.remove(os.path.join(doc, "changelog.gz"))
    with open(os.path.join(doc, "changelog.Debian"), "w") as f:
      f.write("plain changelog")
    self.assertIn("plain changelog", _readShippedChangelog(tmp, "p"))

  def test_missing_returns_none(self):
    tmp = tempfile.mkdtemp(prefix="debrebuild_changelog_")
    self.assertIsNone(_readShippedChangelog(tmp, "p"))


@unittest.skipUnless(shutil.which("dpkg-deb"), "requires dpkg-deb")
class ReadDebInfo(unittest.TestCase):
  def test_reads_fields(self):
    tmp = tempfile.mkdtemp(prefix="debrebuild_info_")
    deb = make_deb(os.path.join(tmp, "toypkg_1.0_all.deb"))
    fields = readDebInfo(deb)
    self.assertEqual(fields["Package"], "toypkg")
    self.assertEqual(fields["Version"], "1.0")

  def test_missing_deb_raises(self):
    self.assertRaises(RuntimeError, readDebInfo, "/nonexistent/toypkg.deb")


class WriteProjectFile(unittest.TestCase):
  def setUp(self):
    self._tmp = tempfile.mkdtemp(prefix="debrebuild_dbp_")
    # Keep the .dbp inside the test directory
    self._orig = debrebuild.GetProjectDir
    debrebuild.GetProjectDir = lambda: self._tmp

  def tearDown(self):
    debrebuild.GetProjectDir = self._orig

  def _make_tree(self):
    staging = tempfile.mkdtemp(prefix="debrebuild_tree_")
    os.makedirs(os.path.join(staging, "DEBIAN"))
    os.makedirs(os.path.join(staging, "usr", "bin"))
    tree = os.path.join(self._tmp, "toypkg_1.0", "toypkg_1.0")
    os.makedirs(tree)

    with open(os.path.join(staging, "DEBIAN", "control"), "w") as f:
      f.write("Package: toypkg\nVersion: 1.0\nMaintainer: T <t@e.com>\nDescription: Toy\n")

    with open(os.path.join(staging, "DEBIAN", "postinst"), "w") as f:
      f.write("#!/bin/sh\nexit 0\n")

    script = os.path.join(staging, "usr", "bin", "toyscript")
    with open(script, "w") as f:
      f.write("#!/bin/sh\n")
    os.chmod(script, 0o755)
    shutil_copy = os.path.join(tree, "usr", "bin")
    os.makedirs(shutil_copy)
    os.symlink(script, os.path.join(shutil_copy, "toyscript"))

    return staging, tree

  def test_sections_parseable(self):
    staging, tree = self._make_tree()
    path = writeProjectFile(staging, tree, "toypkg", "1.0",
        {"Package": "toypkg", "Version": "1.0", "Description": "Toy package"},
        None, CHANGELOG)

    with open(path, "r") as f:
      text = f.read()

    self.assertTrue(text.startswith("[DEBREATE-"))
    # The OpenProject loader splits on exactly these markers
    for marker in ("<<CTRL>>", "<</CTRL>>", "<<FILES>>", "<</FILES>>",
        "<<SCRIPTS>>", "<</SCRIPTS>>", "<<CHANGELOG>>", "<</CHANGELOG>>",
        "<<MENU>>", "<</MENU>>"):
      self.assertIn(marker, text)

    self.assertIn("Package: toypkg", text)
    self.assertIn("Version: 1.0", text)
    # Executable files are flagged with a trailing '*'
    self.assertIn("toyscript*", text)
    # Shipped maintainer scripts are embedded
    self.assertIn("<<POSTINST>>\n1\n#!/bin/sh", text)
    # Shipped changelog preferred over the fallback
    self.assertIn("Initial release.", text)

  def test_no_files_section_empty(self):
    staging, tree = self._make_tree()
    import shutil
    shutil.rmtree(tree)
    os.makedirs(tree)
    path = writeProjectFile(staging, tree, "toypkg", "1.0",
        {"Package": "toypkg", "Version": "1.0"}, None, "fallback changelog\n")
    with open(path, "r") as f:
      text = f.read()
    self.assertIn("<<FILES>>\n0\n<</FILES>>", text)
    self.assertIn("fallback changelog", text)


@unittest.skipUnless(shutil.which("dpkg-deb"), "requires dpkg-deb")
class PrepareSourceFromDeb(unittest.TestCase):
  def setUp(self):
    self._tmp = tempfile.mkdtemp(prefix="debrebuild_prep_")
    self._orig = debrebuild.GetProjectDir
    debrebuild.GetProjectDir = lambda: self._tmp

  def tearDown(self):
    debrebuild.GetProjectDir = self._orig

  def _read(self, *parts):
    with open(os.path.join(*parts), "r") as f:
      return f.read()

  def test_basic_tree_and_sealed_changelog(self):
    deb = make_deb(os.path.join(self._tmp, "toypkg_1.0_all.deb"))
    tree_dir, package, version, ctrl_fields, project_file = prepareSourceFromDeb(
        deb, self._tmp, distribution="noble")

    self.assertEqual(package, "toypkg")
    self.assertEqual(version, "1.0")
    self.assertTrue(os.path.isdir(os.path.join(tree_dir, "debian")))
    self.assertTrue(os.path.isfile(os.path.join(tree_dir, "debian", "control")))
    self.assertTrue(os.path.isfile(os.path.join(tree_dir, "debian", "rules")))

    changelog = self._read(tree_dir, "debian", "changelog")
    self.assertTrue(changelog.startswith("toypkg (1.0) noble; urgency=medium"),
        changelog[:80])

    # The staged tree keeps the installed files (not DEBIAN/, not the
    # debhelper-managed changelog/copyright)
    self.assertTrue(os.path.isfile(os.path.join(tree_dir, "usr", "bin", "toyscript")))
    self.assertFalse(os.path.exists(os.path.join(tree_dir, "DEBIAN")))

    # The project file is reusable and carries the base version
    self.assertTrue(os.path.isfile(project_file))
    self.assertIn("Version: 1.0", self._read(project_file))

  def test_regression_blank_first_line_changelog(self):
    # A shipped changelog starting with a blank line must still be sealed
    # with the target version & distribution (the heading must not be
    # inherited from the embedded entry)
    deb = make_deb(os.path.join(self._tmp, "toypkg_1.0_all.deb"), blank_changelog=True)
    tree_dir, _, version, _, _ = prepareSourceFromDeb(
        deb, self._tmp, distribution="noble")

    changelog = self._read(tree_dir, "debian", "changelog")
    first = next(l for l in changelog.splitlines() if l.strip())
    self.assertTrue(first.startswith("toypkg (1.0) noble; urgency="), first)

  def test_version_suffix_applied(self):
    deb = make_deb(os.path.join(self._tmp, "toypkg_1.0_all.deb"))
    tree_dir, package, version, ctrl_fields, _ = prepareSourceFromDeb(
        deb, self._tmp, distribution="jammy", version_suffix="~jammy")

    # A rebuild always gets a revision digit after the distribution
    # suffix so that Launchpad never rejects a re-upload of an already
    # published version ('1.0' -> '1.0~jammy1')
    self.assertEqual(version, "1.0~jammy1")
    changelog = self._read(tree_dir, "debian", "changelog")
    self.assertTrue(changelog.startswith("toypkg (1.0~jammy1) jammy; urgency=medium"))
    # The control fields of the ORIGINAL binary are not suffixed
    self.assertEqual(ctrl_fields["Version"], "1.0")

  def test_codename_base_is_stripped(self):
    # From debreate_1.4~noble_all.deb the base is '1.4'; the target series
    # adds its own suffix and the .dbp carries the clean base version
    deb = make_deb(os.path.join(self._tmp, "toypkg_1.4~noble_all.deb"), version="1.4~noble")
    tree_dir, package, version, _, project_file = prepareSourceFromDeb(
        deb, self._tmp, distribution="jammy", version_suffix="~jammy")

    self.assertEqual(version, "1.4~jammy1")
    changelog = self._read(tree_dir, "debian", "changelog")
    self.assertTrue(changelog.startswith("toypkg (1.4~jammy1) jammy; urgency="))
    self.assertIn("Version: 1.4", self._read(project_file))

  def test_rebuild_revision_incremented(self):
    # A binary already rebuilt once carries a revision that is bumped for
    # the new target series: '1.4~noble1' -> '1.4~jammy2'
    deb = make_deb(os.path.join(self._tmp, "toypkg_1.4~noble1_all.deb"), version="1.4~noble1")
    tree_dir, package, version, _, project_file = prepareSourceFromDeb(
        deb, self._tmp, distribution="jammy", version_suffix="~jammy")

    self.assertEqual(version, "1.4~jammy2")
    changelog = self._read(tree_dir, "debian", "changelog")
    self.assertTrue(changelog.startswith("toypkg (1.4~jammy2) jammy; urgency="))
    self.assertIn("Version: 1.4", self._read(project_file))

  def test_copyright_text_used_when_missing(self):
    # The binary ships no copyright: an explicit text fills debian/copyright
    deb = make_deb(os.path.join(self._tmp, "toypkg_1.0_all.deb"), with_copyright=False)
    tree_dir, *_ = prepareSourceFromDeb(deb, self._tmp,
        copyright_text="Copyright 2026 Test User\nLicense: MIT\n")

    self.assertEqual(self._read(tree_dir, "debian", "copyright"),
        "Copyright 2026 Test User\nLicense: MIT\n")

  def test_copyright_text_overrides_shipped(self):
    # An explicit text takes priority over the copyright shipped in the .deb
    deb = make_deb(os.path.join(self._tmp, "toypkg_1.0_all.deb"), with_copyright=True)
    tree_dir, *_ = prepareSourceFromDeb(deb, self._tmp,
        copyright_text="Custom copyright\n")

    self.assertEqual(self._read(tree_dir, "debian", "copyright"), "Custom copyright\n")

  def test_invalid_inputs_raise(self):
    self.assertRaises(RuntimeError, prepareSourceFromDeb,
        "/nonexistent/toypkg.deb", self._tmp)
    deb = make_deb(os.path.join(self._tmp, "toypkg_1.0_all.deb"))
    self.assertRaises(RuntimeError, prepareSourceFromDeb, deb, "/nonexistent/dir")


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
