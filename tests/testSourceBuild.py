#!/usr/bin/env python3
"""Test cases for the 'Build' page logic (dbr.sourcebuild).

Covers stripVersionCodename, the changelog heading regexes, formatChangelog,
parseControl and formatSourceControl: the pure logic used when building
source packages from a Debreate project.
"""

import os
import sys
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

from dbr.sourcebuild import (CHANGELOG_HEADING, CHANGELOG_HEADING_LOOSE,
    DISTRIBUTION_CODENAMES, extractVersionCodename, formatChangelog,
    formatSourceControl, parseControl, stripVersionCodename,
    targetVersionWithRevision)


class TargetVersionWithRevision(unittest.TestCase):
  """base~dist<rev>: rev = source revision + 1 (1 when the source has none)."""

  def test_no_number_adds_one(self):
    self.assertEqual(targetVersionWithRevision("3.24~jammy", "trixie"), "3.24~trixie1")
    self.assertEqual(targetVersionWithRevision("3.24", "noble"), "3.24~noble1")

  def test_existing_number_incremented(self):
    self.assertEqual(targetVersionWithRevision("3.22~noble1", "trixie"), "3.22~trixie2")
    self.assertEqual(targetVersionWithRevision("3.22~trixie3", "trixie"), "3.22~trixie4")

  def test_old_suffix_replaced_not_piled_up(self):
    self.assertEqual(targetVersionWithRevision("1.0~noble", "jammy"), "1.0~jammy1")
    self.assertNotIn("noble", targetVersionWithRevision("1.0~noble", "jammy"))

  def test_unsuffixed_distributions_keep_plain_base(self):
    self.assertEqual(targetVersionWithRevision("3.24~jammy", "unstable"), "3.24")
    self.assertEqual(targetVersionWithRevision("3.22~noble2", "ubuntu"), "3.22")

  def test_unknown_suffix_stripped_only_if_known_codename(self):
    # '~beta1' is not a known codename: the base keeps it, revision is 0 -> +1
    self.assertEqual(targetVersionWithRevision("1.4~beta1", "noble"), "1.4~beta1~noble1")

  def test_empty_distribution_returns_base(self):
    self.assertEqual(targetVersionWithRevision("3.24~jammy", ""), "3.24")

  def test_cubic_style_versions(self):
    # Regression: Copy source on 'cubic_2026.12.16~<dist>' must append 1,
    # and increment an existing number, for any distribution
    self.assertEqual(targetVersionWithRevision("2026.12.16~jammy", "jammy"), "2026.12.16~jammy1")
    self.assertEqual(targetVersionWithRevision("2026.12.16~jammy1", "jammy"), "2026.12.16~jammy2")
    self.assertEqual(targetVersionWithRevision("2026.12.16~jammy2", "jammy"), "2026.12.16~jammy3")
    self.assertEqual(targetVersionWithRevision("2026.12.16~noble", "noble"), "2026.12.16~noble1")
    self.assertEqual(targetVersionWithRevision("2026.12.16~noble1", "noble"), "2026.12.16~noble2")
    self.assertEqual(targetVersionWithRevision("2026.12.16~trixie4", "trixie"), "2026.12.16~trixie5")


class ComputeTargetVersion(unittest.TestCase):
  """Copy source (dbr.sourceretarget) uses the same revision technique."""

  def test_adds_revision_one(self):
    from dbr.sourceretarget import computeTargetVersion
    self.assertEqual(computeTargetVersion("3.24~jammy", "trixie"), "3.24~trixie1")

  def test_increments_revision(self):
    from dbr.sourceretarget import computeTargetVersion
    self.assertEqual(computeTargetVersion("3.22~noble1", "noble"), "3.22~noble2")

  def test_unstable_keeps_plain(self):
    from dbr.sourceretarget import computeTargetVersion
    self.assertEqual(computeTargetVersion("3.24~jammy", "unstable"), "3.24")


