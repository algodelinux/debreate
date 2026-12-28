# Tests for dbr/debrebuild.py: the project file's changelog must be
# sealed with the target distribution's version.
#
#  writeProjectFile used to prefer the raw changelog shipped inside the
#  binary, so the per-distribution project files (.dbp) kept the
#  original version in their <<CHANGELOG>> section.

import os
import shutil
import tempfile

import wx_stub as _wx_stub
import dbr.debrebuild as debrebuild


def init():
  tmp = tempfile.mkdtemp(prefix="testchangelogseal_")

  # Write the project file next to the staged tree (as when no project
  # directory is configured)
  getdir_orig = debrebuild.GetProjectDir
  debrebuild.GetProjectDir = lambda: None

  try:
    unpack_dir = os.path.join(tmp, "unpack")
    tree_dir = os.path.join(tmp, "testpkg_1.0~noble")
    os.makedirs(unpack_dir)
    os.makedirs(tree_dir)

    ctrl = {
        "Package": "testpkg",
        "Version": "1.0",
        "Section": "utils",
        "Priority": "optional",
        "Architecture": "all",
        "Maintainer": "Test <test@example.com>",
        "Description": "Test package",
        }

    shipped = "testpkg (1.0) unstable; urgency=medium\n\n  * Original entry.\n"
    sealed = "testpkg (1.0~noble) noble; urgency=medium\n\n  * Original entry.\n"

    project_path = debrebuild.writeProjectFile(
        unpack_dir, tree_dir, "testpkg", "1.0", ctrl, shipped, sealed)

    assert os.path.isfile(project_path), "project file was not written"

    with open(project_path, "r", encoding="utf-8") as f:
      project_text = f.read()

    # The <<CHANGELOG>> section carries the sealed heading
    assert "testpkg (1.0~noble) noble; urgency=medium" in project_text, "sealed heading missing"

    # The raw shipped heading is not used anymore
    assert "testpkg (1.0) unstable" not in project_text, "raw heading still present"
  finally:
    debrebuild.GetProjectDir = getdir_orig
    shutil.rmtree(tmp, ignore_errors=True)
