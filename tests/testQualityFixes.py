"""Regression tests for issues reported by static analysis."""

import errno
import os
import sys
import tempfile
import types
import unittest
import zipfile
from unittest import mock

_DIR_TESTS = os.path.dirname(os.path.realpath(__file__))
_DIR_APP = os.path.dirname(_DIR_TESTS)
sys.path.insert(0, _DIR_TESTS)
sys.path.insert(0, _DIR_APP)
sys.path.insert(0, os.path.join(_DIR_APP, "lib"))

import wx_stub as _wx_stub
from dbr import launchpad
from globals import tooltips
from libdbr import fileio
from libdbr.logger import Logger
from libdebreate.ident import pgid


class FakeField:
  def __init__(self, field_id):
    self.field_id = field_id

  def GetId(self):
    return self.field_id

  def GetChildren(self):
    return []


class FakeParent:
  def __init__(self, field):
    self.field = field

  def GetChildren(self):
    return [self.field]


class ArchiveTests(unittest.TestCase):
  def test_unknown_format_preserves_cwd(self):
    with tempfile.TemporaryDirectory(prefix="debreate_archive_test_") as temp_dir:
      archive_path = os.path.join(temp_dir, "package.txt")
      with open(archive_path, "w", encoding="utf-8") as archive:
        archive.write("not an archive")
      cwd = os.getcwd()

      result = fileio.unpackArchive(archive_path,
          os.path.join(temp_dir, "output"))

      self.assertEqual(result[0], errno.EINVAL)
      self.assertEqual(os.getcwd(), cwd)

  def test_extract_error_restores_cwd_and_closes_archive(self):
    with tempfile.TemporaryDirectory(prefix="debreate_archive_test_") as temp_dir:
      archive_path = os.path.join(temp_dir, "package.zip")
      with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("file.txt", "content")
      broken_archive = mock.Mock()
      broken_archive.extractall.side_effect = RuntimeError("boom")
      cwd = os.getcwd()

      with mock.patch.object(fileio, "ZipFile", return_value=broken_archive):
        with self.assertRaisesRegex(RuntimeError, "boom"):
          fileio.unpackArchive(archive_path, os.path.join(temp_dir, "output"))

      self.assertEqual(os.getcwd(), cwd)
      broken_archive.close.assert_called_once_with()


class StaticAnalysisRegressionTests(unittest.TestCase):
  def test_tooltip_by_id_has_default_required_value(self):
    page_id = 999999
    field = FakeField(42)
    parent = FakeParent(field)

    with mock.patch.dict(tooltips.TT_pages, {page_id: {42: "By ID"}}, clear=True):
      with mock.patch.object(tooltips, "SetToolTip") as set_tooltip:
        tooltips.SetPageToolTips(parent, page_id)

    set_tooltip.assert_called_once_with("By ID", field, False)

  def test_launchpad_uses_supported_directory_argument(self):
    credentials_dir = os.path.join(tempfile.gettempdir(), "debreate-credentials")
    sentinel = object()
    login = mock.Mock(return_value=sentinel)
    launchpad_module = types.ModuleType("launchpadlib.launchpad")
    setattr(launchpad_module, "Launchpad", mock.Mock(login_with=login))
    package_module = types.ModuleType("launchpadlib")
    setattr(package_module, "launchpad", launchpad_module)

    with mock.patch.dict(sys.modules, {
        "launchpadlib": package_module,
        "launchpadlib.launchpad": launchpad_module,
    }):
      with mock.patch.object(launchpad, "GetCredentialsDir",
          return_value=credentials_dir):
        result = launchpad.Login()

    self.assertIs(result, sentinel)
    login.assert_called_once_with(launchpad.APP_NAME, launchpad.SERVICE_ROOT,
        launchpadlib_dir=credentials_dir)

  def test_logger_reinitialization_uses_an_instance(self):
    previous = Logger.initialized
    Logger.initialized = True
    try:
      with mock.patch.object(Logger, "warn", autospec=True) as warn:
        Logger.startLogging()
    finally:
      Logger.initialized = previous

    warn.assert_called_once()
    self.assertIsInstance(warn.call_args.args[0], Logger)

  def test_build_page_id_is_registered(self):
    self.assertIsInstance(pgid.BUILD, int)
    self.assertIn(pgid.BUILD, pgid.IdList)


def init():
  """Run this module with Debreate's test harness."""
  loader = unittest.TestLoader()
  suite = loader.loadTestsFromModule(sys.modules[__name__])
  runner = unittest.TextTestRunner(verbosity=1)
  result = runner.run(suite)
  return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
  unittest.main(verbosity=2)
