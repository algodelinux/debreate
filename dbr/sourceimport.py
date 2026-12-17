
# ****************************************************** #
# * Copyright © 2016-2023 - Jordan Irwin (AntumDeluge) * #
# *                                                    * #
# * This software is licensed under the MIT license.   * #
# * See: LICENSE.txt for details.                      * #
# ****************************************************** #

## Create a Debreate project file (.dbp) from a Debian source package.
#
#  @module dbr.sourceimport

import gzip
import hashlib
import os
import re
import shutil
import subprocess
import tarfile
import tempfile

from libdbr.logger     import Logger

from dbr.language       import GT
from dbr.debrebuild     import writeProjectFile
from dbr.sourcebuild    import runWithProgress
from dbr.sourcebuild    import targetVersionWithRevision
from dbr.config         import GetProjectDir


__logger = Logger(__name__)

TARBALL_SUFFIXES = (".tar.xz", ".tar.gz", ".tar.bz2", ".tar.lzma")

## File extensions stripped from a .changes when converting it to a
##  source-only upload (PPAs reject mixed source/binary uploads).
BINARY_CHANGES_SUFFIXES = (".deb", ".udeb", ".ddeb", ".buildinfo")


## Removes binary entries from a .changes file, in place, so it becomes a
##  source-only upload (Launchpad rejects mixed uploads with
##  "Source/binary (i.e. mixed) uploads are not allowed"). When entries are
##  removed, 'Architecture' is set to 'source' (Launchpad otherwise rejects
##  with "Mismatch in binaryfulness").
##
##  @param changes_path
##    Path to the .changes file.
##  @return
##    \b \e bool : True if any binary entry was removed.
def stripBinaryEntriesFromChanges(changes_path):
  hash_algo = {
      "Files": "md5",
      "Checksums-Sha1": "sha1",
      "Checksums-Sha256": "sha256",
      "Checksums-Md5": "md5",
      }

  with open(changes_path, "r", encoding="utf-8") as f:
    lines = f.readlines()

  section = None
  stripped = False
  out = []

  for LINE in lines:
    if LINE.strip() and not LINE[0].isspace():
      field = LINE.split(":", 1)[0]
      section = field if field in hash_algo else None
      out.append(LINE)
      continue

    if section and LINE.strip():
      name = LINE.split()[-1]

      if name.endswith(BINARY_CHANGES_SUFFIXES):
        stripped = True
        continue

    out.append(LINE)

  if not stripped:
    return False

  # 'Architecture' precedes the checksum sections in a .changes; rewrite it
  # now that we know binaries were removed
  final = []

  for LINE in out:
    if LINE.startswith("Architecture:"):
      LINE = "Architecture: source\n"

    final.append(LINE)

  with open(changes_path, "w", encoding="utf-8") as f:
    f.writelines(final)

  return True


## Parses a paragraph of RFC-822 style fields (like 'dpkg-parsechangelog').
#
#  Values on continuation lines are joined with a newline.
#
#  @param text
#    Text of a single control paragraph.
#  @return
#    \b \e dict : Field name -> value.
def parseFields(text):
  fields = {}
  current = None
  for LINE in text.split("\n"):
    if not LINE.strip():
      continue
    if LINE[0] in (" ", "\t") and current:
      fields[current] += "\n" + LINE.strip()
    elif ":" in LINE:
      current = LINE.split(":", 1)[0].strip()
      fields[current] = LINE.split(":", 1)[1].strip()
  return fields


## Splits a control file into its paragraphs.
#
#  @param text
#    Content of a control-like file.
#  @return
#    \b \e list : List of field dictionaries.
def parseParagraphs(text):
  paragraphs = []
  for BLOCK in text.split("\n\n"):
    if BLOCK.strip():
      paragraphs.append(parseFields(BLOCK))
  return paragraphs


## Reads the control fields of a source package (.dsc) without extracting it.
#
#  @param dsc_path
#    \b \e string : Path to the .dsc file.
#  @return
#    \b \e dict : Dsc fields (Source, Version, Binary, ...).
def readSourceInfo(dsc_path):
  if not os.path.isfile(dsc_path):
    raise RuntimeError(GT("Source package not found: {}").format(dsc_path))

  with open(dsc_path, "r", encoding="utf-8", errors="replace") as fin:
    dsc_fields = parseFields(fin.read())

  if "Source" not in dsc_fields:
    raise RuntimeError(GT("Invalid source package: no 'Source' field"))

  return dsc_fields


