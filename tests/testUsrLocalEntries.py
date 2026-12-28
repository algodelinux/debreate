# Tests for dbr/debrebuild.py: /usr/local files detection.
#
#  Debian policy 10.1 forbids packages installing into '/usr/local'; the
#  source rebuild stages them unchanged and only warns in the log.

import os
import shutil
import tempfile

import wx_stub as _wx_stub
import dbr.debrebuild as debrebuild


def init():
  tmp = tempfile.mkdtemp(prefix="testusrlocal_")

  try:
    # Case 1: a tree without /usr/local files
    os.makedirs(os.path.join(tmp, "DEBIAN"))
    os.makedirs(os.path.join(tmp, "usr", "bin"))
    with open(os.path.join(tmp, "usr", "bin", "tool"), "w") as fh:
      fh.write("x")
    with open(os.path.join(tmp, "DEBIAN", "control"), "w") as fh:
      fh.write("Package: t\n")

    assert debrebuild._findUsrLocalEntries(tmp) == [], "Case 1 failed"

    # Case 2: a pkgsync-like tree with a file in /usr/local/bin
    os.makedirs(os.path.join(tmp, "usr", "local", "bin"))
    with open(os.path.join(tmp, "usr", "local", "bin", "appindicator.py"), "w") as fh:
      fh.write("x")
    os.makedirs(os.path.join(tmp, "usr", "local", "share", "app"))

    found = debrebuild._findUsrLocalEntries(tmp)
    assert found == ["usr/local/bin/appindicator.py"], "Case 2 failed"

    # Case 3: an empty /usr/local tree has no files to report
    os.remove(os.path.join(tmp, "usr", "local", "bin", "appindicator.py"))
    assert debrebuild._findUsrLocalEntries(tmp) == [], "Case 3 failed"

    # Case 4: a directory named 'local' outside 'usr' must not match
    shutil.rmtree(os.path.join(tmp, "usr", "local"))
    os.makedirs(os.path.join(tmp, "opt", "local"))
    with open(os.path.join(tmp, "opt", "local", "file"), "w") as fh:
      fh.write("x")

    assert debrebuild._findUsrLocalEntries(tmp) == [], "Case 4 failed"
  finally:
    shutil.rmtree(tmp, ignore_errors=True)
