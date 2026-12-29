"""Regression tests for source actions in the File menu."""

import ast
import os
import sys
import unittest

_DIR_TESTS = os.path.dirname(os.path.realpath(__file__))
_DIR_APP = os.path.dirname(_DIR_TESTS)


def _parse(relative_path):
  path = os.path.join(_DIR_APP, *relative_path.split("/"))
  with open(path, "r", encoding="utf-8") as source_file:
    return ast.parse(source_file.read(), filename=path)


def _method(tree, class_name, method_name):
  class_node = next(node for node in tree.body
      if isinstance(node, ast.ClassDef) and node.name == class_name)
  return next(node for node in class_node.body
      if isinstance(node, ast.FunctionDef) and node.name == method_name)


def _attribute(node, value_name=None):
  if not isinstance(node, ast.Attribute):
    return None
  if value_name is not None and not isinstance(node.value, ast.Name):
    return None
  if value_name is not None and node.value.id != value_name:
    return None
  return node.attr


class TestFileMenu(unittest.TestCase):
  def test_source_menu_ids_exist(self):
    tree = _parse("lib/libdebreate/ident.py")
    init = _method(tree, "MenuId", "__init__")
    assigned = {_attribute(target, "self") for node in ast.walk(init)
        if isinstance(node, ast.Assign) for target in node.targets}

    self.assertTrue({"SRCRETARGET", "SRCUPLOAD"}.issubset(assigned))

  def test_file_menu_contains_source_actions_in_order(self):
    tree = _parse("ui/menu.py")
    create_menu_bar = next(node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "createMenuBar")
    assignment = next(node for node in ast.walk(create_menu_bar)
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "mitems_file"
          for target in node.targets))
    items = [item for item in assignment.value.elts if isinstance(item, ast.Tuple)]
    item_ids = [_attribute(item.elts[0], "menuid") for item in items]

    for item_id in ("SRCRETARGET", "SRCUPLOAD"):
      self.assertIn(item_id, item_ids)
    self.assertLess(item_ids.index("SRCRETARGET"), item_ids.index("SRCIMPORT"))
    self.assertLess(item_ids.index("SRCIMPORT"), item_ids.index("SRCUPLOAD"))

    labels = {item_id: item.elts[1].args[0].value
        for item, item_id in zip(items, item_ids)
        if item_id in ("SRCRETARGET", "SRCUPLOAD")}
    self.assertEqual(labels, {
        "SRCRETARGET": "Copy source",
        "SRCUPLOAD": "Upload to PPA",
        })

  def test_menu_events_open_the_corresponding_pages(self):
    tree = _parse("ui/main.py")
    init = _method(tree, "MainWindow", "__init__")
    bindings = {}
    for node in ast.walk(init):
      if not isinstance(node, ast.Call) or _attribute(node.func) != "Bind":
        continue
      if len(node.args) < 2:
        continue
      handler = _attribute(node.args[1], "self")
      item_id = next((_attribute(keyword.value, "menuid")
          for keyword in node.keywords if keyword.arg == "id"), None)
      if handler and item_id:
        bindings[item_id] = handler

    self.assertEqual(bindings.get("SRCRETARGET"), "OnSourceRetarget")
    self.assertEqual(bindings.get("SRCUPLOAD"), "OnSourceUpload")

    for handler, page_id in (("OnSourceRetarget", "SOURCE_RETARGET"),
        ("OnSourceUpload", "SOURCE_UPLOAD")):
      with self.subTest(handler=handler):
        method = _method(tree, "MainWindow", handler)
        shown_pages = [_attribute(node.args[0], "pgid")
            for node in ast.walk(method) if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "ShowPage"
            and isinstance(node.func.value, ast.Attribute)
            and node.func.value.attr == "Wizard"]
        self.assertIn(page_id, shown_pages)


def init():
  """Run this module with Debreate's test harness."""
  loader = unittest.TestLoader()
  suite = loader.loadTestsFromModule(sys.modules[__name__])
  runner = unittest.TextTestRunner(verbosity=1)
  result = runner.run(suite)
  return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
  unittest.main(verbosity=2)