## Finds the tarball referenced by a .dsc file.
#
#  @param dsc_fields
#    Parsed .dsc fields.
#  @param dsc_path
#    Path of the .dsc file (the tarball is expected next to it).
#  @return
#    \b \e string : Absolute path of the source tarball.
def findSourceTarball(dsc_fields, dsc_path):
  dir_dsc = os.path.dirname(os.path.abspath(dsc_path))

  for LINE in dsc_fields.get("Files", "").split("\n"):
    for PART in LINE.strip().split():
      if PART.endswith(TARBALL_SUFFIXES):
        tarball = os.path.join(dir_dsc, PART)
        if os.path.isfile(tarball):
          return tarball

  raise RuntimeError(GT("Source tarball not found next to the .dsc file"))


## Finds the .changes file that belongs to a .dsc.
#
#  The .dsc does not reference the .changes file; a matching one is searched
#  for in the same directory (e.g. 'pkgsync_3.21_amd64.changes' for source
#  'pkgsync').
#
#  @param dsc_fields
#    Parsed .dsc fields.
#  @param dsc_path
#    Path of the .dsc file.
#  @return
#    \b \e string : Path to the .changes file, or None if there is none.
def findChangesFile(dsc_fields, dsc_path):
  dir_dsc = os.path.dirname(os.path.abspath(dsc_path))
  source_name = dsc_fields["Source"]

  for ITEM in sorted(os.listdir(dir_dsc)):
    # Require the '_' separator: a source named 'pkgsync' must not match
    # the '.changes' of a different source like 'pkgsync-extra'
    if ITEM.endswith(".changes") and ITEM.startswith(source_name + "_"):
      changes_path = os.path.join(dir_dsc, ITEM)

      if os.path.isfile(changes_path):
        return changes_path

  return None


## Checks whether the source package ships a 'debian/copyright' file.
#
#  Launchpad warns about uploads without a copyright file ("No copyright
#  file found"); the user is given the chance to select one when importing.
#
#  @param dsc_path
#    Path to the .dsc file.
#  @return
#    \b \e bool : True if a 'debian/copyright' entry is found in any of the
#    tarballs referenced by the .dsc.
def sourceHasCopyright(dsc_path):
  dsc_fields = readSourceInfo(dsc_path)
  dir_dsc = os.path.dirname(os.path.abspath(dsc_path))

  for LINE in dsc_fields.get("Files", "").split("\n"):
    for PART in LINE.strip().split():
      if PART.endswith(TARBALL_SUFFIXES):
        tarball = os.path.join(dir_dsc, PART)

        if not os.path.isfile(tarball):
          continue

        try:
          with tarfile.open(tarball, "r:*") as TAR:
            for NAME in TAR.getnames():
              if NAME == "debian/copyright" or NAME.endswith("/debian/copyright"):
                return True

        except (tarfile.TarError, IOError, OSError):
          pass

  return False


## Reads the 'Distribution' field of a .changes file.
#
#  Launchpad determines the target series of a PPA upload from this field.
#
#  @param changes_path
#    Path to the .changes file.
#  @return
#    \b \e string : Distribution name, or None if the file cannot be read or
#    has no such field.
def readChangesDistribution(changes_path):
  try:
    with open(changes_path, "r", encoding="utf-8") as f:
      for LINE in f:
        if LINE.startswith("Distribution:"):
          return LINE.split(":", 1)[1].strip()
  except (IOError, OSError):
    return None

  return None


## Returns the expected project file path for a source package.
#
#  Projects are named after their source package, '<source>_<version>.dbp'
#  (e.g. 'pkgsync_3.22~jammy.dbp'), so importing the same source again
#  finds the existing project instead of creating a duplicate.
#
#  @param dsc_path
#    Path of the .dsc file.
#  @param project_dir
#    Directory to look in; defaults to the user's projects directory
#    (or the directory of the .dsc when none is configured).
#  @return
#    \b \e string : Expected path of the project file.
def getProjectPathForSource(dsc_path, project_dir=None):
  dsc_fields = readSourceInfo(dsc_path)
  source_name = dsc_fields["Source"]
  version = dsc_fields.get("Version", "")

  if not project_dir:
    project_dir = GetProjectDir() or os.path.dirname(os.path.abspath(dsc_path))

  if version:
    basename = "{}_{}.dbp".format(source_name, version)

  else:
    basename = "{}.dbp".format(source_name)

  return os.path.join(project_dir, basename)


