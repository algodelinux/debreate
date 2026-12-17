# ****************************************************** #
# * Copyright © 2016-2023 - Jordan Irwin (AntumDeluge) * #
# *                                                    * #
# * This software is licensed under the MIT license.   * #
# * See: LICENSE.txt for details.                      * #
# ****************************************************** #

## Transform an existing Debian source package for another distribution.
#
#  The source tarball referenced by a .dsc file is extracted, the heading
#  of 'debian/changelog' is rewritten with the target distribution and a
#  '~<distribution><rev>' version suffix (the version base is kept intact
#  and the revision is the source's revision plus one, or 1 when the source
#  carries none), and the source is rebuilt with
#  'dpkg-buildpackage -S' so the .dsc/.changes/.buildinfo and the tarball
#  are regenerated with correct checksums.
#
#  @module dbr.sourceretarget

import os
import re
import shutil
import tarfile
import tempfile

from dbr.language         import GT
from dbr.sourcebuild      import RULES_TEMPLATE
from dbr.sourcebuild      import runWithProgress
from dbr.sourcebuild      import stripVersionCodename
from dbr.sourcebuild      import stripVersionRevision
from dbr.sourcebuild      import targetVersionWithRevision
from dbr.sourceimport     import findSourceTarball
from dbr.sourceimport     import readSourceInfo
from dbr.sourceimport     import stripBinaryEntriesFromChanges

## Distributions that keep the plain version, like the PPA rule.
UNSUFFIXED_DISTRIBUTIONS = ("unstable", "ubuntu")

CHANGELOG_HEADING = re.compile(r"^(\S+)\s+\(([^)]+)\)\s+(\S+)\s*;\s*(.*)$")


## Computes the target version for a distribution.
#
#  The version base is stripped of any '~codename' suffix and rebuild
#  revision; the target distribution is then appended as
#  '~<distribution><rev>', where <rev> is the source revision plus one
#  (1 when the source carries no number) — so a retargeted package never
#  collides with the original version on Launchpad. 'unstable'/'ubuntu'
#  keep the plain version, per the PPA rule.
def computeTargetVersion(version, distribution):
  return targetVersionWithRevision(version, distribution, UNSUFFIXED_DISTRIBUTIONS)


## Rewrites the heading of a Debian changelog with a new version and
#  distribution.
#
#  @param changelog_text
#    \b \e string : Text of 'debian/changelog'.
#  @param new_version
#    \b \e string : Target version.
#  @param distribution
#    \b \e string : Target distribution.
#  @return
#    \b \e string : Changelog text with the first entry heading rewritten.
def reChangelogHeading(changelog_text, new_version, distribution):
  heading = CHANGELOG_HEADING.match(changelog_text.split("\n", 1)[0])

  if not heading:
    raise RuntimeError(GT("Invalid changelog heading in the source package"))

  return changelog_text.replace(heading.group(0),
      "{} ({}) {}; {}".format(heading.group(1), new_version,
      distribution, heading.group(4)), 1)