class ExtractVersionCodename(unittest.TestCase):
  def test_extracts_known_codename(self):
    self.assertEqual(extractVersionCodename("1.4~noble"), "noble")
    self.assertEqual(extractVersionCodename("1.42.4~jammy"), "jammy")
    self.assertEqual(extractVersionCodename("3.21~bookworm"), "bookworm")

  def test_extracts_codename_with_revision(self):
    self.assertEqual(extractVersionCodename("3.22~noble1"), "noble")
    self.assertEqual(extractVersionCodename("1.0~trixie3"), "trixie")

  def test_case_insensitive_lowercased(self):
    self.assertEqual(extractVersionCodename("1.4~Noble"), "noble")
    self.assertEqual(extractVersionCodename("1.4~NOBLE"), "noble")

  def test_unknown_suffix_returns_none(self):
    self.assertIsNone(extractVersionCodename("1.4~beta1"))
    self.assertIsNone(extractVersionCodename("2.0~rc2"))

  def test_no_suffix_returns_none(self):
    self.assertIsNone(extractVersionCodename("1.4"))
    self.assertIsNone(extractVersionCodename("1:2.3-1"))

  def test_only_last_suffix_considered(self):
    self.assertEqual(extractVersionCodename("1.4~beta~noble"), "noble")
    self.assertIsNone(extractVersionCodename("1.4~noble~beta"))

  def test_every_ubuntu_series_is_extractable(self):
    from wizbin.source_ppa import UBUNTU_SERIES
    for series in UBUNTU_SERIES:
      self.assertEqual(extractVersionCodename("1.0~" + series), series, series)


class StripVersionCodename(unittest.TestCase):
  def test_strips_known_codename(self):
    self.assertEqual(stripVersionCodename("1.4~noble"), "1.4")
    self.assertEqual(stripVersionCodename("1.42.4~jammy"), "1.42.4")
    self.assertEqual(stripVersionCodename("3.21~bookworm"), "3.21")

  def test_case_insensitive(self):
    self.assertEqual(stripVersionCodename("1.4~Noble"), "1.4")
    self.assertEqual(stripVersionCodename("1.4~NOBLE"), "1.4")

  def test_unknown_suffix_untouched(self):
    self.assertEqual(stripVersionCodename("1.4~beta1"), "1.4~beta1")
    self.assertEqual(stripVersionCodename("2.0~rc2"), "2.0~rc2")

  def test_no_suffix_untouched(self):
    self.assertEqual(stripVersionCodename("1.4"), "1.4")
    self.assertEqual(stripVersionCodename("1:2.3-1"), "1:2.3-1")

  def test_only_last_suffix_considered(self):
    # rpartition: only the segment after the LAST '~' is checked
    self.assertEqual(stripVersionCodename("1.4~beta~noble"), "1.4~beta")
    self.assertEqual(stripVersionCodename("1.4~noble~beta"), "1.4~noble~beta")

  def test_every_ubuntu_series_is_strippable(self):
    # Regression guard: a new Ubuntu series added to the wizard must also be
    # a strippable codename
    from wizbin.source_ppa import UBUNTU_SERIES
    for series in UBUNTU_SERIES:
      self.assertEqual(stripVersionCodename("1.0~" + series), "1.0", series)


class HeadingRegexes(unittest.TestCase):
  def test_strict(self):
    self.assertTrue(CHANGELOG_HEADING.match("mypkg (1.0~noble) noble; urgency=medium"))

  def test_loose(self):
    # Loose matches what strict rejects: extra spaces, missing distribution
    self.assertTrue(CHANGELOG_HEADING_LOOSE.match("mypkg (1.0) ; urgency=medium"))
    self.assertFalse(CHANGELOG_HEADING.match("mypkg (1.0) ; urgency=medium"))

  def test_non_heading(self):
    self.assertFalse(CHANGELOG_HEADING.match("Initial release."))
    self.assertFalse(CHANGELOG_HEADING_LOOSE.match("  * Initial release."))