## Creates a per-series copy of the .dsc file and its source tarball,
## versioned with a '~<series>' suffix.
#
#  Launchpad refuses the same source version in more than one series of the
#  same PPA ("already accepted ... you cannot upload the same version within
#  the same distribution"), so each target series needs its own version. The
#  copy must be re-signed after being modified.
#
#  @param dsc_path
#    Path to the original .dsc file.
#  @param distribution
#    Target distribution/series name.
#  @return
#    \b \e string : Path to the per-series .dsc copy.
def copyDscForDistribution(dsc_path, distribution):
  with open(dsc_path, "r", encoding="utf-8") as f:
    lines = f.readlines()

  dsc_dir = os.path.dirname(os.path.abspath(dsc_path))

  fields = parseFields("".join(lines))
  version = fields.get("Version")

  if not version:
    raise RuntimeError(GT("Missing 'Version' field in {}").format(os.path.basename(dsc_path)))

  new_version = targetVersionWithRevision(version, distribution)

  out = []

  for LINE in lines:
    if LINE.strip() and not LINE[0].isspace():
      if LINE.startswith("Version:"):
        LINE = "Version: {}\n".format(new_version)

      out.append(LINE)
      continue

    PARTS = LINE.split()

    if PARTS and PARTS[-1].endswith(TARBALL_SUFFIXES):
      # Keep the leading space: entries are continuation lines of the
      # 'Files'/'Checksums-*' fields, and parsers reject them without it
      PARTS[-1] = PARTS[-1].replace(version, new_version)
      LINE = " " + " ".join(PARTS) + "\n"

    out.append(LINE)

  new_dsc_path = os.path.join(dsc_dir,
      os.path.basename(dsc_path).replace(version, new_version))

  with open(new_dsc_path, "w", encoding="utf-8") as f:
    f.writelines(out)

  # Copy the source tarball(s) under the new versioned names (same content)
  for LINE in lines:
    PARTS = LINE.split()

    if PARTS and PARTS[-1].endswith(TARBALL_SUFFIXES):
      tarball = os.path.join(dsc_dir, PARTS[-1])

      if not os.path.isfile(tarball):
        raise RuntimeError(GT("Source tarball listed in the .dsc not found: {}").format(PARTS[-1]))

      shutil.copyfile(tarball,
          os.path.join(dsc_dir, PARTS[-1].replace(version, new_version)))

  return new_dsc_path


