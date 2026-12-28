"""Event-flow tests for the Build binary page."""

import os
import sys
import tempfile
import unittest
from unittest import mock

_DIR_TESTS = os.path.dirname(os.path.realpath(__file__))
_DIR_APP = os.path.dirname(_DIR_TESTS)
sys.path.insert(0, _DIR_TESTS)
sys.path.insert(0, _DIR_APP)
sys.path.insert(0, os.path.join(_DIR_APP, "lib"))

import wx_stub as _wx_stub
from wizbin import source_binary


class FakeControl:
  def __init__(self, value="", events=None, label=""):
    self.value = value
    self.events = events
    self.label = label
    self.enabled = []

  def GetPath(self):
    return self.value

  def GetValue(self):
    return self.value

  def SetValue(self, value):
    self.value = value
    if self.events is not None:
      self.events.append((self.label, value))

  def SetLabel(self, value):
    self.SetValue(value)

  def SetForegroundColour(self, colour):
    pass

  def Enable(self, value=True):
    self.enabled.append(value)


class FakePage:
  OnBuildBinary = source_binary.Page.OnBuildBinary
  _Page__showFailure = source_binary.Page._Page__showFailure

  def __init__(self):
    self.file_dsc = None
    self.txt_output = None
    self.txt_result = None
    self.txt_log = None
    self.btn_build = None
    self._Page__fields = None


class TestSourceBinaryPage(unittest.TestCase):
  def setUp(self):
    self.temp_dir = tempfile.TemporaryDirectory(prefix="sourcebinary_page_test_")
    self.dsc_path = os.path.join(self.temp_dir.name, "mypkg_1.0.dsc")
    with open(self.dsc_path, "w", encoding="utf-8") as dsc:
      dsc.write("Source: mypkg\nVersion: 1.0\n")
    self.out_dir = os.path.join(self.temp_dir.name, "output")

  def tearDown(self):
    self.temp_dir.cleanup()

  def _page(self, events):
    page = FakePage()
    setattr(page, "file_dsc", FakeControl(self.dsc_path))
    setattr(page, "txt_output", FakeControl(self.out_dir))
    setattr(page, "txt_result", FakeControl(events=events, label="result"))
    setattr(page, "txt_log", FakeControl(events=events, label="log"))
    setattr(page, "btn_build", FakeControl())
    setattr(page, "_Page__fields", {"Source": "mypkg"})
    return page

  def _patches(self, events, build_result):
    class FakeProgress:
      def __init__(self, *args, **kwargs):
        events.append(("progress", kwargs.get("style")))

      def Destroy(self):
        events.append("destroy")

    return (
        mock.patch.object(source_binary.wx, "PD_APP_MODAL", 1, create=True),
        mock.patch.object(source_binary.wx, "PD_AUTO_HIDE", 2, create=True),
        mock.patch.object(source_binary, "ProgressDialog", FakeProgress),
        mock.patch.object(source_binary.ui.app, "getMainWindow", return_value=None),
        mock.patch.object(source_binary, "buildBinaryFromSource", **build_result),
        )

  def test_error_dialog_follows_progress_destroy(self):
    events = []
    page = self._page(events)
    patches = self._patches(events, {"side_effect": RuntimeError("boom")})

    with patches[0], patches[1], patches[2], patches[3], patches[4], \
        mock.patch.object(source_binary, "ShowErrorDialog",
            side_effect=lambda *args: events.append("error")) as show_error:
      page.OnBuildBinary()

    self.assertEqual(events[0], ("progress", 1))
    self.assertNotIn("error", events[:events.index("destroy")])
    self.assertEqual(events[-1], "error")
    show_error.assert_called_once()
    self.assertEqual(page.btn_build.enabled, [False, True])

  def test_success_destroys_progress_and_reenables_button(self):
    events = []
    page = self._page(events)
    patches = self._patches(events, {
        "return_value": (["/tmp/mypkg_1.0_all.deb"], "build output")})

    with patches[0], patches[1], patches[2], patches[3], patches[4], \
        mock.patch.object(source_binary, "ShowErrorDialog") as show_error:
      page.OnBuildBinary()

    self.assertEqual(events[0], ("progress", 1))
    self.assertEqual(events[1], "destroy")
    self.assertEqual(page.btn_build.enabled, [False, True])
    self.assertIn("1 binary package(s) built", page.txt_result.value)
    self.assertIn("build output", page.txt_log.value)
    show_error.assert_not_called()


def init():
  """Run this module with Debreate's test harness."""
  loader = unittest.TestLoader()
  suite = loader.loadTestsFromModule(sys.modules[__name__])
  runner = unittest.TextTestRunner(verbosity=1)
  result = runner.run(suite)
  return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
  unittest.main(verbosity=2)
