"""Tests for building binary packages from Debian source packages."""

import os
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

_DIR_TESTS = os.path.dirname(os.path.realpath(__file__))
_DIR_APP = os.path.dirname(_DIR_TESTS)
sys.path.insert(0, _DIR_APP)
sys.path.insert(0, os.path.join(_DIR_APP, "lib"))

import dbr.sourcebinary as sourcebinary
from dbr.sourcebinary import buildBinaryFromSource, findBinaryPackages
from dbr.sourcebuild import runWithProgress


class RecordingProgress:
  def __init__(self):
    self.updates = []

  def Update(self, percent, message):
    self.updates.append((percent, message))


class TestSourceBinary(unittest.TestCase):
  def setUp(self):
    self.temp_dir = tempfile.TemporaryDirectory(prefix="sourcebinary_test_")
    self.root = self.temp_dir.name
    self.source_dir = os.path.join(self.root, "source packages")
    self.out_dir = os.path.join(self.root, "output packages")
    os.makedirs(self.source_dir)
    self.dsc_path = os.path.join(self.source_dir, "mypkg_1.0.dsc")
    with open(self.dsc_path, "w", encoding="utf-8") as dsc:
      dsc.write("Format: 3.0 (native)\nSource: mypkg\nVersion: 1.0\n")

  def tearDown(self):
    self.temp_dir.cleanup()

  def _fakeRun(self, packages=("mypkg_1.0_all.deb",),
      extract_result=(0, "extracted"), build_result=(0, "built"), create_tree=True):
    calls = []

    def fakeRun(progress, args, cwd=None):
      calls.append((tuple(args), cwd))
      if args[1] == "--extract":
        if create_tree and extract_result[0] == 0:
          debian_dir = os.path.join(args[-1], "debian")
          os.makedirs(debian_dir)
          with open(os.path.join(debian_dir, "control"), "w", encoding="utf-8") as control:
            control.write("Source: mypkg\n\nPackage: mypkg\nArchitecture: all\n")
          changelog_path = os.path.join(debian_dir, "changelog")
          with open(changelog_path, "w", encoding="utf-8") as changelog:
            changelog.write("mypkg (1.0) unstable; urgency=medium\n")
        return extract_result

      if build_result[0] == 0:
        for name in packages:
          path = os.path.join(os.path.dirname(cwd), name)
          with open(path, "wb") as package:
            package.write(name.encode("utf-8"))
      return build_result

    return calls, fakeRun

  def _build(self, fakeRun, which=None, progress=None):
    which = which or (lambda name: "/usr/bin/" + name)
    with mock.patch("dbr.sourcebinary.shutil.which", side_effect=which), \
        mock.patch("dbr.sourcebinary.runWithProgress", side_effect=fakeRun):
      return buildBinaryFromSource(self.dsc_path, self.out_dir, progress=progress)

  def test_builds_and_copies_all_binary_packages(self):
    calls, fakeRun = self._fakeRun(
        packages=("mypkg-doc_1.0_all.deb", "mypkg_1.0_all.deb"))
    progress = RecordingProgress()

    packages, output = self._build(fakeRun, progress=progress)

    self.assertEqual([os.path.basename(path) for path in packages],
        ["mypkg-doc_1.0_all.deb", "mypkg_1.0_all.deb"])
    for path in packages:
      with open(path, "r", encoding="utf-8") as package:
        self.assertEqual(package.read(), os.path.basename(path))
    self.assertEqual(calls[0][0][:3],
        ("/usr/bin/dpkg-source", "--extract", self.dsc_path))
    self.assertEqual(calls[1][0],
        ("/usr/bin/dpkg-buildpackage", "-b", "-us", "-uc"))
    self.assertEqual(calls[1][1], calls[0][0][-1])
    self.assertIn("extracted", output)
    self.assertIn("built", output)
    self.assertEqual(progress.updates[0][0], 10)
    self.assertEqual(progress.updates[-1][0], 100)
    self.assertFalse(os.path.exists(os.path.dirname(calls[0][0][-1])))

  def test_existing_package_is_not_overwritten(self):
    os.makedirs(self.out_dir)
    existing = os.path.join(self.out_dir, "mypkg_1.0_all.deb")
    with open(existing, "wb") as package:
      package.write(b"original")
    calls, fakeRun = self._fakeRun(
        packages=("another_1.0_all.deb", "mypkg_1.0_all.deb"))

    with self.assertRaisesRegex(RuntimeError, "already exists"):
      self._build(fakeRun)

    self.assertEqual(len(calls), 1)
    with open(existing, "rb") as package:
      self.assertEqual(package.read(), b"original")
    self.assertFalse(os.path.exists(os.path.join(self.out_dir, "another_1.0_all.deb")))

  def test_unexpected_post_build_collision_is_still_blocked(self):
    os.makedirs(self.out_dir)
    existing = os.path.join(self.out_dir, "unexpected_1.0_all.deb")
    with open(existing, "wb") as package:
      package.write(b"original")
    calls, fakeRun = self._fakeRun(packages=("unexpected_1.0_all.deb",))

    with self.assertRaisesRegex(RuntimeError, "already exists"):
      self._build(fakeRun)

    self.assertEqual(len(calls), 2)
    with open(existing, "rb") as package:
      self.assertEqual(package.read(), b"original")

  def test_expected_names_resolve_version_and_architectures(self):
    source_dir = os.path.join(self.root, "metadata")
    debian_dir = os.path.join(source_dir, "debian")
    os.makedirs(debian_dir)
    with open(os.path.join(debian_dir, "control"), "w", encoding="utf-8") as control:
      control.write(
          "Source: mypkg\n\n"
          "Package: mypkg\n"
          "Architecture: all any any-i386 linux-any\n\n"
          "Package: other\n"
          "Architecture: amd64\n\n"
          "Package: skipped\n"
          "Architecture: i386\n\n"
          "Package: profiled\n"
          "Architecture: all\n"
          "Build-Profiles: <!pkg.flat>\n\n"
          "Package: installer\n"
          "Architecture: any\n"
          "Package-Type: udeb\n")
    with open(os.path.join(debian_dir, "changelog"), "w", encoding="utf-8") as changelog:
      changelog.write("mypkg (1:2.0-1) unstable; urgency=medium\n")

    architectures = {
        "-qDEB_HOST_ARCH": "amd64\n",
        "-iany": "amd64\n",
        "-iany-i386": "i386\n",
        "-ilinux-any": "amd64\n",
        "-iamd64": "amd64\n",
        "-ii386": "i386\n",
        }

    def fakeCommand(args, **kwargs):
      return subprocess.CompletedProcess(args, 0,
          stdout=architectures[args[1]], stderr=None)

    with mock.patch("dbr.sourcebinary.shutil.which",
        return_value="/usr/bin/dpkg-architecture"), \
        mock.patch("dbr.sourcebinary.subprocess.run", side_effect=fakeCommand):
      names = sourcebinary._expectedBinaryPackageNames(source_dir)

    self.assertEqual(names, [
        "mypkg_2.0-1_all.deb",
        "mypkg_2.0-1_amd64.deb",
        "other_2.0-1_amd64.deb",
        ])

  def test_extraction_failure_stops_before_build(self):
    calls, fakeRun = self._fakeRun(extract_result=(1, "checksum mismatch"))

    with self.assertRaisesRegex(RuntimeError, "checksum mismatch"):
      self._build(fakeRun)

    self.assertEqual(len(calls), 1)

  def test_build_failure_includes_command_output(self):
    calls, fakeRun = self._fakeRun(build_result=(2, "missing build dependency"))

    with self.assertRaisesRegex(RuntimeError, "missing build dependency"):
      self._build(fakeRun)

    self.assertEqual(len(calls), 2)

  def test_missing_tool_has_actionable_error(self):
    _, fakeRun = self._fakeRun()

    with self.assertRaisesRegex(RuntimeError, "dpkg-dev"):
      self._build(fakeRun, which=lambda name: None)

  def test_success_without_deb_is_an_error(self):
    _, fakeRun = self._fakeRun(packages=())

    with self.assertRaisesRegex(RuntimeError, "no binary .deb package"):
      self._build(fakeRun)

  def test_large_command_output_does_not_deadlock(self):
    result = []

    def runCommand():
      result.append(runWithProgress(None,
          (sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'x' * 200000)")))

    thread = threading.Thread(target=runCommand, daemon=True)
    thread.start()
    thread.join(10)

    self.assertFalse(thread.is_alive())
    self.assertEqual(result[0][0], 0)
    self.assertEqual(len(result[0][1]), 200000)

  def test_missing_extracted_tree_is_an_error(self):
    calls, fakeRun = self._fakeRun(create_tree=False)

    with self.assertRaisesRegex(RuntimeError, "did not create the source tree"):
      self._build(fakeRun)

    self.assertEqual(len(calls), 1)

  def test_missing_source_and_output_are_rejected(self):
    with self.assertRaisesRegex(RuntimeError, "Source package not found"):
      buildBinaryFromSource(os.path.join(self.root, "missing.dsc"), self.out_dir)
    with self.assertRaisesRegex(RuntimeError, "Select an output directory"):
      buildBinaryFromSource(self.dsc_path, " ")

  def test_find_binary_packages_ignores_other_artifacts(self):
    for name in ("b.deb", "a.deb", "a.ddeb", "a.udeb", "a.buildinfo"):
      open(os.path.join(self.root, name), "wb").close()
    os.makedirs(os.path.join(self.root, "nested"))
    open(os.path.join(self.root, "nested", "nested.deb"), "wb").close()

    packages = findBinaryPackages(self.root)

    self.assertEqual([os.path.basename(path) for path in packages], ["a.deb", "b.deb"])


def init():
  """Run this module with Debreate's test harness."""
  loader = unittest.TestLoader()
  suite = loader.loadTestsFromModule(sys.modules[__name__])
  runner = unittest.TextTestRunner(verbosity=1)
  result = runner.run(suite)
  return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
  unittest.main(verbosity=2)
