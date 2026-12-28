# ****************************************************
# * Copyright © 2026 - Esteban Manuel Navas Martin   *
# ****************************************************
# * This software is licensed under the MIT license. *
# * See: LICENSE.txt for details.                    *
# ****************************************************

## Source package generation for Debreate.
#
#  Builds a Debian source package (.dsc, .tar.gz/.orig.tar.*+.debian.tar.*,
#  .changes) from the data of the wizard pages, using the standard tools
#  (dpkg-buildpackage/dpkg-source) and validating with lintian.
#
#  @module dbr.sourcebuild

import email.utils as email_utils
import os
import re
import shutil
import subprocess
import threading
import time

from dbr import wsl
from libdbr.logger import Logger


__logger = Logger(__name__)

## Build helper debhelper compatibility level
DH_COMPAT = "13"

## Matches a valid Debian changelog heading, e.g. 'pkg (1.0) unstable; urgency=medium'
CHANGELOG_HEADING = re.compile(r"^\S+ \([^)]+\) \S+; urgency=\S+")

## Matches a nearly valid heading (extra spaces, missing distribution),
## e.g. 'pkg (1.0) ; urgency=low'. Rebuilt canonically from wizard data.
CHANGELOG_HEADING_LOOSE = re.compile(r"^\S+\s*\([^)]*\)\s*(?:\S+\s+)?;\s*urgency=\S+")

## Rules template (nothing to compile; dh handles install via debian/install)
RULES_TEMPLATE = """#!/usr/bin/make -f

%:
\tdh $@

# Nothing to build; package ships pre-built files installed via debian/install
override_dh_auto_build:

override_dh_auto_test:
"""


## Distribution codenames that may appear as a '~codename' suffix in package
#  versions (e.g. debreate_1.4~noble_all.deb). Must match the distribution
#  lists in wizbin/source_ppa.py.
DISTRIBUTION_CODENAMES = (
    "unstable", "trixie", "bookworm", "bullseye",
    "devel", "ubuntu", "resolute", "questing", "plucky", "oracular",
    "noble", "jammy", "focal", "bionic",
    )


## Strips a trailing '~codename' suffix from a package version.
#
#  When a package that already carries a '~codename' version suffix (e.g.
#  '1.4~noble', from debreate_1.4~noble_all.deb) is used as the base to create
#  a new package, the project file, source package and binary package must be
#  derived from the BASE version ('1.4' in the example); the selected target
#  distribution adds its own '~codename' suffix. A '~xxx' suffix that is not
#  a known codename (e.g. '1.4~beta1') is left untouched.
def stripVersionCodename(version):
  base, sep, suffix = version.rpartition("~")

  if sep and suffix.lower() in DISTRIBUTION_CODENAMES:
    return base

  return version


## Extracts a rebuild revision from a version with a '~codename<rev>' suffix.
#
#  A trailing digit run after a '~codename' suffix is the rebuild revision
#  ('3.22~noble1' -> 1, '3.22~noble' -> 0). Any other version ('3.22',
#  '1.4~beta1') has no revision yet (0).
def getVersionRevision(version):
  base, sep, suffix = version.rpartition("~")

  if sep:
    revision = re.search(r"^([a-z]+?)(\d*)$", suffix, flags=re.IGNORECASE)

    if revision and revision.group(1).lower() in DISTRIBUTION_CODENAMES:
      if revision.group(2):
        return int(revision.group(2))

      return 0

  return 0


## Extracts the distribution codename from a version '~codename' suffix.
#
#  '1.4~noble' -> 'noble', '3.22~noble1' -> 'noble'. A '~xxx' suffix that
#  is not a known codename (e.g. '1.4~beta1') yields None, as does a
#  version without any '~' suffix.
#
#  @param version
#    \b \e str : Package version (e.g. '1.4~noble').
#  @return
#    \b \e str or None : Codename (lowercased) or None.
def extractVersionCodename(version):
  base, sep, suffix = version.rpartition("~")

  if sep:
    match = re.search(r"^([a-z]+?)(\d*)$", suffix, flags=re.IGNORECASE)

    if match and match.group(1).lower() in DISTRIBUTION_CODENAMES:
      return match.group(1).lower()

  return None


