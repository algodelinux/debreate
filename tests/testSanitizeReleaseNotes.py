"""Tests for release notes Markdown sanitization."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_DIR_TESTS = os.path.dirname(os.path.realpath(__file__))
_DIR_APP = os.path.dirname(_DIR_TESTS)
sys.path.insert(0, _DIR_APP)

from scripts.sanitize_release_notes import main, sanitize_release_notes


class TestSanitizeReleaseNotes(unittest.TestCase):
  def test_strips_outer_markdown_fence(self):
    text = "```markdown\n# v2.12.1\n\n- Fix: example\n```\n"
    self.assertEqual(sanitize_release_notes(text), "# v2.12.1\n\n- Fix: example\n")

  def test_strips_outer_plain_fence(self):
    text = "```\n# v2.12.1\n```\n"
    self.assertEqual(sanitize_release_notes(text), "# v2.12.1\n")

  def test_preserves_internal_code_fences(self):
    text = "```markdown\n# Title\n\n```bash\nmake test\n```\n```\n"
    expected = "# Title\n\n```bash\nmake test\n```\n"
    self.assertEqual(sanitize_release_notes(text), expected)

  def test_preserves_unfenced_text(self):
    text = "# Title\n\n```bash\nmake test\n```\n"
    self.assertEqual(sanitize_release_notes(text), text)

  def test_cli_preserves_crlf_without_outer_fence(self):
    with tempfile.TemporaryDirectory(prefix="debreate-notes-test-") as temp_dir:
      path = Path(temp_dir) / "notes.md"
      original = b"# Title\r\n\r\n- Change\r\n"
      path.write_bytes(original)
      with mock.patch.object(sys, "argv", ["sanitize_release_notes.py", str(path)]):
        main()
      self.assertEqual(path.read_bytes(), original)

  def test_preserves_unmatched_fence(self):
    text = "```markdown\n# Title\n"
    self.assertEqual(sanitize_release_notes(text), text)

  def test_preserves_empty_fenced_text(self):
    text = "```markdown\n```"
    self.assertEqual(sanitize_release_notes(text), text)


def init():
  """Run this module with Debreate's test harness."""
  loader = unittest.TestLoader()
  suite = loader.loadTestsFromModule(sys.modules[__name__])
  runner = unittest.TextTestRunner(verbosity=1)
  result = runner.run(suite)
  return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
  unittest.main(verbosity=2)
