"""Regression tests for the About dialog links."""

import ast
import os
import sys
import unittest

_DIR_TESTS = os.path.dirname(os.path.realpath(__file__))
_DIR_APP = os.path.dirname(_DIR_TESTS)


def _getOnAbout():
  main_path = os.path.join(_DIR_APP, "ui", "main.py")
  with open(main_path, "r", encoding="utf-8") as main_file:
    tree = ast.parse(main_file.read(), filename=main_path)

  main_class = next(node for node in tree.body
      if isinstance(node, ast.ClassDef) and node.name == "MainWindow")
  return next(node for node in main_class.body
      if isinstance(node, ast.FunctionDef) and node.name == "OnAbout")


class TestAboutLinks(unittest.TestCase):
  def test_only_github_project_link_remains(self):
    on_about = _getOnAbout()
    set_websites = next(node for node in ast.walk(on_about)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and node.func.attr == "SetWebsites")
    websites = set_websites.args[0]
    labels = [item.elts[0].args[0].value for item in websites.elts]

    self.assertEqual(labels, ["GitHub Project"])


def init():
  """Run this module with Debreate's test harness."""
  loader = unittest.TestLoader()
  suite = loader.loadTestsFromModule(sys.modules[__name__])
  runner = unittest.TextTestRunner(verbosity=1)
  result = runner.run(suite)
  return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
  unittest.main(verbosity=2)