## Computes the target version for a distribution, with a rebuild revision.
#
#  The version base is stripped of any '~codename<revision>' suffix; the
#  target distribution is appended as '~<distribution><rev>' where <rev>
#  is the source version's revision plus one (1 when the source carries
#  no revision number). Distributions in \c unsuffixed (default: the PPA
#  rule 'unstable'/'ubuntu') keep the plain base version, like before.
#
#  @param version
#    \b \e str : Source package version (e.g. '3.24~jammy', '3.22~noble1').
#  @param distribution
#    \b \e str : Target distribution/series (e.g. 'trixie', 'noble').
#  @param unsuffixed
#    \b \e tuple : Distributions that keep the plain base version.
#  @return
#    \b \e str : Target version (e.g. '3.24~trixie1', '3.22~trixie2').
def targetVersionWithRevision(version, distribution, unsuffixed=("unstable", "ubuntu")):
  base = stripVersionCodename(stripVersionRevision(version))

  if not distribution or distribution in unsuffixed:
    return base

  revision = getVersionRevision(version) + 1

  return "{}~{}{}".format(base, distribution, revision)


## Strips a '~codename<revision>' suffix from a package version.
#
#  Both '3.22~noble' and '3.22~noble1' reduce to the base '3.22'. A '~xxx'
#  suffix that is not a known codename plus digits (e.g. '1.4~beta1') is
#  left untouched.
def stripVersionRevision(version):
  base, sep, suffix = version.rpartition("~")

  if sep:
    stripped = re.search(r"^([a-z]+?)(\d*)$", suffix, flags=re.IGNORECASE)

    if stripped and stripped.group(1).lower() in DISTRIBUTION_CODENAMES:
      return base

  return version


## Runs an external command while keeping the progress dialog alive.
#
#  A blocking subprocess.run leaves the progress gauge frozen for the whole
#  duration of the command; this runs the command via Popen and pulses the
#  dialog (with event yielding) until it finishes.
#
#  @param progress
#    \b \e string : Progress dialog with \c Pulse() (and optional \c Update()), or \c None.
#  @param args
#    \b \e list : Command + arguments.
#  @param cwd
#    \b \e string : Working directory for the command.
#  @return
#    \b \e tuple : (returncode, combined stdout+stderr text)
def runWithProgress(progress, args, cwd=None, use_wsl=False):
  popen = wsl.popen if use_wsl else subprocess.Popen
  proc = popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=cwd)

  output_reader = []

  def readOutput():
    try:
      output_reader.append(proc.stdout.read() or b"")
    except OSError:
      output_reader.append(b"")

  reader_thread = threading.Thread(target=readOutput, daemon=True)
  reader_thread.start()

  app = None

  if progress:
    try:
      import wx
      app = wx.GetApp()

    except Exception:
      app = None

  # Always wait for the child: without this loop the process was only
  # waited on when a progress dialog was given, leaving 'returncode' as
  # None (a falsy value) whenever progress was None
  while proc.poll() is None:
    if progress:
      try:
        progress.Pulse()

        if app:
          app.Yield(True)

      except Exception:
        progress = None

    time.sleep(0.08)

  reader_thread.join()
  proc.stdout.close()
  output = output_reader[0] if output_reader else b""

  return proc.returncode, output.decode("utf-8", "replace")


## Formats a valid Debian changelog from free-form text.
#
#  The Changelog page accepts free-form text (valid for a binary package's
#  DEBIAN/changelog), but a source package requires the strict Debian
#  changelog format. If the text already starts with a valid heading it is
#  used as-is; otherwise a complete entry is synthesized from the Control
#  page data with the user text as the entry body.
#
#  @param changelog_text
#    \b \e string : Text as typed on the Changelog page.
#  @param package
#    \b \e string : Package name.
#  @param version
#    \b \e string : Package version.
#  @param maintainer
#    \b \e string : Maintainer name.
#  @param email
#    \b \e string : Maintainer email.
#  @return
#    \b \e tuple : (changelog_text, synthesized) — the formatted changelog
#    and whether it had to be synthesized.
def formatChangelog(changelog_text, package, version, maintainer, email, distribution="unstable"):
  text = changelog_text.strip()
  lines = text.splitlines()
  first_line = lines[0] if lines else ""

  # A strictly valid heading is used as-is
  if CHANGELOG_HEADING.match(first_line):
    return (changelog_text, False)

  # A nearly valid heading (hand-typed) is rebuilt canonically; its
  # version/distribution are replaced by the wizard's package data
  if CHANGELOG_HEADING_LOOSE.match(first_line):
    body_src = lines[1:]

  else:
    body_src = lines

  # Normalize the body: hand-typed bullets and signature lines become
  # proper entry bullets, since the trailer is regenerated below
  body_lines = []

  for line in body_src:
    stripped = line.strip()

    if not stripped:
      body_lines.append("")
      continue

    # Drop a hand-typed signature line, e.g. ' -- Name <email>  date'
    if stripped.startswith("--"):
      continue

    # Collapse redundant leading bullets from hand-typed entries
    while stripped.startswith("*"):
      stripped = stripped[1:].lstrip()

    if stripped:
      body_lines.append("  * {}".format(stripped))

  # Trim empty lines around the body
  while body_lines and not body_lines[-1]:
    body_lines.pop()

  while body_lines and not body_lines[0]:
    body_lines.pop(0)

  if not body_lines:
    body_lines.append("  * Initial release.")

  trailer = " -- {} <{}>  {}".format(maintainer, email, email_utils.formatdate(localtime=True))

  entry = "{} ({}) {}; urgency=medium\n\n{}\n\n{}\n".format(
      package, version, distribution, "\n".join(body_lines), trailer)

  return (entry, True)