## Retargets a Debian source package for another distribution.
#
#  @param dsc_path
#    \b \e string : Path to the .dsc file of the source package.
#  @param distribution
#    \b \e string : Target distribution (e.g. 'trixie', 'bookworm',
#    'noble', 'unstable').
#  @param out_dir
#    \b \e string : Directory for the generated artifacts. Defaults to the
#    directory of the .dsc file.
#  @param progress
#    Progress dialog with an \c Update(percent, message) method, or \c None.
#  @return
#    \b \e tuple : (artifacts, output) - list of generated artifact paths
#    and the output of the build command.
def retargetSourcePackage(dsc_path, distribution, out_dir=None, progress=None):
  def UpdateProgress(percent, message=None):
    if progress:
      try:
        progress.Update(percent, message)

      except Exception:
        pass

  fields = readSourceInfo(dsc_path)

  package = fields["Source"]
  version = fields.get("Version", "")
  tarball = findSourceTarball(fields, dsc_path)
  new_version = computeTargetVersion(version, distribution)

  out_dir = os.path.abspath(out_dir or os.path.dirname(os.path.abspath(dsc_path)))
  os.makedirs(out_dir, exist_ok=True)

  stage_root = tempfile.mkdtemp(prefix="retarget__")
  extract_dir = os.path.join(stage_root, "extracted")
  os.makedirs(extract_dir)

  try:
    ## *** Extract *** #

    UpdateProgress(20, GT("Extracting source tarball"))

    with tarfile.open(tarball, "r:*") as tar:
      for member in tar.getmembers():
        # Reject absolute paths and '..' to prevent path traversal
        rel = os.path.normpath(member.name)

        if os.path.isabs(rel) or rel.startswith(".."):
          raise RuntimeError(GT("Invalid path in the source tarball: {}").format(member.name))

        tar.extract(member, extract_dir)

    ## *** Locate the source tree (the tree with the 'debian' directory) *** #

    dir_debian = None

    for ROOT, DIRS, FILES in os.walk(extract_dir):
      if "debian" in DIRS and os.path.isdir(os.path.join(ROOT, "debian")):
        dir_debian = os.path.join(ROOT, "debian")
        break

    if not dir_debian:
      raise RuntimeError(GT("No 'debian' directory found in the source tree"))

    src_root = os.path.dirname(dir_debian)

    ## The source root directory name must match the new version
    tree_name = "{}-{}".format(package, new_version)

    if os.path.basename(src_root) != tree_name:
      new_root = os.path.join(os.path.dirname(src_root), tree_name)
      os.rename(src_root, new_root)
      src_root = new_root
      # 'dir_debian' pointed into the old (renamed) path
      dir_debian = os.path.join(src_root, "debian")

    ## *** Fallbacks for trees generated without debhelper (e.g. by
    ## Debreate's own source build, which already writes both) *** #

    rules_path = os.path.join(dir_debian, "rules")

    if not os.path.isfile(rules_path):
      with open(rules_path, "w", encoding="utf-8") as f:
        f.write(RULES_TEMPLATE)

      os.chmod(rules_path, 0o755)

    format_dir = os.path.join(dir_debian, "source")

    if not os.path.isdir(format_dir):
      os.makedirs(format_dir, exist_ok=True)

    format_path = os.path.join(format_dir, "format")

    if not os.path.isfile(format_path):
      with open(format_path, "w", encoding="utf-8") as f:
        f.write("3.0 (native)\n")

    ## *** Rewrite the changelog heading *** #

    changelog_path = os.path.join(dir_debian, "changelog")

    if not os.path.isfile(changelog_path):
      raise RuntimeError(GT("No 'debian/changelog' found in the source tree"))

    with open(changelog_path, "r", encoding="utf-8", errors="replace") as f:
      changelog_text = f.read()

    changelog_text = reChangelogHeading(changelog_text, new_version, distribution)

    with open(changelog_path, "w", encoding="utf-8") as f:
      f.write(changelog_text)

    ## *** Rebuild the source package *** #

    UpdateProgress(50, GT("Building source and binary packages"))

    dpkg_bp = shutil.which("dpkg-buildpackage")

    if not dpkg_bp:
      raise RuntimeError(GT("'dpkg-buildpackage' is required to retarget the source package"))

    ## Full build: source AND binary package, written to the parent of the
    ## tree. If the binary build fails (e.g. missing build dependencies),
    ## fall back to a source-only build so the copy still succeeds.
    warnings = []

    returncode, output = runWithProgress(progress,
        [dpkg_bp, "-us", "-uc"], cwd=src_root)

    if returncode:
      warnings.append(GT("The binary build failed; building the source package only"))

      returncode, output_src = runWithProgress(progress,
          [dpkg_bp, "-S", "-us", "-uc"], cwd=src_root)

      output = "{}\n{}".format(output, output_src)

      if returncode:
        raise RuntimeError(output.strip() or GT("The source package build failed"))

    for WARNING in warnings:
      output = "{}\n{}".format(WARNING, output)

    ## *** Collect the artifacts (written to the parent of the tree) *** #

    UpdateProgress(80, GT("Collecting artifacts"))

    artifacts = []

    prefix = "{}_{}".format(package, new_version)

    # The artifacts are written to the parent of the (possibly renamed)
    # source tree, which is not necessarily the original extract directory
    artifacts_dir = os.path.dirname(src_root)

    for NAME in sorted(os.listdir(artifacts_dir)):
      src = os.path.join(artifacts_dir, NAME)

      if os.path.isfile(src) and NAME.startswith(prefix):
        tgt = os.path.join(out_dir, NAME)
        shutil.move(src, tgt)
        artifacts.append(tgt)

    if not artifacts:
      raise RuntimeError(GT("No artifacts were generated for {}").format(new_version))

    # PPAs reject mixed source/binary uploads: strip the binary entries
    # (.deb/.buildinfo) from the .changes so it is source-only
    for ARTIFACT in artifacts:
      if ARTIFACT.endswith(".changes"):
        if stripBinaryEntriesFromChanges(ARTIFACT):
          output = "{}\n{}".format(GT("Removed binary entries from the .changes (a PPA only accepts source uploads)"), output)

    UpdateProgress(100, GT("Done"))

    return artifacts, output

  finally:
    shutil.rmtree(stage_root, ignore_errors=True)