## Writes a copy of a .changes file targeting a specific distribution/series.
#
#  Launchpad builds the series named in the 'Distribution' field of the
#  .changes file, so uploading the same source to several series requires one
#  re-signed .changes per series. The copy must be re-signed after being
#  modified.
#
#  Binary package entries (.deb/.udeb/.ddeb) and the .buildinfo are REMOVED
#  from the copy: PPAs only accept source uploads, and the .deb files may have
#  been rebuilt by the 'Build Deb Package' step (overwriting the originals
#  and breaking their recorded checksums). The checksums of the remaining
#  (source) files are verified; a RuntimeError is raised if any of them changed
#  since the source package was imported.
#
#  Launchpad also refuses the same source version in more than one series of
#  the same PPA, so a copy targeting a DIFFERENT series than the original gets
#  a '~<series>' version suffix (e.g. '3.21~noble'), along with per-series
#  .dsc + source tarball copies referenced from the .changes copy.
#
#  @param changes_path
#    Path to the original .changes file.
#  @param distribution
#    Target distribution/series name.
#  @return
#    \b \e tuple : (path to the per-series .changes copy - or the original
#    path unchanged when it already targets the requested series and no
#    binary entries had to be removed, path to the per-series .dsc copy, or
#    None when the version was not rewritten).
def copyChangesForDistribution(changes_path, distribution):
  with open(changes_path, "r", encoding="utf-8") as f:
    lines = f.readlines()

  changes_dir = os.path.dirname(os.path.abspath(changes_path))

  HASH_ALGO = {
      "Files": "md5",
      "Checksums-Sha1": "sha1",
      "Checksums-Sha256": "sha256",
      "Checksums-Md5": "md5",
      }

  fields = parseFields("".join(lines))
  current = fields.get("Distribution")
  version = fields.get("Version")

  version_suffix = current != distribution

  new_version = None
  new_dsc_path = None

  if version_suffix:
    if not version:
      raise RuntimeError(GT("Missing 'Version' field in the .changes file"))

    new_version = targetVersionWithRevision(version, distribution)

    # Locate the .dsc entry to create the per-series .dsc + tarball copies
    dsc_name = None

    for LINE in lines:
      if LINE.strip() and LINE[0].isspace():
        PARTS = LINE.split()

        if PARTS and PARTS[-1].endswith(".dsc"):
          dsc_name = PARTS[-1]
          break

    if not dsc_name:
      raise RuntimeError(GT("No .dsc file listed in the .changes file"))

    new_dsc_path = copyDscForDistribution(os.path.join(changes_dir, dsc_name), distribution)

  section = None
  stripped = False

  out = []

  for LINE in lines:
    # A line without leading whitespace starts a new field
    if LINE.strip() and not LINE[0].isspace():
      field = LINE.split(":", 1)[0]
      section = field if field in HASH_ALGO else None

      if LINE.startswith("Distribution:"):
        LINE = "Distribution: {}\n".format(distribution)

      elif version_suffix and LINE.startswith("Version:"):
        LINE = "Version: {}\n".format(new_version)

      out.append(LINE)
      continue

    if section and LINE.strip():
      PARTS = LINE.split()
      # The last token of an entry line is always the file name
      name = PARTS[-1]

      if name.endswith((".deb", ".udeb", ".ddeb", ".buildinfo")):
        stripped = True
        continue

      if version_suffix and name.endswith(".dsc"):
        # Reference the per-series .dsc copy instead of the original
        with open(new_dsc_path, "rb") as f_:
          data = f_.read()

        PARTS[0] = hashlib.new(HASH_ALGO[section], data).hexdigest()
        PARTS[1] = str(len(data))
        PARTS[-1] = os.path.basename(new_dsc_path)
        # Keep the leading space: entries are continuation lines of the
        # 'Files'/'Checksums-*' fields, and parsers reject them without it
        out.append(" " + " ".join(PARTS) + "\n")
        continue

      # Source files must still match the checksums recorded at import time
      file_path = os.path.join(changes_dir, name)

      if not os.path.isfile(file_path):
        raise RuntimeError(GT("File listed in the .changes not found: {}").format(name))

      if os.path.getsize(file_path) != int(PARTS[1]):
        raise RuntimeError(GT("Checksum mismatch for {}: the file changed since the source package was imported").format(name))

      with open(file_path, "rb") as f_:
        digest = hashlib.new(HASH_ALGO[section], f_.read()).hexdigest()

      if digest != PARTS[0]:
        raise RuntimeError(GT("Checksum mismatch for {}: the file changed since the source package was imported").format(name))

      if version_suffix and name.endswith(TARBALL_SUFFIXES):
        # Reference the per-series copy of the tarball (same content, new name)
        PARTS[-1] = name.replace(version, new_version)
        LINE = " " + " ".join(PARTS) + "\n"

    out.append(LINE)

  lines = out

  if stripped:
    # Binaries were removed, so this is a source-only upload. Launchpad
    # rejects mixed uploads when Architecture still lists a binary arch
    # ("Mismatch in binaryfulness").
    for i, LINE in enumerate(lines):
      if LINE.startswith("Architecture:"):
        lines[i] = "Architecture: source\n"
        break

  if current == distribution and not stripped:
    return changes_path, None

  base = os.path.basename(changes_path)

  if base.endswith(".changes"):
    base = base[:-len(".changes")]

  new_path = os.path.join(changes_dir,
      "{}_{}.changes".format(base, distribution))

  with open(new_path, "w", encoding="utf-8") as f:
    f.writelines(lines)

  return new_path, new_dsc_path


