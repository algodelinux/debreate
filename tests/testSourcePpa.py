#!/usr/bin/env python3
"""Test cases for the helpers of the 'Build' page (wizbin.source_ppa).

Covers _distLabel/_distFromLabel (the '(PPA)' display suffix),
_listDirLevel (the source-directory log listing) and
_projectTextForVersion (the per-distribution project re-stamping).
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

from wizbin.source_ppa import (_distFromLabel, _distLabel, _listDirLevel,
    _projectTextForVersion, UBUNTU_SERIES)

PROJECT = """[DEBREATE-1.6]
<<CTRL>>
Package: toypkg
Version: 1.0
Section: utils
Description: Toy package
<</CTRL>>
<<FILES>>
1
<</FILES>>
"""


class DistLabels(unittest.TestCase):
  def test_ubuntu_series_marked(self):
    for series in UBUNTU_SERIES:
      self.assertEqual(_distLabel(series), "{} (PPA)".format(series))

  def test_debian_series_unmarked(self):
    self.assertEqual(_distLabel("unstable"), "unstable")
    self.assertEqual(_distLabel("trixie"), "trixie")

  def test_roundtrip(self):
    for series in ("noble", "unstable", "ubuntu"):
      self.assertEqual(_distFromLabel(_distLabel(series)), series)


class ListDirLevel(unittest.TestCase):
  def test_dirs_get_trailing_slash(self):
    tmp = tempfile.mkdtemp(prefix="listdirlevel_test_")
    os.makedirs(os.path.join(tmp, "sub"))
    with open(os.path.join(tmp, "file.txt"), "w") as f:
      f.write("x")
    self.assertEqual(_listDirLevel(tmp), ["file.txt", "sub/"])  # sorted by name

  def test_sorted(self):
    tmp = tempfile.mkdtemp(prefix="listdirlevel_test_")
    os.makedirs(os.path.join(tmp, "zdir"))
    os.makedirs(os.path.join(tmp, "adir"))
    self.assertEqual(_listDirLevel(tmp), ["adir/", "zdir/"])


class ProjectTextForVersion(unittest.TestCase):
  def test_replaces_version(self):
    result = _projectTextForVersion(PROJECT, "1.0~noble")
    self.assertIn("Version: 1.0~noble", result)
    # Everything outside <<CTRL>> is preserved
    self.assertIn("<<FILES>>", result)
    self.assertIn("Description: Toy package", result)
    self.assertNotIn("Version: 1.0\n", result)

  def test_missing_ctrl_unchanged(self):
    text = "no project markers here\n"
    self.assertEqual(_projectTextForVersion(text, "2.0"), text)

  def test_unclosed_ctrl_unchanged(self):
    text = "<<CTRL>>\nVersion: 1.0\n"
    self.assertEqual(_projectTextForVersion(text, "2.0"), text)

  def test_without_version_field(self):
    text = "<<CTRL>>\nPackage: toypkg\n<</CTRL>>\n"
    self.assertEqual(_projectTextForVersion(text, "2.0"), text)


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
