#!/usr/bin/env python3
"""Test cases for the 'Import source' feature (dbr.sourceimport).

Covers the pure logic used by the Import Source Package page:
parseFields/parseParagraphs, readSourceInfo, findSourceTarball,
findChangesFile, sourceHasCopyright, readChangesDistribution,
getProjectPathForSource, copyDscForDistribution, findBinaryPackage and
prepareProjectFromSource (end to end, with a synthetic native source tree).
"""

import hashlib
import os
import sys
import tarfile
import tempfile
import types
import unittest

# Repo root (parent of the tests directory) & its lib directory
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

from dbr.sourceimport import (parseFields, parseParagraphs, readSourceInfo,
    findSourceTarball, findChangesFile, sourceHasCopyright,
    readChangesDistribution, getProjectPathForSource,
    copyDscForDistribution, findBinaryPackage, prepareProjectFromSource,
    stripBinaryEntriesFromChanges)


def make_tarball(path, topdir, with_debian=True, with_copyright=True):
  """Creates an xz tarball with a top-level directory holding a debian/ tree."""
  import io
  import lzma

  members = {}
  members[topdir + "/README"] = b"hello\n"

  if with_debian:
    members[topdir + "/debian/control"] = (
        "Source: mypkg\n"
        "Section: devel\n"
        "Priority: optional\n"
        "Maintainer: Test User <test@example.com>\n"
        "Standards-Version: 4.6.2\n"
        "\n"
        "Package: mypkg\n"
        "Architecture: all\n"
        "Depends: python3\n"
        "Description: Test package\n"
        " Long description line.\n").encode()
    members[topdir + "/debian/changelog"] = (
        "mypkg (1.0~noble) noble; urgency=medium\n"
        "\n"
        "  * Initial release.\n"
        "\n"
        " -- Test User <test@example.com>  Thu, 10 Dec 2026 12:00:00 +0100\n").encode()
    members[topdir + "/debian/rules"] = b"#!/usr/bin/make -f\n%:\n\tdh $@\n"
    members[topdir + "/debian/compat"] = b"13\n"

    if with_copyright:
      members[topdir + "/debian/copyright"] = b"Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/\n"

  with tarfile.open(path, "w:xz") as tar:
    for name, data in sorted(members.items()):
      info = tarfile.TarInfo(name)
      info.size = len(data)
      info.mtime = 0
      tar.addfile(info, io.BytesIO(data))


def make_source_dir(dirpath, name="mypkg", version="1.0~noble", dist="noble",
    with_changes=True, with_copyright=True, with_debian=True,
    with_tarball=True, extra_changes=()):
  """Creates a complete native source package directory."""
  os.makedirs(dirpath, exist_ok=True)
  topdir = "{}-{}".format(name, version)
  tarname = "{}_{}.tar.xz".format(name, version)
  dscname = "{}_{}.dsc".format(name, version)

  if with_tarball:
    make_tarball(os.path.join(dirpath, tarname), topdir,
        with_debian=with_debian, with_copyright=with_copyright)

  with open(os.path.join(dirpath, dscname), "w", encoding="utf-8") as f:
    f.write("Format: 3.0 (native)\n")
    f.write("Source: {}\n".format(name))
    f.write("Binary: {}\n".format(name))
    f.write("Architecture: all\n")
    f.write("Version: {}\n".format(version))
    f.write("Maintainer: Test User <test@example.com>\n")

    if with_tarball:
      with open(os.path.join(dirpath, tarname), "rb") as fh:
        data = fh.read()
      md5 = hashlib.md5(data).hexdigest()
      sha256 = hashlib.sha256(data).hexdigest()
      size = len(data)
      f.write("Files:\n {} {} {} {}\n".format(md5, size, "devel", tarname))
      f.write("Checksums-Sha256:\n {} {} {}\n".format(sha256, size, tarname))

  if with_changes:
    with open(os.path.join(dirpath, dscname), "rb") as fh:
      data = fh.read()
    md5 = hashlib.md5(data).hexdigest()
    size = len(data)

    with open(os.path.join(dirpath, "{}_{}_source.changes".format(name, version)),
        "w", encoding="utf-8") as f:
      f.write("Format: 1.8\n")
      f.write("Source: {}\n".format(name))
      f.write("Binary: {}\n".format(name))
      f.write("Architecture: source\n")
      f.write("Version: {}\n".format(version))
      f.write("Distribution: {}\n".format(dist))
      f.write("Maintainer: Test User <test@example.com>\n")
      f.write("Changes:\n {} ({} {}) {}; urgency=medium\n".format(name, version, dist, dist))
      f.write("Files:\n {} {} devel optional {}\n".format(md5, size, dscname))

  for extra in extra_changes:
    with open(os.path.join(dirpath, extra), "w", encoding="utf-8") as f:
      f.write("Format: 1.8\nSource: {}\nDistribution: noble\n".format(extra))