## Exports a copy of a project file sealed for a target distribution.
#
#  The copy is named '<package>~<series>.dbp' and its 'Version' field
#  gets the same '~<series>' suffix applied to the per-series .changes
#  copies, so it can be reopened & rebuilt for that series alone.
#
#  @param dbp_path
#    \b \e string : Path of the original project file.
#  @param distribution
#    \b \e string : Target distribution (Ubuntu series).
#  @param original_distribution
#    \b \e string : Distribution of the source package; when it matches
#    the target the version is left untouched (like the .changes copies)
#    and the original project path is returned.
#  @return
#    \b \e string : Path of the exported copy.
#  @exception RuntimeError
#    The project file is missing its 'CTRL' section or 'Version' field.
def exportProjectForDistribution(dbp_path, distribution, original_distribution=None):
  dbp_path = os.path.abspath(dbp_path)

  with open(dbp_path, "r", encoding="utf-8") as f:
    project_text = f.read()

  head, sep, tail = project_text.partition("<<CTRL>>")

  if not sep:
    raise RuntimeError(GT("Missing 'CTRL' section in the project file"))

  ctrl, sep, rest = tail.partition("<</CTRL>>")

  if not sep:
    raise RuntimeError(GT("Missing 'CTRL' section in the project file"))

  version = None

  for LINE in ctrl.split("\n"):
    if LINE.startswith("Version:"):
      version = LINE[len("Version:"):].strip()
      break

  if not version:
    raise RuntimeError(GT("Missing 'Version' field in the project file"))

  if original_distribution == distribution:
    return dbp_path

  new_version = targetVersionWithRevision(version, distribution)

  # Rewrite only the 'Version' field line; other lines are kept verbatim
  new_lines = []
  replaced = False

  for LINE in ctrl.split("\n"):
    if not replaced and LINE.startswith("Version:"):
      new_lines.append("Version: {}".format(new_version))
      replaced = True

    else:
      new_lines.append(LINE)

  package = os.path.basename(dbp_path)[:-len(".dbp")]

  out_path = os.path.join(os.path.dirname(dbp_path),
      "{}.dbp".format(package.replace(version, new_version)))

  with open(out_path, "w", encoding="utf-8") as f:
    f.write("{}<<CTRL>>{}<</CTRL>>{}".format(head, "\n".join(new_lines), rest))

  return out_path


## Finds a binary package built from the source, using the .changes file.
#
#  The .deb files listed in the .changes next to the .dsc are inspected; the
#  first one that matches the source name is returned.
#
#  @param dsc_fields
#    Parsed .dsc fields.
#  @param dsc_path
#    Path of the .dsc file.
#  @return
#    \b \e string : Path to a matching .deb, or None if there is none.
def findBinaryPackage(dsc_fields, dsc_path):
  dir_dsc = os.path.dirname(os.path.abspath(dsc_path))
  source_name = dsc_fields["Source"]

  # The .dsc does not reference the .changes; look for a matching one next
  # to it (e.g. 'pkgsync_3.21_amd64.changes' for source 'pkgsync')
  for ITEM in sorted(os.listdir(dir_dsc)):
    if ITEM.endswith(".changes") and ITEM.startswith(source_name + "_"):
      changes_path = os.path.join(dir_dsc, ITEM)

      with open(changes_path, "r", encoding="utf-8", errors="replace") as fin:
        changes_fields = parseFields(fin.read())

      for CHANGES_LINE in changes_fields.get("Files", "").split("\n"):
        for CHANGES_PART in CHANGES_LINE.strip().split():
          if CHANGES_PART.endswith(".deb"):
            deb_path = os.path.join(dir_dsc, CHANGES_PART)
            if os.path.isfile(deb_path) and os.path.basename(deb_path).startswith(source_name + "_"):
              return deb_path

  return None


