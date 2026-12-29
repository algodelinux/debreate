"""Build binary Debian packages from an existing source package."""

import email.parser
import os
import re
import shutil
import subprocess
import tempfile

from dbr import wsl
from dbr.language import GT
from dbr.sourcebuild import runWithProgress


def _updateProgress(progress, percent, message):
  if progress:
    try:
      progress.Update(percent, message)
    except Exception:
      pass


def _requireTool(name):
  if wsl.enabled():
    return wsl.requireTool(name)
  executable = shutil.which(name)
  if not executable:
    message = GT("Missing required tool: {} (install the 'dpkg-dev' package)")
    raise RuntimeError(message.format(name))
  return executable


def _failure(message, output):
  details = "\n".join(part for part in output if part)
  return "{}\n\n{}".format(message, details) if details else message


def _commandOutput(args, error_message):
  if wsl.enabled():
    result = wsl.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
  else:
    result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True)
  output = result.stdout.strip()
  if result.returncode or not output:
    raise RuntimeError(_failure(error_message, [output]))
  return output


def _readVersion(source_dir):
  changelog_path = os.path.join(source_dir, "debian", "changelog")
  with open(changelog_path, "r", encoding="utf-8", errors="replace") as changelog:
    heading = changelog.readline()
  match = re.match(r"^\S+\s+\(([^)]+)\)", heading)
  if not match:
    raise RuntimeError(GT("Invalid changelog heading in the source package"))
  return match.group(1).split(":", 1)[-1]


def _expectedBinaryPackageNames(source_dir):
  version = _readVersion(source_dir)
  control_path = os.path.join(source_dir, "debian", "control")
  with open(control_path, "r", encoding="utf-8", errors="replace") as control:
    paragraphs = re.split(r"\r?\n[ \t]*\r?\n", control.read())

  found_binary = False
  stanzas = []
  for paragraph in paragraphs:
    fields = email.parser.Parser().parsestr(paragraph)
    package = fields.get("Package")
    architecture = fields.get("Architecture")
    package_type = fields.get("Package-Type")
    if package and architecture:
      found_binary = True
      if package_type in ("udeb", "ddeb") or fields.get("Build-Profiles"):
        continue
      stanzas.append((package, architecture))

  if not found_binary:
    raise RuntimeError(GT("No binary package stanza found in the control file"))

  dpkg_architecture = None
  host_architecture = None
  resolved_architectures = {}
  names = set()

  for package, architecture in stanzas:
    for item in architecture.split():
      if item == "all":
        names.add("{}_{}_all.deb".format(package, version))
        continue

      if dpkg_architecture is None:
        dpkg_architecture = _requireTool("dpkg-architecture")
        host_architecture = _commandOutput(
            (dpkg_architecture, "-qDEB_HOST_ARCH"), GT("dpkg-architecture failed"))

      if item not in resolved_architectures:
        resolved_architectures[item] = _commandOutput(
            (dpkg_architecture, "-i" + item, "-qDEB_HOST_ARCH"),
            GT("dpkg-architecture failed"))

      resolved = resolved_architectures[item]
      if resolved == host_architecture:
        names.add("{}_{}_{}.deb".format(package, version, resolved))

  return sorted(names)


def _checkExistingPackages(out_dir, package_names):
  for name in sorted(package_names):
    destination = os.path.join(out_dir, name)
    if os.path.lexists(destination):
      message = GT("Binary package already exists: {}")
      raise RuntimeError(message.format(destination))


def findBinaryPackages(directory):
  """Return the binary .deb files directly inside a directory."""
  return sorted(
      os.path.join(directory, name) for name in os.listdir(directory)
      if name.endswith(".deb") and os.path.isfile(os.path.join(directory, name)))


def _runBuildCommand(progress, args, cwd):
  if wsl.enabled():
    return runWithProgress(progress, args, cwd=cwd, use_wsl=True)
  return runWithProgress(progress, args, cwd=cwd)


def buildBinaryFromSource(dsc_path, out_dir, progress=None):
  """Extract a .dsc, build its binary packages and copy them to out_dir."""
  dsc_path = os.path.abspath(dsc_path)
  if not os.path.isfile(dsc_path):
    raise RuntimeError(GT("Source package not found: {}").format(dsc_path))

  if not out_dir or not out_dir.strip():
    raise RuntimeError(GT("Select an output directory"))

  out_dir = os.path.abspath(out_dir)
  try:
    os.makedirs(out_dir, exist_ok=True)
  except OSError as error:
    message = GT("Could not create output directory: {}")
    raise RuntimeError(message.format(error)) from error

  dpkg_source = _requireTool("dpkg-source")
  dpkg_buildpackage = _requireTool("dpkg-buildpackage")
  output = []

  with tempfile.TemporaryDirectory(prefix="debreate-binary-") as work_dir:
    source_dir = os.path.join(work_dir, "source")

    _updateProgress(progress, 10, GT("Extracting source package"))
    returncode, extract_output = _runBuildCommand(progress,
        (dpkg_source, "--extract", dsc_path, source_dir), work_dir)
    if extract_output:
      output.append(extract_output.strip())

    if returncode:
      raise RuntimeError(_failure(GT("dpkg-source failed"), output))

    if not os.path.isdir(source_dir):
      raise RuntimeError(GT("dpkg-source did not create the source tree"))

    _updateProgress(progress, 20, GT("Preparing to build"))
    _checkExistingPackages(out_dir, _expectedBinaryPackageNames(source_dir))

    _updateProgress(progress, 30, GT("Running dpkg-buildpackage"))
    returncode, build_output = _runBuildCommand(progress,
        (dpkg_buildpackage, "-b", "-us", "-uc"), source_dir)
    if build_output:
      output.append(build_output.strip())

    if returncode:
      raise RuntimeError(_failure(GT("dpkg-buildpackage failed"), output))

    built_packages = findBinaryPackages(work_dir)
    if not built_packages:
      message = GT("Build completed but no binary .deb package was found")
      raise RuntimeError(_failure(message, output))

    destinations = [
        os.path.join(out_dir, os.path.basename(path)) for path in built_packages]
    _checkExistingPackages(out_dir, [os.path.basename(path) for path in built_packages])

    _updateProgress(progress, 90, GT("Copying binary packages"))
    for source, destination in zip(built_packages, destinations):
      shutil.copy2(source, destination)

  _updateProgress(progress, 100, GT("Done"))
  return destinations, "\n".join(part for part in output if part)