class BaseCase(unittest.TestCase):
  def setUp(self):
    self.workdir = tempfile.mkdtemp(prefix="srcimport_test_")

  def tearDown(self):
    import shutil
    shutil.rmtree(self.workdir, ignore_errors=True)


class TestParseFields(BaseCase):
  def test_simple_fields(self):
    fields = parseFields("Source: abc\nVersion: 1.0\n")
    self.assertEqual(fields["Source"], "abc")
    self.assertEqual(fields["Version"], "1.0")

  def test_continuation_joined_with_newline(self):
    # A field with an empty header value keeps a leading newline before the
    # continuation entries; consumers split by lines and strip, so this is
    # the expected contract
    fields = parseFields("Files:\n abc.deb\n def.deb\n")
    self.assertEqual(fields["Files"].strip(), "abc.deb\ndef.deb")

  def test_tab_continuation(self):
    fields = parseFields("Description: short\n\tlong part\n")
    self.assertEqual(fields["Description"], "short\nlong part")

  def test_continuation_before_any_field_ignored(self):
    fields = parseFields(" orphan line\nSource: abc\n")
    self.assertNotIn("", fields)
    self.assertEqual(fields["Source"], "abc")

  def test_value_with_colon(self):
    fields = parseFields("Maintainer: Name <mail@example.com:8220>\n")
    self.assertEqual(fields["Maintainer"], "Name <mail@example.com:8220>")

  def test_parse_paragraphs(self):
    paragraphs = parseParagraphs("Source: a\nVersion: 1\n\nPackage: b\nArchitecture: all\n")
    self.assertEqual(len(paragraphs), 2)
    self.assertEqual(paragraphs[0]["Source"], "a")
    self.assertEqual(paragraphs[1]["Package"], "b")


class TestReadSourceInfo(BaseCase):
  def test_valid_dsc(self):
    d = os.path.join(self.workdir, "pkg")
    make_source_dir(d)
    fields = readSourceInfo(os.path.join(d, "mypkg_1.0~noble.dsc"))
    self.assertEqual(fields["Source"], "mypkg")
    self.assertEqual(fields["Version"], "1.0~noble")
    self.assertEqual(fields["Binary"], "mypkg")

  def test_nonexistent_raises(self):
    with self.assertRaises(RuntimeError):
      readSourceInfo(os.path.join(self.workdir, "missing.dsc"))

  def test_no_source_field_raises(self):
    path = os.path.join(self.workdir, "garbage.dsc")
    with open(path, "w") as f:
      f.write("Format: 3.0 (native)\nVersion: 1.0\n")
    with self.assertRaises(RuntimeError):
      readSourceInfo(path)


