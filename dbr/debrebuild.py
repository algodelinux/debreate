# ****************************************************
# * Copyright © 2026 - Esteban Manuel Navas Martin   *
# ****************************************************
# * This software is licensed under the MIT license. *
# * See: LICENSE.txt for details.                    *
# ****************************************************

## Rebuild a Debian source package from an already-built binary package.
#
#  A binary .deb contains the complete installed file tree plus the control
#  metadata, so for data/script packages (Debreate's core use case) the
#  source can be reconstructed: unpack the tree, derive a canonical
#  'debian/' directory from the binary control file and let
#  'dpkg-buildpackage -S' produce the .dsc/.changes pair.
#
#  @module dbr.debrebuild

import glob
import gzip
import os
import re
import shutil
import subprocess
import tempfile

from libdbr.logger     import Logger
from libdebreate       import appinfo
from dbr.config         import GetProjectDir
from dbr.language       import GT
from dbr.sourcebuild    import CHANGELOG_HEADING
from dbr.sourcebuild    import CHANGELOG_HEADING_LOOSE
from dbr.sourcebuild    import DH_COMPAT
from dbr.sourcebuild    import RULES_TEMPLATE
from dbr.sourcebuild    import fileio_writeFile
from dbr.sourcebuild    import formatChangelog
from dbr.sourcebuild    import formatSourceControl
from dbr.sourcebuild    import parseControl
from dbr.sourcebuild    import runWithProgress
from dbr.sourcebuild    import getVersionRevision
from dbr.sourcebuild    import stripVersionCodename
from dbr.sourcebuild    import stripVersionRevision

__logger = Logger(__name__)


## Retrieves an executable path via libdbr.paths.
def __getExecutable(cmd):
  from libdbr import paths
  return paths.getExecutable(cmd)


## Splits a Debian Maintainer field into (name, email).
#
#  @param maintainer
#    \b \e string : 'Name <email>' or plain name.
#  @return
#    \b \e tuple : (name, email)
def _splitMaintainer(maintainer):
  matched = re.match(r"^(.*?)\s*<([^>]+)>\s*$", (maintainer or "").strip())

  if matched:
    return (matched.group(1).strip() or "Unknown", matched.group(2))

  return ((maintainer or "").strip() or "Unknown", "unknown@example.com")


## Reads the changelog shipped inside the binary package, if present.
#
#  Debreate-built packages ship usr/share/doc/<pkg>/changelog.gz; it is the
#  authoritative history and is reused as the source changelog.
def _readShippedChangelog(tree_dir, package):
  doc_dir = os.path.join(tree_dir, "usr", "share", "doc", package)

  for name in ("changelog", "changelog.Debian", "changelog.gz", "changelog.Debian.gz"):
    path = os.path.join(doc_dir, name)

    if os.path.isfile(path):
      try:
        if name.endswith(".gz"):
          with gzip.open(path, "rt", encoding="utf-8", errors="replace") as f:
            return f.read()

        with open(path, "r", encoding="utf-8", errors="replace") as f:
          return f.read()

      except OSError as e:
        __logger.warn("could not read shipped changelog {}: {}".format(path, e))

  return None


## Lists files of an unpacked binary installed under 'usr/local'.
#
#  Debian policy 10.1 forbids packages installing into '/usr/local'; dh_usrlocal
#  fails builds that do. The source tree is staged unchanged, so the files
#  are only reported to the log.
#
#  @param unpack_dir
#    \b \e string : Directory where the binary package has been unpacked.
#  @return
#    \b \e list : Sorted relative paths of files under 'usr/local'.
def _findUsrLocalEntries(unpack_dir):
  local_prefix = os.path.join("usr", "local")
  found = []

  for root, dirs, files in os.walk(unpack_dir):
    for name in files:
      rel = os.path.relpath(os.path.join(root, name), unpack_dir)
      if rel.startswith(local_prefix + os.sep):
        found.append(rel.replace(os.sep, "/"))

  return sorted(found)


