"""Tests for the native Windows WSL Build binary backend."""

import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

_DIR_TESTS = os.path.dirname(os.path.realpath(__file__))
_DIR_APP = os.path.dirname(_DIR_TESTS)
sys.path.insert(0, _DIR_APP)
sys.path.insert(0, os.path.join(_DIR_APP, "lib"))

from dbr import sourcebuild
from dbr import sourcebinary
from dbr import wsl


class FakeProcess:
  def __init__(self, output):
    self.stdout = io.BytesIO(output)
    self.returncode = None
    self.polls = 0

  def poll(self):
    self.polls += 1
    if self.polls > 1:
      self.returncode = 0
    return self.returncode


class TestWsl(unittest.TestCase):
  def test_enabled_only_for_native_windows(self):
    with mock.patch.object(wsl.sys, "platform", "linux"), \
        mock.patch.dict(wsl.os.environ, {"DEBREATE_WSL": "1"}, clear=True):
      self.assertFalse(wsl.enabled())

    with mock.patch.object(wsl.sys, "platform", "win32"), \
        mock.patch.dict(wsl.os.environ, {"DEBREATE_WSL": "1"}, clear=True):
      self.assertTrue(wsl.enabled())

    with mock.patch.object(wsl.sys, "platform", "win32"), \
        mock.patch.object(wsl.sys, "frozen", True, create=True), \
        mock.patch.dict(wsl.os.environ, {}, clear=True):
      self.assertTrue(wsl.enabled())

  def test_msys_behavior_is_not_changed(self):
    with mock.patch.object(wsl.sys, "platform", "win32"), \
        mock.patch.object(wsl.sys, "frozen", True, create=True), \
        mock.patch.dict(wsl.os.environ,
            {"DEBREATE_WSL": "1", "MSYSTEM": "MINGW64"}, clear=True):
      self.assertFalse(wsl.enabled())

  def test_path_conversion(self):
    cases = (
        (r"C:\Users\Test\package.dsc", "/mnt/c/Users/Test/package.dsc"),
        ("D:/work/source package", "/mnt/d/work/source package"),
        (r"\\wsl$\Debian\home\user\package.dsc", "/home/user/package.dsc"),
        (r"\\wsl.localhost\Debian\tmp\package.dsc", "/tmp/package.dsc"),
        ("/tmp/package.dsc", "/tmp/package.dsc"),
        )
    for source, expected in cases:
      with self.subTest(source=source):
        self.assertEqual(wsl.toWslPath(source), expected)

  def test_command_converts_working_directory_and_arguments(self):
    with mock.patch.object(wsl, "getExecutable", return_value="wsl.exe"), \
        mock.patch.object(wsl, "getDistro", return_value="Debian"):
      result = wsl.command(
          ("dpkg-source", "--extract", r"C:\pkg\source.dsc", r"C:\work\source"),
          cwd=r"C:\work")

    self.assertEqual(result, [
        "wsl.exe", "-d", "Debian", "--cd", "/mnt/c/work", "--exec",
        "dpkg-source", "--extract", "/mnt/c/pkg/source.dsc", "/mnt/c/work/source",
        ])

  def test_run_delegates_to_subprocess_when_disabled(self):
    completed = subprocess.CompletedProcess(("dpkg-deb", "--version"), 0, stdout="ok")
    with mock.patch.object(wsl, "enabled", return_value=False), \
        mock.patch.object(wsl.subprocess, "run", return_value=completed) as run:
      result = wsl.run(("dpkg-deb", "--version"), cwd="/tmp", text=True)

    self.assertIs(result, completed)
    run.assert_called_once_with(("dpkg-deb", "--version"), cwd="/tmp", text=True)

  def test_run_uses_wsl_when_enabled(self):
    completed = subprocess.CompletedProcess((), 0, stdout="ok")
    with mock.patch.object(wsl, "enabled", return_value=True), \
        mock.patch.object(wsl, "getDistro", return_value="Debian"), \
        mock.patch.object(wsl.subprocess, "run", return_value=completed) as run:
      result = wsl.run(("dpkg-source", "--extract", r"C:\pkg\source.dsc"),
          cwd=r"C:\work", text=True)

    self.assertIs(result, completed)
    run.assert_called_once_with([
        "wsl.exe", "-d", "Debian", "--cd", "/mnt/c/work", "--exec",
        "dpkg-source", "--extract", "/mnt/c/pkg/source.dsc",
        ], text=True)

  def test_missing_wsl_has_installation_guidance(self):
    with mock.patch.object(wsl, "enabled", return_value=True), \
        mock.patch.object(wsl.subprocess, "run", side_effect=FileNotFoundError):
      with self.assertRaises(RuntimeError) as raised:
        wsl.run(("dpkg-source", "--version"))

    self.assertIn("wsl --install -d Debian", str(raised.exception))

  def test_missing_wsl_tool_has_actionable_error(self):
    completed = subprocess.CompletedProcess((), 1, stdout="dpkg-source: not found")
    with mock.patch.object(wsl, "run", return_value=completed), \
        mock.patch.object(wsl, "getDistro", return_value="Debian"):
      with self.assertRaises(RuntimeError) as raised:
        wsl.requireTool("dpkg-source")

    message = str(raised.exception)
    self.assertIn("dpkg-source", message)
    self.assertIn("dpkg-dev fakeroot lintian", message)
    self.assertIn("dpkg-source: not found", message)

  def test_source_binary_tool_check_uses_wsl(self):
    with mock.patch.object(sourcebinary.wsl, "enabled", return_value=True), \
        mock.patch.object(sourcebinary.wsl, "requireTool",
            return_value="dpkg-source") as require:
      self.assertEqual(sourcebinary._requireTool("dpkg-source"), "dpkg-source")
    require.assert_called_once_with("dpkg-source")

  def test_source_binary_command_output_uses_wsl(self):
    completed = subprocess.CompletedProcess((), 0, stdout="amd64\n")
    with mock.patch.object(sourcebinary.wsl, "enabled", return_value=True), \
        mock.patch.object(sourcebinary.wsl, "run", return_value=completed) as run:
      output = sourcebinary._commandOutput(
          ("dpkg-architecture", "-qDEB_HOST_ARCH"), "dpkg-architecture failed")

    self.assertEqual(output, "amd64")
    run.assert_called_once_with(
        ("dpkg-architecture", "-qDEB_HOST_ARCH"),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

  def test_other_source_build_commands_keep_local_backend(self):
    process = FakeProcess(b"local")
    with mock.patch.object(wsl, "enabled", return_value=True), \
        mock.patch.object(sourcebuild.wsl, "popen") as wsl_popen, \
        mock.patch.object(sourcebuild.subprocess, "Popen", return_value=process) as local_popen, \
        mock.patch.object(sourcebuild.time, "sleep", return_value=None):
      returncode, output = sourcebuild.runWithProgress(
          None, ("dpkg-buildpackage", "-b", "-us", "-uc"), cwd="/tmp")

    self.assertEqual(returncode, 0)
    self.assertEqual(output, "local")
    local_popen.assert_called_once_with(
        ("dpkg-buildpackage", "-b", "-us", "-uc"),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd="/tmp")
    wsl_popen.assert_not_called()

  def test_build_binary_runs_both_commands_through_wsl(self):
    with tempfile.TemporaryDirectory(prefix="wsl_binary_test_") as root:
      dsc_path = os.path.join(root, "mypkg_1.0.dsc")
      out_dir = os.path.join(root, "output")
      with open(dsc_path, "w", encoding="utf-8") as dsc:
        dsc.write("Format: 3.0 (native)\nSource: mypkg\nVersion: 1.0\n")

      commands = []

      def fakePopen(args, **kwargs):
        commands.append(list(args))
        if "dpkg-source" in args:
          source_dir = args[-1]
          debian_dir = os.path.join(source_dir, "debian")
          os.makedirs(debian_dir)
          with open(os.path.join(debian_dir, "control"), "w", encoding="utf-8") as control:
            control.write("Source: mypkg\n\nPackage: mypkg\nArchitecture: all\n")
          with open(os.path.join(debian_dir, "changelog"), "w", encoding="utf-8") as changelog:
            changelog.write("mypkg (1.0) unstable; urgency=medium\n")
          return FakeProcess(b"extracted")

        work_dir = args[args.index("--cd") + 1]
        package_path = os.path.join(os.path.dirname(work_dir), "mypkg_1.0_all.deb")
        with open(package_path, "wb") as package:
          package.write(b"binary package")
        return FakeProcess(b"built")

      with mock.patch.object(wsl, "enabled", return_value=True), \
          mock.patch.object(wsl, "getDistro", return_value="Debian"), \
          mock.patch.object(wsl, "toWslPath", side_effect=lambda path: os.fspath(path)), \
          mock.patch.object(wsl, "requireTool", side_effect=lambda name: name), \
          mock.patch.object(wsl.subprocess, "Popen", side_effect=fakePopen), \
          mock.patch.object(sourcebuild.time, "sleep", return_value=None):
        packages, output = sourcebinary.buildBinaryFromSource(dsc_path, out_dir)

      self.assertEqual(len(commands), 2)
      self.assertEqual(commands[0][:3], ["wsl.exe", "-d", "Debian"])
      self.assertIn("dpkg-source", commands[0])
      self.assertIn("dpkg-buildpackage", commands[1])
      self.assertEqual([os.path.basename(path) for path in packages],
          ["mypkg_1.0_all.deb"])
      with open(packages[0], "rb") as package:
        self.assertEqual(package.read(), b"binary package")
      self.assertIn("extracted", output)
      self.assertIn("built", output)


def init():
  """Run this module with Debreate's test harness."""
  loader = unittest.TestLoader()
  suite = loader.loadTestsFromModule(sys.modules[__name__])
  runner = unittest.TextTestRunner(verbosity=1)
  result = runner.run(suite)
  return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
  unittest.main(verbosity=2)