class TestFindSourceTarball(BaseCase):
  def test_finds_tarball(self):
    d = os.path.join(self.workdir, "pkg")
    make_source_dir(d)
    fields = readSourceInfo(os.path.join(d, "mypkg_1.0~noble.dsc"))
    tarball = findSourceTarball(fields, os.path.join(d, "mypkg_1.0~noble.dsc"))
    self.assertEqual(os.path.basename(tarball), "mypkg_1.0~noble.tar.xz")

  def test_listed_but_missing_raises(self):
    d = os.path.join(self.workdir, "pkg")
    make_source_dir(d)
    os.remove(os.path.join(d, "mypkg_1.0~noble.tar.xz"))
    fields = readSourceInfo(os.path.join(d, "mypkg_1.0~noble.dsc"))
    with self.assertRaises(RuntimeError):
      findSourceTarball(fields, os.path.join(d, "mypkg_1.0~noble.dsc"))


class TestFindChangesFile(BaseCase):
  def test_normal_match(self):
    d = os.path.join(self.workdir, "pkg")
    make_source_dir(d)
    fields = readSourceInfo(os.path.join(d, "mypkg_1.0~noble.dsc"))
    changes = findChangesFile(fields, os.path.join(d, "mypkg_1.0~noble.dsc"))
    self.assertEqual(os.path.basename(changes), "mypkg_1.0~noble_source.changes")

  def test_no_changes_returns_none(self):
    d = os.path.join(self.workdir, "pkg")
    make_source_dir(d, with_changes=False)
    fields = readSourceInfo(os.path.join(d, "mypkg_1.0~noble.dsc"))
    self.assertIsNone(findChangesFile(fields, os.path.join(d, "mypkg_1.0~noble.dsc")))

  def test_prefix_collision_not_matched(self):
    # A .changes of a DIFFERENT source whose name merely starts with the
    # same prefix ('mypkgfoo' vs 'mypkg') must NOT be matched
    d = os.path.join(self.workdir, "pkg")
    make_source_dir(d, with_changes=False,
        extra_changes=("mypkgfoo_2.0_source.changes",))
    fields = readSourceInfo(os.path.join(d, "mypkg_1.0~noble.dsc"))
    self.assertIsNone(findChangesFile(fields, os.path.join(d, "mypkg_1.0~noble.dsc")))


class TestSourceHasCopyright(BaseCase):
  def test_with_copyright(self):
    d = os.path.join(self.workdir, "pkg")
    make_source_dir(d)
    self.assertTrue(sourceHasCopyright(os.path.join(d, "mypkg_1.0~noble.dsc")))

  def test_without_copyright(self):
    d = os.path.join(self.workdir, "pkg")
    make_source_dir(d, with_copyright=False)
    self.assertFalse(sourceHasCopyright(os.path.join(d, "mypkg_1.0~noble.dsc")))

  def test_tarball_missing(self):
    d = os.path.join(self.workdir, "pkg")
    make_source_dir(d)
    os.remove(os.path.join(d, "mypkg_1.0~noble.tar.xz"))
    self.assertFalse(sourceHasCopyright(os.path.join(d, "mypkg_1.0~noble.dsc")))


class TestReadChangesDistribution(BaseCase):
  def test_reads_distribution(self):
    d = os.path.join(self.workdir, "pkg")
    make_source_dir(d)
    changes = os.path.join(d, "mypkg_1.0~noble_source.changes")
    self.assertEqual(readChangesDistribution(changes), "noble")

  def test_missing_field_returns_none(self):
    path = os.path.join(self.workdir, "x.changes")
    with open(path, "w") as f:
      f.write("Format: 1.8\nSource: x\n")
    self.assertIsNone(readChangesDistribution(path))

  def test_nonexistent_returns_none(self):
    self.assertIsNone(readChangesDistribution(os.path.join(self.workdir, "no.changes")))