## Builds a binary .deb package from a Debreate project file (.dbp).
#
#  Stages the project's file list, control fields, maintainer scripts,
#  changelog & copyright into a temporary tree and runs 'dpkg-deb -b' on it.
#
#  @param dbp_path
#    Path to the .dbp project file.
#  @param out_dir
#    Directory where the .deb will be written.
#  @param distribution
#    Target distribution/series. When set, the changelog heading is stamped
#    with it, the package version gets a '~<distribution>' suffix (except for
#    'unstable') and one .deb is built per distribution called with.
#  @return
#    (deb_path, output) : path of the built .deb and the builder's output.
#  @except RuntimeError
#    The project could not be parsed or 'dpkg-deb' failed.
def buildDebFromProject(dbp_path, out_dir, distribution=None, progress=None):
  def UpdateProgress(percent, message=None):
    if progress:
      try:
        progress.Update(percent, message)

      except Exception:
        pass

  UpdateProgress(5, GT("Reading project file"))

  with open(dbp_path, "r", encoding="utf-8") as f:
    text = f.read()

  def get_body(tag, whole=text):
    start = "<<{}>>".format(tag)
    end = "<</{}>>".format(tag)
    i = whole.find(start)

    if i < 0:
      return None

    i += len(start)
    j = whole.find(end, i)

    if j < 0:
      raise RuntimeError("malformed project file: unclosed section '{}'".format(tag))

    return whole[i:j]

  def strip_first_line(body):
    if body.startswith("\n"):
      body = body[1:]

    return body

  ## *** Control section *** #

  ctrl_body = get_body("CTRL")

  if ctrl_body is None:
    raise RuntimeError("invalid project file: no CTRL section")

  ctrl_lines = []

  for LINE in ctrl_body.strip("\n").split("\n"):
    if not LINE.strip():
      ctrl_lines.append(" .")

    elif re.match(r"^[A-Za-z][A-Za-z0-9-]*:", LINE) or not ctrl_lines:
      ctrl_lines.append(LINE.rstrip())

    else:
      # Long-description continuation lines must be indented
      ctrl_lines.append(" " + LINE.strip())

  fields = {}

  for LINE in ctrl_lines:
    if ":" in LINE and not LINE.startswith(" "):
      key, value = LINE.split(":", 1)
      fields[key.strip()] = value.strip()

  package = fields.get("Package")

  if not package:
    raise RuntimeError("invalid project file: no 'Package' field")

  version = fields.get("Version", "1.0")
  arch = fields.get("Architecture", "all")

  # Stamp the target distribution: changelog heading & '~<distribution>'
  # version suffix ('unstable' keeps the plain version, like the PPA rule)
  if distribution:
    if distribution == "unstable":
      new_version = version

    else:
      new_version = "{}~{}".format(version, distribution)

    for INDEX, LINE in enumerate(ctrl_lines):
      if LINE.startswith("Version:"):
        ctrl_lines[INDEX] = "Version: {}".format(new_version)
        break

  ## *** Stage tree *** #

  stage_dir = tempfile.mkdtemp(prefix="dbp__")

  try:
    dir_debian = os.path.join(stage_dir, "DEBIAN")
    os.makedirs(dir_debian)

    UpdateProgress(30, GT("Staging files"))

  ## *** Files section *** #

    total_size = 0
    files_body = get_body("FILES")

    if files_body:
      lines = strip_first_line(files_body).strip("\n").split("\n")

      if lines and lines[0].strip() == "1":
        for ENTRY in lines[1:]:
          parts = [P.strip() for P in ENTRY.split("->")]

          if len(parts) < 3 or not os.path.isfile(parts[0].rstrip("*")):
            continue

          src, name, dest = parts[0], parts[1], parts[2]
          executable = src.endswith("*")

          if executable:
            src = src[:-1]

          tgt = os.path.join(stage_dir, dest.lstrip("/"), name)
          os.makedirs(os.path.dirname(tgt), exist_ok=True)
          shutil.copy2(src, tgt)
          total_size += os.path.getsize(src)

          if executable:
            os.chmod(tgt, 0o755)

    UpdateProgress(50, GT("Writing maintainer scripts"))

  ## *** Scripts section *** #

    scripts_body = get_body("SCRIPTS")

    if scripts_body:
      for TAG, NAME in (("PREINST", "preinst"), ("POSTINST", "postinst"),
          ("PRERM", "prerm"), ("POSTRM", "postrm")):
        body = get_body(TAG, whole=scripts_body)

        if body is None:
          continue

        flag = strip_first_line(body).strip("\n").split("\n", 1)[0].strip()

        if flag != "1":
          continue

        script_body = strip_first_line(body).strip("\n").split("\n", 1)[1]
        s_path = os.path.join(dir_debian, NAME)

        with open(s_path, "w", encoding="utf-8") as f:
          f.write(script_body.rstrip("\n") + "\n")

        os.chmod(s_path, 0o755)

    UpdateProgress(65, GT("Writing changelog & copyright"))

  ## *** Docs: changelog & copyright *** #

    dir_doc = os.path.join(stage_dir, "usr", "share", "doc", package)
    os.makedirs(dir_doc, exist_ok=True)

    changelog_body = get_body("CHANGELOG")

    if changelog_body:
      changelog_body = strip_first_line(changelog_body)
      marker_start = "<<DEST>>DEFAULT<</DEST>>"

      if changelog_body.startswith(marker_start):
        changelog_body = changelog_body[len(marker_start):]

      changelog_text = changelog_body.strip("\n")
      heading = re.match(r"^(\S+)\s+\(([^)]+)\)\s+(\S+)\s*;\s*(.*)$",
          changelog_text.split("\n", 1)[0])

      if heading and distribution:
        changelog_text = changelog_text.replace(heading.group(0),
            "{} ({}) {}; {}".format(heading.group(1), new_version,
            distribution, heading.group(4)), 1)

      with open(os.path.join(dir_doc, "changelog.Debian.gz"), "wb") as f:
        f.write(gzip.compress(changelog_text.encode("utf-8") + b"\n"))

    copyright_body = get_body("COPYRIGHT")

    if copyright_body:
      with open(os.path.join(dir_doc, "copyright"), "w", encoding="utf-8") as f:
        f.write(strip_first_line(copyright_body).strip("\n") + "\n")

    UpdateProgress(80, GT("Preparing binary package"))

  ## *** DEBIAN/control *** #

    ctrl_lines.insert(0, "Installed-Size: {}".format(max(total_size // 1024, 1)))

    with open(os.path.join(dir_debian, "control"), "w", encoding="utf-8") as f:
      f.write("\n".join(ctrl_lines) + "\n")

    ## *** Build *** #

    os.makedirs(out_dir, exist_ok=True)
    build_version = new_version if distribution else version
    deb_path = os.path.join(out_dir, "{}_{}_{}.deb".format(package, build_version, arch))

    fakeroot = shutil.which("fakeroot")
    dpkg_deb = shutil.which("dpkg-deb") or "dpkg-deb"
    cmd = ([fakeroot] if fakeroot else []) + [dpkg_deb, "-b", stage_dir, deb_path]

    UpdateProgress(90, GT("Building deb package"))

    returncode, output = runWithProgress(progress, cmd)

    if returncode:
      raise RuntimeError(output.strip() or "dpkg-deb failed with unknown error")

    UpdateProgress(100, GT("Done"))

    return deb_path, output

  finally:
    shutil.rmtree(stage_dir, ignore_errors=True)


## Creates a Debreate project file (.dbp) from a Debian source package.
#
#  The control fields, changelog, maintainer scripts and copyright of the
#  source package are written to a project file that can be opened with
#  File -> Open Project. The installed files list is taken from the matching
#  binary package (.deb) if it is found next to the .changes file; otherwise
#  the project is created with an empty file list.
#
#  @param dsc_path
#    \b \e string : Path to the .dsc file.
#  @param progress
#    Progress dialog with an \c Update(percent, message) method, or \c None.
#  @return
#    \b \e tuple : (project_file, warnings)
def prepareProjectFromSource(dsc_path, progress=None, copyright_path=None):
  def UpdateProgress(percent, message):
    if progress:
      progress.Update(percent, message)

  warnings = []
  temp_dirs = []

  dsc_path = os.path.abspath(dsc_path)

  UpdateProgress(10, GT("Reading source package"))

  dsc_fields = readSourceInfo(dsc_path)

  source_name = dsc_fields["Source"]
  version = dsc_fields.get("Version", "")

  # *** Extract the source tarball *** #

  UpdateProgress(25, GT("Extracting source tarball"))

  tarball = findSourceTarball(dsc_fields, dsc_path)

  src_dir = tempfile.mkdtemp(prefix="srcimport_")
  temp_dirs.append(src_dir)

  with tarfile.open(tarball, "r:*") as TAR:
    for MEMBER in TAR.getmembers():
      # Security check: do not extract absolute or parent-relative paths
      if MEMBER.name.startswith("/") or ".." in MEMBER.name.split("/"):
        continue
      TAR.extract(MEMBER, src_dir)

  # Locate the 'debian/' directory of the extracted tree
  dir_debian = None

  if os.path.isfile(os.path.join(src_dir, "debian", "control")):
    dir_debian = os.path.join(src_dir, "debian")

  else:
    for ITEM in os.listdir(src_dir):
      candidate = os.path.join(src_dir, ITEM, "debian", "control")
      if os.path.isfile(candidate):
        dir_debian = os.path.join(src_dir, ITEM, "debian")
        break

  if not dir_debian:
    raise RuntimeError(GT("No 'debian' directory found in source tree"))

  # *** Read the control file *** #

  UpdateProgress(45, GT("Reading package information"))

  with open(os.path.join(dir_debian, "control"), "r", encoding="utf-8", errors="replace") as fin:
    paragraphs = parseParagraphs(fin.read())

  src_stanza = {}
  bin_stanza = {}

  for P in paragraphs:
    if "Source" in P:
      src_stanza = P
    elif "Package" in P and not bin_stanza:
      bin_stanza = P

  if not bin_stanza:
    raise RuntimeError(GT("No binary package stanza found in the control file"))

  package = bin_stanza["Package"]

  ctrl_fields = {
    "Package": package,
    "Version": version,
    "Architecture": bin_stanza.get("Architecture", "all"),
  }

  for FIELD in ("Section", "Priority"):
    if FIELD in bin_stanza:
      ctrl_fields[FIELD] = bin_stanza[FIELD]
    elif FIELD in src_stanza:
      ctrl_fields[FIELD] = src_stanza[FIELD]

  for FIELD in ("Maintainer", "Homepage", "Depends", "Pre-Depends", "Recommends",
      "Suggests", "Enhances", "Conflicts", "Replaces", "Provides", "Breaks"):
    if FIELD in bin_stanza:
      ctrl_fields[FIELD] = bin_stanza[FIELD]
    elif FIELD == "Maintainer" and FIELD in src_stanza:
      ctrl_fields[FIELD] = src_stanza[FIELD]

  description = bin_stanza.get("Description", "")
  if description:
    ctrl_fields["Description"] = description

  # *** Changelog *** #

  shipped_changelog = None
  changelog_path = os.path.join(dir_debian, "changelog")

  if os.path.isfile(changelog_path):
    with open(changelog_path, "r", encoding="utf-8", errors="replace") as fin:
      shipped_changelog = fin.read().strip()

  # *** Stage maintainer scripts & copyright for the project file *** #

  UpdateProgress(60, GT("Creating project file"))

  stage_dir = tempfile.mkdtemp(prefix="srcimport_")
  temp_dirs.append(stage_dir)

  dir_DEBIAN = os.path.join(stage_dir, "DEBIAN")
  os.makedirs(dir_DEBIAN, exist_ok=True)

  for SCRIPT in ("preinst", "postinst", "prerm", "postrm"):
    script_path = os.path.join(dir_debian, SCRIPT)
    if os.path.isfile(script_path):
      shutil.copy2(script_path, os.path.join(dir_DEBIAN, SCRIPT))

  cpright_src = os.path.join(dir_debian, "copyright")
  cpright_dst = os.path.join(stage_dir, "usr", "share", "doc", package)

  # The user may have selected a copyright file when the source package
  # does not ship one (Launchpad: "No copyright file found")
  if not os.path.isfile(cpright_src) and copyright_path and os.path.isfile(copyright_path):
    cpright_src = copyright_path

  if os.path.isfile(cpright_src):
    os.makedirs(cpright_dst, exist_ok=True)
    shutil.copy2(cpright_src, os.path.join(cpright_dst, "copyright"))

  else:
    warnings.append(GT("No copyright file found in the source package"))

  # *** Installed files list (from the binary package if available) *** #

  deb_path = findBinaryPackage(dsc_fields, dsc_path)

  # The file list must outlive this function (the .dbp references the
  # source files by absolute path), so it is staged in the projects
  # directory instead of a temporary one
  project_dir = GetProjectDir()

  if not project_dir:
    project_dir = os.path.dirname(dsc_path)

  tree_dir = os.path.join(project_dir, "{}-{}-files".format(package, version))
  shutil.rmtree(tree_dir, ignore_errors=True)
  os.makedirs(tree_dir, exist_ok=True)

  if deb_path:
    result = subprocess.run(("dpkg-deb", "-R", deb_path, tree_dir),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    if result.returncode != 0:
      warnings.append(GT("Could not unpack the binary package; the project file list was left empty"))
      shutil.rmtree(tree_dir, ignore_errors=True)
      os.makedirs(tree_dir, exist_ok=True)

    else:
      # 'DEBIAN/' is metadata, not an installed file; the maintainer
      # scripts are stored in the SCRIPTS section instead
      shutil.rmtree(os.path.join(tree_dir, "DEBIAN"), ignore_errors=True)

  else:
    warnings.append(GT("No binary package found; the project file list was left empty"))

  # *** Write the project file *** #

  try:
    project_file = writeProjectFile(stage_dir, tree_dir, package, version,
        ctrl_fields, shipped_changelog, None)

    # Name the project after the source package: '<source>_<version>.dbp',
    # so 'Import Source Package' finds it on a later import of the same source
    if version:
      new_project_file = os.path.join(os.path.dirname(project_file),
          "{}_{}.dbp".format(source_name, version))

      if new_project_file != project_file:
        if os.path.isfile(new_project_file):
          os.remove(new_project_file)

        os.rename(project_file, new_project_file)
        project_file = new_project_file

  finally:
    for D in temp_dirs:
      shutil.rmtree(D, ignore_errors=True)

  return project_file, warnings
