"""Tests for the native Windows installer packaging."""

import importlib.util
import os
import shutil
import sys
import unittest
import uuid


_DIR_TESTS = os.path.dirname(os.path.realpath(__file__))
_DIR_APP = os.path.dirname(_DIR_TESTS)
_BUILD_PATH = os.path.join(_DIR_APP, "packaging", "windows", "build_installer.py")
_SPEC = importlib.util.spec_from_file_location("debreate_windows_build", _BUILD_PATH)
assert _SPEC is not None and _SPEC.loader is not None
windows_build = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(windows_build)


class TestWindowsPackaging(unittest.TestCase):
  def test_source_distribution_includes_packaging_files(self):
    with open(os.path.join(_DIR_APP, "build.conf"), "r", encoding="utf-8") as config:
      lines = config.read().splitlines()
    entry = next(line for line in lines if line.startswith("dirs_dist_data"))
    directories = entry.partition("=")[2].strip().split(";")
    self.assertIn("packaging", directories)

  def test_version_comes_from_build_configuration(self):
    version = windows_build.readVersion()
    self.assertRegex(version, r"^\d+\.\d+(?:\.\d+)?$")
    self.assertNotIn("-", version)

  def test_project_modules_include_dynamic_pages_and_wsl(self):
    modules = windows_build.projectModules()
    expected = {
        "dbr.wsl",
        "libdbr.paths",
        "libdebreate.appinfo",
        "ui.main",
        "wizbin.source_binary",
        "wx.adv",
        "wx.html2",
        }
    self.assertTrue(expected.issubset(set(modules)))

  def test_stage_compiles_locales_and_copies_resources(self):
    stage = windows_build.stageFiles()
    try:
      required = (
          "bitmaps/icon/64/logo.png",
          "docs/manual-es.html",
          "templates/licenses/MIT-X",
          "configure-wsl.cmd",
          "README-WSL.md",
          "LICENSE.txt",
          )
      for relative in required:
        with self.subTest(relative=relative):
          self.assertTrue(os.path.isfile(os.path.join(stage, *relative.split("/"))))

      locale_root = os.path.join(_DIR_APP, "locale")
      for language in os.listdir(locale_root):
        po_path = os.path.join(locale_root, language, "debreate.po")
        if not os.path.isfile(po_path):
          continue
        mo_path = os.path.join(stage, "locale", language, "LC_MESSAGES", "debreate.mo")
        with self.subTest(language=language):
          self.assertTrue(os.path.isfile(mo_path))
          with open(mo_path, "rb") as catalog:
            self.assertIn(b"__debreate_mo_v1__", catalog.read())
          self.assertFalse(os.path.exists(os.path.join(stage, "locale", language, "debreate.po")))
    finally:
      shutil.rmtree(stage)

  def test_inno_setup_has_valid_identity_and_optional_wsl_configuration(self):
    script_path = os.path.join(_DIR_APP, "packaging", "windows", "debreate.iss")
    with open(script_path, "r", encoding="utf-8") as script_file:
      script = script_file.read()

    app_id = script.split("AppId={{", 1)[1].split("}", 1)[0]
    self.assertEqual(str(uuid.UUID(app_id)).upper(), app_id.upper())
    self.assertIn("PrivilegesRequired=lowest", script)
    self.assertIn("Flags: postinstall skipifsilent", script)
    self.assertIn("configure-wsl.cmd", script)

  def test_spec_places_resources_beside_executable(self):
    spec_path = os.path.join(_DIR_APP, "packaging", "windows", "debreate.spec")
    with open(spec_path, "r", encoding="utf-8") as spec_file:
      spec = spec_file.read()
    self.assertIn('contents_directory="."', spec)
    self.assertIn('HELPERS["projectModules"]()', spec)

  def test_wsl_setup_does_not_silently_install_a_distro(self):
    script_path = os.path.join(_DIR_APP, "packaging", "windows", "configure-wsl.cmd")
    with open(script_path, "r", encoding="utf-8") as script_file:
      script = script_file.read()
    self.assertIn("echo   wsl --install -d %DISTRO%", script)
    self.assertNotIn("\nwsl --install", script)
    self.assertIn("build-essential dpkg-dev fakeroot lintian", script)

    docs_path = os.path.join(_DIR_APP, "docs", "windows-wsl.md")
    with open(docs_path, "r", encoding="utf-8") as docs_file:
      docs = docs_file.read()
    self.assertIn("Las demás funciones Debian todavía no están migradas a WSL", docs)


def init():
  """Run this module with Debreate's test harness."""
  loader = unittest.TestLoader()
  suite = loader.loadTestsFromModule(sys.modules[__name__])
  runner = unittest.TextTestRunner(verbosity=1)
  result = runner.run(suite)
  return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
  unittest.main(verbosity=2)