## Unpacks the binary package and stages a complete native source tree.
#
#  The tree is staged in '<output_dir>/<package>_<version>_source/<pkg>_<ver>'
#  with a derived 'debian/' directory, ready for 'dpkg-buildpackage -S'.
#
#  @param deb_path
#    \b \e string : Path to the binary .deb.
#  @param output_dir
#    \b \e string : Directory where the source tree is staged.
#  @param distribution
#    \b \e string : Target series for the changelog entry.
#  @param progress
#    Progress dialog with an \c Update(percent, message) method, or \c None.
#  @param copyright_text
#    \b \e string : Copyright/license text to use for 'debian/copyright'.
#    Takes priority over the copyright shipped inside the binary.
#  @return
#    \b \e tuple : (tree_dir, package, version, ctrl_fields, project_file)
def prepareSourceFromDeb(deb_path, output_dir, distribution="unstable", progress=None, version_suffix="", copyright_text=None):
  def UpdateProgress(percent, message):
    if progress:
      progress.Update(percent, message)

  deb_path = os.path.abspath(deb_path)

  if not os.path.isfile(deb_path):
    raise RuntimeError(GT("Binary package not found: {}").format(deb_path))

  if not os.path.isdir(output_dir):
    raise RuntimeError(GT("Invalid output directory: {}").format(output_dir))

  # *** Unpack the binary *** #

  UpdateProgress(5, GT("Unpacking binary package"))

  unpack_dir = tempfile.mkdtemp(prefix="debrebuild_")
  result = subprocess.run(("dpkg-deb", "-R", deb_path, unpack_dir),
      stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

  if result.returncode != 0:
    shutil.rmtree(unpack_dir, ignore_errors=True)
    raise RuntimeError(GT("dpkg-deb failed:\n\n{}").format(result.stdout.decode("utf-8", "replace")))

  try:
    # *** Read the binary control *** #

    UpdateProgress(20, GT("Reading package information"))

    ctrl_path = os.path.join(unpack_dir, "DEBIAN", "control")

    if not os.path.isfile(ctrl_path):
      raise RuntimeError(GT("Invalid binary package: no control file found"))

    with open(ctrl_path, "r", encoding="utf-8", errors="replace") as f:
      ctrl_fields = parseControl(f.read())

    package = ctrl_fields.get("Package", "").strip()
    # Strip a '~codename' suffix from the base binary (e.g. '1.4~noble' ->
    # '1.4'); the target distribution adds its own suffix below.
    version_original = ctrl_fields.get("Version", "").strip()
    # Strip any '~codename<revision>' suffix first ('3.22~noble1' ->
    # '3.22'), then a plain '~codename' ('1.4~noble' -> '1.4')
    version_base = stripVersionCodename(stripVersionRevision(version_original))

    # A source package rebuilt from a binary gets a rebuild revision
    # appended after the distribution suffix: '3.22' -> '3.22~noble1',
    # '3.22~noble1' -> '3.22~noble2'. Without the bump Launchpad rejects
    # a re-upload of an already published version.
    version_rev = getVersionRevision(version_original) + 1

    if version_suffix:
      version = "{}{}{}".format(version_base, version_suffix, version_rev)
    else:
      version = version_base

    if not package or not version:
      raise RuntimeError(GT("Invalid control file: missing Package or Version"))

    maintainer, email = _splitMaintainer(ctrl_fields.get("Maintainer"))

    # *** Source changelog *** #

    UpdateProgress(30, GT("Composing changelog"))

    shipped = _readShippedChangelog(unpack_dir, package)

    if shipped:
      changelog_text, _ = formatChangelog(shipped, package, version, maintainer, email,
          distribution=distribution)

    else:
      changelog_text, _ = formatChangelog(
          "Repackaged as source from the binary package {}.".format(os.path.basename(deb_path)),
          package, version, maintainer, email, distribution=distribution)

    # dpkg-buildpackage takes the version from debian/changelog, so the
    # heading must carry the target distribution's version (with suffix).
    # The shipped changelog may begin with blank lines or carry a heading
    # from a previous distribution, so locate the first non-blank line and
    # always seal it with the target version and distribution.
    lines = changelog_text.split("\n")
    head_index = 0

    while head_index < len(lines) and not lines[head_index].strip():
      head_index += 1

    head_line = lines[head_index].strip() if head_index < len(lines) else ""

    if CHANGELOG_HEADING.match(head_line) or CHANGELOG_HEADING_LOOSE.match(head_line):
      urgency = re.search(r"urgency=(\S+)", head_line)
      sealed = "{} ({}) {}; urgency={}".format(
          package, version, distribution, urgency.group(1) if urgency else "medium")
      changelog_text = "\n".join([sealed] + lines[head_index + 1:]).lstrip("\n")

    else:
      __logger.warn("no recognizable changelog heading; using entry as-is")

    # *** Stage the source tree *** #

    UpdateProgress(40, GT("Staging source tree"))

    pkg_dir = os.path.join(output_dir, "{}_{}_source".format(package, version))

    if os.path.isdir(pkg_dir):
      shutil.rmtree(pkg_dir)

    tree_dir = os.path.join(pkg_dir, "{}_{}".format(package, version))
    os.makedirs(tree_dir)

    dir_debian = os.path.join(tree_dir, "debian")
    os.makedirs(dir_debian)

    # Files managed by debhelper; not listed in debian/install
    doc_prefix = os.path.join("usr", "share", "doc", package)
    dh_managed = ("changelog", "changelog.Debian", "changelog.gz",
        "changelog.Debian.gz", "copyright")

    install_lines = []

    for root, dirs, files in os.walk(unpack_dir):
      rel_root = os.path.relpath(root, unpack_dir)

      # Symlinked directories: recreate as symlinks, do not descend
      for d in list(dirs):
        d_src = os.path.join(root, d)

        if os.path.islink(d_src):
          rel = os.path.normpath(os.path.join(rel_root, d))
          d_dst = os.path.join(tree_dir, rel)
          os.makedirs(os.path.dirname(d_dst), exist_ok=True)
          os.symlink(os.readlink(d_src), d_dst)
          install_lines.append(rel)
          dirs.remove(d)

        elif rel_root == "." and d == "DEBIAN":
          dirs.remove(d)

      for f in files:
        f_src = os.path.join(root, f)
        rel = os.path.normpath(os.path.join(rel_root, f))

        # dh_installchangelogs/dh_installdocs regenerate these from debian/
        if os.path.dirname(rel) == doc_prefix and os.path.basename(rel) in dh_managed:
          continue

        f_dst = os.path.join(tree_dir, rel)
        os.makedirs(os.path.dirname(f_dst), exist_ok=True)

        if os.path.islink(f_src):
          os.symlink(os.readlink(f_src), f_dst)

        else:
          try:
            # shutil.copy preserves the executable bit
            shutil.copy(f_src, f_dst)

          except PermissionError:
            # Unreadable source: stage a symlink to the resolved target
            os.symlink(os.path.realpath(f_src), f_dst)

        install_lines.append(rel)

    # Debian policy 10.1 forbids installing into '/usr/local'; dh_usrlocal
    # fails the build on such files. They are staged unchanged and only
    # reported to the log so the user can fix the binary package.
    local_entries = _findUsrLocalEntries(unpack_dir)

    if local_entries:
      __logger.warn("package installs into /usr/local, forbidden by Debian "
          "policy; dh_usrlocal will fail the build: {}".format(", ".join(local_entries)))

    # *** debian/ directory *** #

    UpdateProgress(55, GT("Writing debian directory"))

    fileio_writeFile(os.path.join(dir_debian, "control"), formatSourceControl(ctrl_fields))
    fileio_writeFile(os.path.join(dir_debian, "changelog"), changelog_text)
    fileio_writeFile(os.path.join(dir_debian, "compat"), "{}\n".format(DH_COMPAT))

    # Source format: explicit, so lintian does not warn and dpkg-source
    # does not fall back to the implicit (old) 1.0 format.
    # Same value as the wizard flow (dbr.sourcebuild).
    os.makedirs(os.path.join(dir_debian, "source"), exist_ok=True)
    fileio_writeFile(os.path.join(dir_debian, "source", "format"), "3.0 (native)\n")

    rules_path = os.path.join(dir_debian, "rules")
    fileio_writeFile(rules_path, RULES_TEMPLATE)
    os.chmod(rules_path, 0o755)

    # Copyright: an explicit text (e.g. picked from a license template)
    # takes priority; otherwise prefer the one shipped in the binary
    shipped_copyright = os.path.join(unpack_dir, doc_prefix, "copyright")

    if copyright_text:
      fileio_writeFile(os.path.join(dir_debian, "copyright"), copyright_text)

    elif os.path.isfile(shipped_copyright):
      with open(shipped_copyright, "r", encoding="utf-8", errors="replace") as f:
        fileio_writeFile(os.path.join(dir_debian, "copyright"), f.read())

    else:
      __logger.warn(
          "no copyright file found in the binary package; "
          "debian/copyright will be missing from the source tree")

    if install_lines:
      fileio_writeFile(os.path.join(dir_debian, "install"), "\n".join(install_lines) + "\n")

    # Conffiles, if the binary declared them
    conffiles = os.path.join(unpack_dir, "DEBIAN", "conffiles")

    if os.path.isfile(conffiles):
      shutil.copy(conffiles, os.path.join(dir_debian, "conffiles"))

    # *** Reusable Debreate project file *** #

    UpdateProgress(58, GT("Writing Debreate project file"))

    # The .dbp carries the BASE version, without any '~codename' suffix
    # (neither the one from the source binary nor the target series').
    ctrl_project = dict(ctrl_fields)
    ctrl_project["Version"] = version_base
    project_file = writeProjectFile(
        unpack_dir, tree_dir, package, version_base, ctrl_project, shipped, changelog_text)

    return (tree_dir, package, version, ctrl_fields, project_file)

  finally:
    shutil.rmtree(unpack_dir, ignore_errors=True)


## Composes a Debreate project file (.dbp) from an unpacked binary package.
#
#  The generated file can be reopened with File -> Open Project to modify or
#  rebuild the package from the staged source tree. It is written to the
#  projects directory configured by the user ('projectdir' key in
#  ~/.config/debreate.conf, default '$HOME/Debreate projects').
#
#  @param unpack_dir
#    Directory where the binary package has been unpacked (contains
#    'DEBIAN/' plus the installed files).
#  @param tree_dir
#    Staged source tree; its files are referenced as the sources of the
#    project's file list.
#  @param package
#    Package name (used for the project file name).
#  @param version
#    Package version (informational).
#  @param ctrl_fields
#    Parsed control fields of the binary package.
#  @param shipped_changelog
#    Changelog text shipped inside the binary, or None.
#  @param fallback_changelog
#    Debian-formatted changelog composed during staging; its heading
#    carries the target distribution's version and it takes precedence
#    over the raw shipped text.
#  @return
#    Absolute path to the written project file.
def writeProjectFile(unpack_dir, tree_dir, package, version, ctrl_fields,
    shipped_changelog, fallback_changelog):
  # *** Control section *** #

  ctrl_order = ("Package", "Version", "Section", "Priority", "Architecture",
      "Maintainer", "Homepage", "Essential", "Depends", "Pre-Depends",
      "Recommends", "Suggests", "Enhances", "Conflicts", "Replaces",
      "Provides", "Breaks")

  ctrl_lines = []
  for name in ctrl_order:
    if name not in ctrl_fields:
      continue
    value = ctrl_fields[name].strip()
    if value:
      ctrl_lines.append("{}: {}".format(name, value))

  # 'Description': first line is the synopsis, the rest is long description
  description = ctrl_fields.get("Description", "").strip()

  if description:
    desc_lines = description.split("\n")
    ctrl_lines.append("Description: {}".format(desc_lines[0].strip()))
    ctrl_lines.extend(desc_lines[1:])

  ctrl_section = "<<CTRL>>\n{}<</CTRL>>".format("\n".join(ctrl_lines) + "\n")

  # *** Files section *** #

  file_lines = []
  for root, dirs, files in os.walk(tree_dir):
    # 'debian/' is not part of the installed file list
    if root == tree_dir and "debian" in dirs:
      dirs.remove("debian")

    for fname in sorted(files):
      abs_path = os.path.join(root, fname)
      rel = os.path.relpath(abs_path, tree_dir)
      rel_dir = os.path.dirname(rel)
      target_dir = "/" + rel_dir if rel_dir not in ("", ".") else "/"

      # Executable files are marked with a trailing '*'
      if os.access(abs_path, os.X_OK):
        abs_path = "{}*".format(abs_path)

      file_lines.append("{} -> {} -> {}".format(abs_path, fname, target_dir))

  if file_lines:
    files_section = "<<FILES>>\n1\n{}<</FILES>>".format("\n".join(file_lines) + "\n")
  else:
    files_section = "<<FILES>>\n0\n<</FILES>>"

  # *** Scripts section *** #

  script_names = (("preinst", "PREINST"), ("postinst", "POSTINST"),
      ("prerm", "PRERM"), ("postrm", "POSTRM"))

  script_lines = []
  for sname, stag in script_names:
    s_path = os.path.join(unpack_dir, "DEBIAN", sname)

    if os.path.isfile(s_path):
      with open(s_path, "r", encoding="utf-8", errors="replace") as fin:
        s_body = fin.read().rstrip("\n")

      script_lines.append("<<{}>>\n1\n{}\n<</{}>>".format(stag, s_body, stag))

    else:
      script_lines.append("<<{}>>\n0\n<</{}>>".format(stag, stag))

  scripts_section = "<<SCRIPTS>>\n{}\n<</SCRIPTS>>".format("\n".join(script_lines))

  # *** Changelog section *** #

  # The changelog composed during staging is preferred: its heading is
  # sealed with the target distribution's version ('~<dist>'), while the
  # raw shipped text still carries the original version. This way the
  # project file matches the source package that was just built.
  changelog_text = fallback_changelog or shipped_changelog or ""

  changelog_section = "<<CHANGELOG>>\n<<DEST>>DEFAULT<</DEST>>\n{}<</CHANGELOG>>".format(
      changelog_text.rstrip("\n") + "\n")

  # *** Copyright section (optional) *** #

  copyright_section = None
  cpright_path = os.path.join(unpack_dir, "usr", "share", "doc", package, "copyright")

  if os.path.isfile(cpright_path):
    with open(cpright_path, "r", encoding="utf-8", errors="replace") as fin:
      copyright_section = "<<COPYRIGHT>>\n{}<</COPYRIGHT>>".format(
          fin.read().rstrip("\n") + "\n")

  # *** Menu section (not managed here) *** #

  menu_section = "<<MENU>>\n0\n<</MENU>>"

  sections = ["[DEBREATE-{}]".format(appinfo.getVersionString()),
      ctrl_section, files_section, scripts_section, changelog_section]

  if copyright_section:
    sections.append(copyright_section)

  sections.append(menu_section)

  # Write the project file to the directory configured by the user
  # ('projectdir' in ~/.config/debreate.conf)
  project_dir = GetProjectDir()

  if not project_dir:
    project_dir = os.path.dirname(tree_dir)

  os.makedirs(project_dir, exist_ok=True)

  project_path = os.path.join(project_dir, "{}.dbp".format(package))

  fileio_writeFile(project_path, "\n".join(sections) + "\n")

  return project_path


## Reads the control fields of a binary .deb without unpacking it.
#
#  @param deb_path
#    \b \e string : Path to the binary .deb.
#  @return
#    \b \e dict : Field name -> value (as parsed by parseControl).
def readDebInfo(deb_path):
  if not os.path.isfile(deb_path):
    raise RuntimeError(GT("Binary package not found: {}").format(deb_path))

  result = subprocess.run(("dpkg-deb", "-f", os.path.abspath(deb_path)),
      stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

  output = result.stdout.decode("utf-8", "replace")

  if result.returncode != 0:
    raise RuntimeError(GT("dpkg-deb failed:\n\n{}").format(output))

  return parseControl(output)


## Rebuilds a source package from a binary .deb.
#
#  Same contract as dbr.sourcebuild.buildSourcePackage: stages the source
#  tree, runs 'dpkg-buildpackage -S -us -uc' and optionally lintian.
#
#  @param copyright_text
#    \b \e string : Copyright/license text for 'debian/copyright'; takes
#    priority over the copyright shipped inside the binary.
#  @return
#    \b \e tuple : (changes_file, lintian_output, build_output, warnings, project_file)
def rebuildSourceFromDeb(deb_path, output_dir, distribution="unstable", progress=None, version_suffix="", copyright_text=None):
  def UpdateProgress(percent, message):
    if progress:
      progress.Update(percent, message)

  tree_dir, package, version, _ctrl, project_file = prepareSourceFromDeb(deb_path,
      output_dir, distribution=distribution, progress=progress, version_suffix=version_suffix,
      copyright_text=copyright_text)

  warnings = []

  # *** Build the source package *** #

  UpdateProgress(70, GT("Running dpkg-buildpackage"))

  cmd_dpkg_buildpackage = __getExecutable("dpkg-buildpackage")

  if not cmd_dpkg_buildpackage:
    raise RuntimeError(GT("dpkg-buildpackage not found"))

  returncode, build_output = runWithProgress(progress,
      [cmd_dpkg_buildpackage, "-S", "-us", "-uc"], cwd=tree_dir)

  if returncode != 0:
    raise RuntimeError(GT("dpkg-buildpackage failed:\n\n{}").format(build_output))

  # *** Lintian (optional) *** #

  UpdateProgress(90, GT("Running lintian"))

  pkg_dir = os.path.dirname(tree_dir)
  changes_file = os.path.join(pkg_dir, "{}_{}_source.changes".format(package, version))

  if not os.path.isfile(changes_file):
    # The sealed heading guarantees the expected name; fall back to any
    # changes file that dpkg-buildpackage produced and warn about it
    for candidate in sorted(glob.glob(os.path.join(pkg_dir, "*_source.changes"))):
      changes_file = candidate
      warnings.append(GT("Unexpected changes file: {}").format(os.path.basename(candidate)))
      break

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

  return (changes_file, lintian_output, build_output, warnings, project_file)