class TestStripBinaryEntriesFromChanges(BaseCase):
  def _write_changes(self, with_binaries):
    path = os.path.join(self.workdir, "pkg_1.0_source.changes")
    files = [
        " {} 10 devel optional pkg_1.0.dsc",
        " {} 100 devel optional pkg_1.0.tar.xz",
        ]
    if with_binaries:
      files.append(" {} 200 devel optional pkg_1.0_all.deb")
      files.append(" {} 300 devel optional pkg_1.0.buildinfo")
    body = ["Format: 1.8", "Source: pkg", "Architecture: all", "Version: 1.0",
            "Distribution: jammy", "Maintainer: T <t@e.com>", "", "Files:"]
    body += [f.format("0" * 32) for f in files]
    body += ["", "Checksums-Sha256:"]
    body += [f.format("0" * 64) for f in files]
    with open(path, "w") as fh:
      fh.write("\n".join(body) + "\n")
    return path

  def test_mixed_changes_becomes_source_only(self):
    path = self._write_changes(with_binaries=True)
    self.assertTrue(stripBinaryEntriesFromChanges(path))
    text = open(path).read()
    self.assertNotIn(".deb", text)
    self.assertNotIn(".buildinfo", text)
    self.assertIn("Architecture: source", text)
    self.assertIn("pkg_1.0.dsc", text)
    self.assertIn("pkg_1.0.tar.xz", text)

  def test_source_only_changes_untouched(self):
    path = self._write_changes(with_binaries=False)
    before = open(path).read()
    self.assertFalse(stripBinaryEntriesFromChanges(path))
    self.assertEqual(open(path).read(), before)


class TestGetProjectPathForSource(BaseCase):
  def test_expected_path(self):
    d = os.path.join(self.workdir, "pkg")
    make_source_dir(d)
    expected = os.path.join(self.workdir, "projects", "mypkg_1.0~noble.dbp")
    result = getProjectPathForSource(os.path.join(d, "mypkg_1.0~noble.dsc"),
        project_dir=os.path.join(self.workdir, "projects"))
    self.assertEqual(result, expected)

  def test_no_version_field(self):
    d = os.path.join(self.workdir, "pkg")
    make_source_dir(d)
    # A .dsc without Version -> '<source>.dbp' without the version part
    path = os.path.join(d, "noversion.dsc")
    with open(path, "w") as f:
      f.write("Source: mypkg\n")
    result = getProjectPathForSource(path, project_dir=os.path.join(self.workdir, "projects"))
    self.assertEqual(os.path.basename(result), "mypkg.dbp")


class TestCopyDscForDistribution(BaseCase):
  def test_creates_versioned_copy(self):
    d = os.path.join(self.workdir, "pkg")
    make_source_dir(d)
    dsc = os.path.join(d, "mypkg_1.0~noble.dsc")
    new_dsc = copyDscForDistribution(dsc, "jammy")

    # The old suffix is replaced by the new one plus revision 1
    # (the source version carries no revision number)
    self.assertEqual(os.path.basename(new_dsc), "mypkg_1.0~jammy1.dsc")
    self.assertTrue(os.path.isfile(new_dsc))
    self.assertTrue(os.path.isfile(os.path.join(d, "mypkg_1.0~jammy1.tar.xz")))

    fields = readSourceInfo(new_dsc)
    self.assertEqual(fields["Version"], "1.0~jammy1")
    self.assertIn("mypkg_1.0~jammy1.tar.xz", fields["Files"])

    # The original is untouched
    self.assertEqual(readSourceInfo(dsc)["Version"], "1.0~noble")

  def test_existing_revision_is_incremented(self):
    d = os.path.join(self.workdir, "pkg")
    make_source_dir(d, version="1.0~noble2")
    dsc = os.path.join(d, "mypkg_1.0~noble2.dsc")
    new_dsc = copyDscForDistribution(dsc, "jammy")

    self.assertEqual(os.path.basename(new_dsc), "mypkg_1.0~jammy3.dsc")
    fields = readSourceInfo(new_dsc)
    self.assertEqual(fields["Version"], "1.0~jammy3")

  def test_missing_version_raises(self):
    d = os.path.join(self.workdir, "pkg")
    path = os.path.join(d, "noversion.dsc")
    os.makedirs(d, exist_ok=True)
    with open(path, "w") as f:
      f.write("Source: mypkg\n")
    with self.assertRaises(RuntimeError):
      copyDscForDistribution(path, "jammy")