## Parses a binary control file text into an ordered dict.
#
#  Multi-line values (e.g. Description) are preserved with leading space.
#
#  @param ctrl_text
#    \b \e string : Control file text (as produced by the Control page).
#  @return
#    \b \e dict : Field name -> value.
def parseControl(ctrl_text):
  fields = {}
  current = None
  for line in ctrl_text.splitlines():
    if not line.strip():
      continue
    if line[:1] not in (" ", "\t"):
      if ":" in line:
        name, value = line.split(":", 1)
        current = name.strip()
        fields[current] = value.strip()
    elif current:
      fields[current] += "\n{}".format(line)
  return fields


## Formats the Debian source control file.
#
#  Composes a source stanza (Source, Section, Priority, Maintainer,
#  Build-Depends, Standards-Version, Homepage) plus the binary stanza taken
#  from the wizard's control data.
#
#  @param ctrl_fields
#    \b \e dict : Parsed control fields from the Control page.
#  @return
#    \b \e string : Source control file text.
def formatSourceControl(ctrl_fields):
  package = ctrl_fields.get("Package", "")
  section = ctrl_fields.get("Section", "utils")
  priority = ctrl_fields.get("Priority", "optional")
  maintainer = ctrl_fields.get("Maintainer", "")
  homepage = ctrl_fields.get("Homepage")

  lines = [
      "Source: {}".format(package),
      "Section: {}".format(section),
      "Priority: {}".format(priority),
      "Maintainer: {}".format(maintainer),
      "Build-Depends: debhelper (>= {})".format(DH_COMPAT),
      "Standards-Version: 4.6.2",
      ]

  if homepage:
    lines.append("Homepage: {}".format(homepage))

  # *** Binary package stanza *** #
  lines.append("")
  lines.append("Package: {}".format(package))

  arch = ctrl_fields.get("Architecture", "all")
  lines.append("Architecture: {}".format(arch))

  depends = ctrl_fields.get("Depends")
  if depends:
    lines.append("Depends: ${{misc:Depends}}, {}".format(depends))

  else:
    lines.append("Depends: ${misc:Depends}")

  description = ctrl_fields.get("Description", "")
  lines.append("Description: {}".format(description))

  return "\n".join(lines) + "\n"