class FormatChangelog(unittest.TestCase):
  def test_strict_heading_used_as_is(self):
    text = "mypkg (1.0) unstable; urgency=medium\n\n  * Initial release.\n"
    result, synthesized = formatChangelog(text, "mypkg", "1.0", "Test", "t@example.com")
    self.assertFalse(synthesized)
    self.assertEqual(result, text)

  def test_loose_heading_rebuilt_with_wizard_data(self):
    result, synthesized = formatChangelog("mypkg (0.9) ; urgency=low\n  * Fix.",
        "mypkg", "1.0~noble", "Test User", "t@example.com", distribution="noble")
    self.assertTrue(synthesized)
    self.assertTrue(result.startswith("mypkg (1.0~noble) noble; urgency=medium\n"))
    self.assertIn("  * Fix.", result)
    self.assertIn(" -- Test User <t@example.com>", result)

  def test_free_text_becomes_bulleted_entry(self):
    result, synthesized = formatChangelog("First change.\nSecond change.",
        "mypkg", "1.0", "Test", "t@example.com")
    self.assertTrue(synthesized)
    self.assertIn("  * First change.", result)
    self.assertIn("  * Second change.", result)

  def test_redundant_bullets_collapsed(self):
    result, _ = formatChangelog("* * * Redundant bullets",
        "mypkg", "1.0", "Test", "t@example.com")
    self.assertIn("  * Redundant bullets", result)
    self.assertNotIn("* *", result)

  def test_hand_typed_signature_dropped(self):
    result, _ = formatChangelog("Some change.\n -- Old Signer <o@example.com>  Mon, 01 Jan 2024",
        "mypkg", "1.0", "Test", "t@example.com")
    self.assertNotIn("Old Signer", result)
    self.assertIn(" -- Test <t@example.com>", result)

  def test_empty_text_gets_initial_release(self):
    result, _ = formatChangelog("   \n", "mypkg", "1.0", "Test", "t@example.com")
    self.assertIn("  * Initial release.", result)


class ParseControl(unittest.TestCase):
  def test_simple_fields(self):
    fields = parseControl("Package: mypkg\nVersion: 1.0\n")
    self.assertEqual(fields["Package"], "mypkg")
    self.assertEqual(fields["Version"], "1.0")

  def test_continuation_lines(self):
    fields = parseControl("Description: Short\n Long line one.\n Another line.\n")
    self.assertIn("Long line one.", fields["Description"])
    self.assertIn("Another line.", fields["Description"])

  def test_blank_lines_skipped(self):
    fields = parseControl("Package: mypkg\n\nVersion: 1.0\n")
    self.assertEqual(fields["Version"], "1.0")


class FormatSourceControl(unittest.TestCase):
  def test_source_and_binary_stanzas(self):
    ctrl = {"Package": "mypkg", "Version": "1.0", "Section": "utils",
        "Priority": "optional", "Maintainer": "T <t@e.com>",
        "Depends": "python3", "Architecture": "all",
        "Description": "A test package"}
    text = formatSourceControl(ctrl)
    self.assertTrue(text.startswith("Source: mypkg\n"))
    self.assertIn("Build-Depends: debhelper", text)
    self.assertIn("Standards-Version: 4.6.2", text)
    # The binary stanza always carries ${misc:Depends}
    self.assertIn("Depends: ${misc:Depends}, python3", text)
    # Binary stanza carries the package name
    self.assertEqual(text.count("Package: mypkg"), 1)
    self.assertEqual(text.count("Source: mypkg"), 1)

  def test_misc_depends_always_present(self):
    # Regression guard: the historical bug was a branch without .format()
    # leaving literal double braces and no ${misc:Depends}
    text = formatSourceControl({"Package": "p"})
    self.assertIn("Depends: ${misc:Depends}", text)

  def test_homepage_optional(self):
    without = formatSourceControl({"Package": "p"})
    with_hp = formatSourceControl({"Package": "p", "Homepage": "https://example.com"})
    self.assertNotIn("Homepage:", without)
    self.assertIn("Homepage: https://example.com", with_hp)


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
