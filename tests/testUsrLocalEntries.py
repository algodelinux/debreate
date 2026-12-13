# Tests for dbr/debrebuild.py: /usr/local files detection.
#
#  Debian policy 10.1 forbids packages installing into '/usr/local'; the
#  source rebuild stages them unchanged and only warns in the log.

import os
import shutil
import tempfile

import dbr.debrebuild as debrebuild


def init():
  tmp = tempfile.mkdtemp(prefix="testusrlocal_")

  try:
    # Case 1: a tree without /usr/local files
    os.makedirs(os.path.join(tmp, "DEBIAN"))
    os.makedirs(os.path.join(tmp, "usr", "bin"))
    open(os.path.join(tmp, "usr", "bin", "tool"), "w").write("x")
    open(os.path.join(tmp, "DEBIAN", "control"), "w").write("Package: t\n")

    assert debrebuild._findUsrLocalEntries(tmp) == [], "Case 1 failed"

    # Case 2: a pkgsync-like tree with a file in /usr/local/bin
    os.makedirs(os.path.join(tmp, "usr", "local", "bin"))
    open(os.path.join(tmp, "usr", "local", "bin", "appindicator.py"), "w").write("x")
    os.makedirs(os.path.join(tmp, "usr", "local", "share", "app"))

    found = debrebuild._findUsrLocalEntries(tmp)
    assert found == ["usr/local/bin/appindicator.py"], "Case 2 failed"

    # Case 3: an empty /usr/local tree has no files to report
    os.remove(os.path.join(tmp, "usr", "local", "bin", "appindicator.py"))
    assert debrebuild._findUsrLocalEntries(tmp) == [], "Case 3 failed"

    # Case 4: a directory named 'local' outside 'usr' must not match
    shutil.rmtree(os.path.join(tmp, "usr", "local"))
    os.makedirs(os.path.join(tmp, "opt", "local"))
    open(os.path.join(tmp, "opt", "local", "file"), "w").write("x")

    assert debrebuild._findUsrLocalEntries(tmp) == [], "Case 4 failed"
  finally:
    shutil.rmtree(tmp, ignore_errors=True)