class TestFindBinaryPackage(BaseCase):
  def test_finds_deb_in_changes(self):
    d = os.path.join(self.workdir, "pkg")
    make_source_dir(d)
    # Add a .deb entry to the .changes
    debname = "mypkg_1.0~noble_all.deb"
    open(os.path.join(d, debname), "w").close()
    changes = os.path.join(d, "mypkg_1.0~noble_source.changes")
    with open(changes, "a") as f:
      f.write(" 000 0 devel optional {}\n".format(debname))

    fields = readSourceInfo(os.path.join(d, "mypkg_1.0~noble.dsc"))
    deb = findBinaryPackage(fields, os.path.join(d, "mypkg_1.0~noble.dsc"))
    self.assertIsNotNone(deb)
    self.assertEqual(os.path.basename(deb), debname)

  def test_no_deb_returns_none(self):
    d = os.path.join(self.workdir, "pkg")
    make_source_dir(d)
    fields = readSourceInfo(os.path.join(d, "mypkg_1.0~noble.dsc"))
    self.assertIsNone(findBinaryPackage(fields, os.path.join(d, "mypkg_1.0~noble.dsc")))

  def test_prefix_collision_not_scanned(self):
    # A .changes of a different source with a matching prefix must not be
    # scanned for the binary package
    d = os.path.join(self.workdir, "pkg")
    make_source_dir(d, with_changes=False,
        extra_changes=("mypkgfoo_2.0_source.changes",))
    open(os.path.join(d, "mypkgfoo_2.0_all.deb"), "w").close()
    with open(os.path.join(d, "mypkgfoo_2.0_source.changes"), "a") as f:
      f.write("Files:\n 000 0 devel optional mypkgfoo_2.0_all.deb\n")

    fields = readSourceInfo(os.path.join(d, "mypkg_1.0~noble.dsc"))
    self.assertIsNone(findBinaryPackage(fields, os.path.join(d, "mypkg_1.0~noble.dsc")))


class TestPrepareProjectFromSource(BaseCase):
  def test_end_to_end(self):
    d = os.path.join(self.workdir, "pkg")
    make_source_dir(d)
    project, warnings = prepareProjectFromSource(os.path.join(d, "mypkg_1.0~noble.dsc"))

    self.assertTrue(os.path.isfile(project))
    self.assertEqual(os.path.basename(project), "mypkg_1.0~noble.dbp")
    self.assertTrue(any("binary package" in str(w) for w in warnings))

    # The project is found again on a later import of the same source
    expected = getProjectPathForSource(os.path.join(d, "mypkg_1.0~noble.dsc"))
    self.assertEqual(os.path.abspath(project), os.path.abspath(expected))

  def test_copyright_warning(self):
    d = os.path.join(self.workdir, "pkg")
    make_source_dir(d, with_copyright=False)
    _, warnings = prepareProjectFromSource(os.path.join(d, "mypkg_1.0~noble.dsc"))
    self.assertTrue(any("copyright" in str(w) for w in warnings))

  def test_copyright_override(self):
    d = os.path.join(self.workdir, "pkg")
    make_source_dir(d, with_copyright=False)
    cpright = os.path.join(self.workdir, "my-copyright")
    with open(cpright, "w") as f:
      f.write("Copyright 2026 Test User\n")
    _, warnings = prepareProjectFromSource(os.path.join(d, "mypkg_1.0~noble.dsc"),
        copyright_path=cpright)
    self.assertFalse(any("copyright" in str(w) for w in warnings))

  def test_no_debian_dir_raises(self):
    d = os.path.join(self.workdir, "pkg")
    make_source_dir(d)
    # Replace the tarball with one that has no debian/ directory
    os.remove(os.path.join(d, "mypkg_1.0~noble.tar.xz"))
    make_tarball(os.path.join(d, "mypkg_1.0~noble.tar.xz"), "mypkg-1.0~noble",
        with_debian=False)
    with self.assertRaises(RuntimeError):
      prepareProjectFromSource(os.path.join(d, "mypkg_1.0~noble.dsc"))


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