## Builds the source package.
#
#  Collects data from the wizard pages, creates a temporary source tree with
#  a complete 'debian/' directory, stages the files from the Files page and
#  runs 'dpkg-buildpackage -S -us -uc'. Optionally runs lintian on the
#  resulting .changes.
#
#  @param output_dir
#    \b \e string : Directory where the source artifacts are written.
#  @param native
#    \b \e bool : \c True for '3.0 (native)', \c False for '3.0 (quilt)'.
#  @param upstream_dir
#    \b \e string : Upstream source directory (quilt only).
#  @param progress
#    Progress dialog instance with an \c Update(percent, message) method, or
#    \c None for no progress reporting.
#  @return
#    \b \e tuple : (changes_file, lintian_output, build_output, warnings)
def buildSourcePackage(output_dir, native=True, upstream_dir=None, progress=None, distribution="unstable", version_suffix=""):
  import wx

  import dbr.language
  import ui.app

  from libdebreate.ident import inputid
  from libdebreate.ident import pgid
  from ui.helper import GetField

  GT = dbr.language.GT

  def UpdateProgress(percent, message):
    if progress:
      wx.GetApp().Yield()
      progress.Update(percent, message)

  # *** Tool checks *** #

  cmd_dpkg_buildpackage = __getExecutable("dpkg-buildpackage")
  if not cmd_dpkg_buildpackage:
    raise RuntimeError(GT("Missing required tool: dpkg-buildpackage (install the 'dpkg-dev' package)"))

  # *** Collect data from pages *** #

  UpdateProgress(1, GT("Collecting package information"))

  pg_control = ui.app.getPage(pgid.CONTROL)
  fld_package = GetField(pg_control, inputid.PACKAGE)
  fld_version = GetField(pg_control, inputid.VERSION)

  package = fld_package.GetValue().strip()
  version = fld_version.GetValue().strip()
  package = "-".join(package.split())
  # Strip a '~codename' suffix (e.g. from an imported debreate_1.4~noble);
  # the target distribution adds its own suffix
  version = stripVersionCodename("".join(version.split())) + version_suffix

  if not package or not version:
    raise RuntimeError(GT("Package name and version are required (Control page)"))

  ctrl_fields = parseControl(pg_control.Get())

  # Changelog: (target, text) — free-form on the page; a source package
  # needs the strict Debian format, so it is validated/synthesized below
  pg_changelog = ui.app.getPage(pgid.CHANGELOG)
  changelog_data = pg_changelog.Get()
  changelog_text = changelog_data[1]
  if not changelog_text.strip():
    raise RuntimeError(GT("Changelog text is required (Changelog page)"))

  fld_maintainer = GetField(pg_control, inputid.MAINTAINER)
  fld_email = GetField(pg_control, inputid.EMAIL)
  changelog_text, changelog_synthesized = formatChangelog(changelog_text,
      package, version, fld_maintainer.GetValue().strip(), fld_email.GetValue().strip(),
      distribution=distribution)

  # dpkg-buildpackage takes the version from debian/changelog: seal the
  # heading with the wizard's version and distribution even when the page
  # text already starts with a valid heading of a previous version
  cl_lines = changelog_text.split("\n")
  cl_index = 0

  while cl_index < len(cl_lines) and not cl_lines[cl_index].strip():
    cl_index += 1

  cl_head = cl_lines[cl_index].strip() if cl_index < len(cl_lines) else ""

  if CHANGELOG_HEADING.match(cl_head) or CHANGELOG_HEADING_LOOSE.match(cl_head):
    cl_urgency = re.search(r"urgency=(\S+)", cl_head)
    cl_sealed = "{} ({}) {}; urgency={}".format(
        package, version, distribution, cl_urgency.group(1) if cl_urgency else "medium")
    changelog_text = "\n".join([cl_sealed] + cl_lines[cl_index + 1:]).lstrip("\n")

  # Scripts: {filename: content}
  scripts = ui.app.getPage(pgid.SCRIPTS).Get()

  # Copyright: text or None
  copyright_text = ui.app.getPage(pgid.COPYRIGHT).Get()

  copyright_missing = not copyright_text

  # Files: list of lines 'src -> filename -> dest'; 'src' ends with '*' if
  # the file is executable (same format as the binary build)
  pg_files = ui.app.getPage(pgid.FILES)
  files_data = pg_files.Get() if pg_files.IsOkay() else ()

  # *** Source tree *** #

  UpdateProgress(5, GT("Preparing source tree"))

  tree_name = "{}-{}".format(package, version) if not native else "{}_{}".format(package, version)

  # Group all build artifacts in a dedicated subdirectory
  pkg_dir = os.path.join(output_dir, "{}_{}_source".format(package, version))
  if os.path.isdir(pkg_dir):
    shutil.rmtree(pkg_dir)
  os.makedirs(pkg_dir)

  tree_dir = os.path.join(pkg_dir, tree_name)

  if os.path.isdir(tree_dir):
    shutil.rmtree(tree_dir)

  if not native and upstream_dir and os.path.isdir(upstream_dir):
    shutil.copytree(upstream_dir, tree_dir, symlinks=True)
  else:
    os.makedirs(tree_dir)

  DIR_debian = os.path.join(tree_dir, "debian")
  os.makedirs(DIR_debian)

  # *** debian/ files *** #

  UpdateProgress(15, GT("Writing debian/control"))

  fileio_writeFile(os.path.join(DIR_debian, "control"), formatSourceControl(ctrl_fields))

  fileio_writeFile(os.path.join(DIR_debian, "changelog"), changelog_text)

  # Maintainer scripts (postinst, prerm, ...) are shipped in debian/
  for filename, content in scripts.items():
    UpdateProgress(20, GT("Writing debian/{}".format(filename)))
    script_path = os.path.join(DIR_debian, filename)
    fileio_writeFile(script_path, content)
    os.chmod(script_path, 0o755)

  if copyright_text:
    UpdateProgress(30, GT("Writing debian/copyright"))
    fileio_writeFile(os.path.join(DIR_debian, "copyright"), copyright_text)

  UpdateProgress(35, GT("Writing debian/rules"))

  rules_path = os.path.join(DIR_debian, "rules")
  fileio_writeFile(rules_path, RULES_TEMPLATE)
  os.chmod(rules_path, 0o755)

  fileio_writeFile(os.path.join(DIR_debian, "compat"), DH_COMPAT)

  os.makedirs(os.path.join(DIR_debian, "source"))
  source_format = "3.0 (native)" if native else "3.0 (quilt)"
  fileio_writeFile(os.path.join(DIR_debian, "source", "format"), source_format)

  # *** Stage files & debian/install *** #

  UpdateProgress(45, GT("Staging files"))

  install_lines = []
  warnings = []

  # Note: the Changelog page accepts free-form text by design; the strict
  # Debian entry synthesized from it is the expected output, not a warning

  if copyright_missing:
    warnings.append(GT("No copyright provided; consider filling the Copyright page to silence lintian"))

  for FILE in files_data:
    # Line format from the Files page: 'src -> filename -> dest'
    file_defs = FILE.split(" -> ")
    if len(file_defs) < 3:
      continue

    f_src = file_defs[0]
    f_name = file_defs[1]
    # Absolute destinations ('/usr/bin') would escape the package tree
    # (os.path.join discards the first argument for absolute paths), so
    # they are always normalized to tree-relative paths
    f_dest = file_defs[2].strip().strip("/")

    executable = f_src.endswith("*")
    if executable:
      f_src = f_src[:-1]

    try:
      target_dir = os.path.join(tree_dir, f_dest)
      target_path = os.path.join(target_dir, f_name)

      if not os.path.isdir(target_dir):
        os.makedirs(target_dir)

      if os.path.islink(f_src):
        os.symlink(os.readlink(f_src), target_path)
      elif os.path.isdir(f_src):
        shutil.copytree(f_src, target_path, symlinks=True)
      else:
        try:
          shutil.copy(f_src, target_path)

        except PermissionError:
          # Unreadable source (e.g. a root-only file reached through a
          # symlinked directory): stage a symlink to the resolved target
          # instead of skipping the file with a warning
          os.symlink(os.path.realpath(f_src), target_path)

      # Don't chmod symlinks: would follow the link and touch its target
      if executable and not os.path.islink(target_path):
        os.chmod(target_path, 0o755)

      # dh_install copies from the source tree root
      if f_dest:
        install_lines.append("{}/{}".format(f_dest, f_name))

      else:
        install_lines.append(f_name)

    except OSError as e:
      # Skip unreadable/copyable files instead of aborting the build
      warnings.append(GT("Could not stage {}: {}").format(f_src, e))

  if install_lines:
    fileio_writeFile(os.path.join(DIR_debian, "install"), "\n".join(install_lines) + "\n")

  # *** Build the source package *** #

  UpdateProgress(60, GT("Running dpkg-buildpackage"))

  returncode, build_output = runWithProgress(progress,
      [cmd_dpkg_buildpackage, "-S", "-us", "-uc"], cwd=tree_dir)

  if returncode != 0:
    raise RuntimeError(GT("dpkg-buildpackage failed:\n\n{}").format(build_output))

  UpdateProgress(85, GT("Running lintian"))

  # *** Lintian (optional) *** #

  changes_file = os.path.join(pkg_dir, "{}_{}_source.changes".format(package, version))
  lintian_output = ""

  cmd_lintian = __getExecutable("lintian")
  if cmd_lintian and os.path.isfile(changes_file):
    result = subprocess.run(
        [cmd_lintian, changes_file],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        )
    lintian_output = result.stdout.decode("utf-8", "replace")
  else:
    lintian_output = GT("lintian not available; skipped")

  UpdateProgress(100, GT("Done"))

  return (changes_file, lintian_output, build_output, warnings,)


## Retrieves an executable path via libdbr.paths, with caching.
def __getExecutable(cmd):
  from libdbr import paths
  return paths.getExecutable(cmd)


## Small local wrapper so this module does not depend on fileio at import time.
def fileio_writeFile(filepath, content):
  from libdbr import fileio
  fileio.writeFile(filepath, content)
