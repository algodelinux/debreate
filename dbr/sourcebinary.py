"""Build binary Debian packages from an existing source package."""

import os
import shutil
import tempfile

from dbr.language import GT
from dbr.sourcebuild import runWithProgress


def _updateProgress(progress, percent, message):
  if progress:
    try:
      progress.Update(percent, message)
    except Exception:
      pass


def _requireTool(name):
  executable = shutil.which(name)
  if not executable:
    message = GT("Missing required tool: {} (install the 'dpkg-dev' package)")
    raise RuntimeError(message.format(name))
  return executable


def _failure(message, output):
  details = "\n".join(part for part in output if part)
  return "{}\n\n{}".format(message, details) if details else message


def findBinaryPackages(directory):
  """Return the binary .deb files directly inside a directory."""
  return sorted(
      os.path.join(directory, name) for name in os.listdir(directory)
      if name.endswith(".deb") and os.path.isfile(os.path.join(directory, name)))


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
    returncode, extract_output = runWithProgress(progress,
        (dpkg_source, "--extract", dsc_path, source_dir), cwd=work_dir)
    if extract_output:
      output.append(extract_output.strip())

    if returncode:
      raise RuntimeError(_failure(GT("dpkg-source failed"), output))

    if not os.path.isdir(source_dir):
      raise RuntimeError(GT("dpkg-source did not create the source tree"))

    _updateProgress(progress, 30, GT("Running dpkg-buildpackage"))
    returncode, build_output = runWithProgress(progress,
        (dpkg_buildpackage, "-b", "-us", "-uc"), cwd=source_dir)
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
    for destination in destinations:
      if os.path.lexists(destination):
        message = GT("Binary package already exists: {}")
        raise RuntimeError(message.format(destination))

    _updateProgress(progress, 90, GT("Copying binary packages"))
    for source, destination in zip(built_packages, destinations):
      shutil.copy2(source, destination)

  _updateProgress(progress, 100, GT("Done"))
  return destinations, "\n".join(part for part in output if part)
