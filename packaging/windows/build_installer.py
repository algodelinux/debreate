"""Build the native Windows Debreate application and Inno Setup installer."""

import argparse
import os
import shutil
import struct
import subprocess
import sys


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
BUILD_DIR = os.path.join(ROOT, "build", "windows")
STAGE_DIR = os.path.join(BUILD_DIR, "stage")
SPEC_PATH = os.path.join(ROOT, "packaging", "windows", "debreate.spec")
INNO_SCRIPT = os.path.join(ROOT, "packaging", "windows", "debreate.iss")
APP_DIRS = (
    "dbr", "f_export", "fields", "globals", "input", "lib", "startup",
    "system", "ui", "util", "wizbin",
    )


def readVersion():
  """Read the Debian package version and convert it to a Windows version."""
  with open(os.path.join(ROOT, "build.conf"), "r", encoding="utf-8") as config:
    for line in config:
      key, separator, value = line.partition("=")
      if separator and key.strip() == "version":
        return value.strip().replace("-", ".")
  raise RuntimeError("Version not found in build.conf")


def projectModules():
  """Return static and dynamically loaded modules for PyInstaller."""
  modules = {"wx", "wx.adv", "wx.html", "wx.html2"}
  for directory in APP_DIRS:
    base = os.path.join(ROOT, "lib") if directory == "lib" else ROOT
    source_dir = os.path.join(ROOT, directory)
    for current, dirs, files in os.walk(source_dir):
      dirs[:] = [item for item in dirs if item != "__pycache__"]
      for filename in files:
        if not filename.endswith(".py"):
          continue
        path = os.path.join(current, filename)
        relative = os.path.relpath(path, base)
        parts = list(relative[:-3].split(os.sep))
        if parts[-1] == "__init__":
          parts.pop()
        if parts:
          modules.add(".".join(parts))
  return sorted(modules)


def stageFiles():
  """Stage application resources and compiled translations for packaging."""
  if os.path.isdir(STAGE_DIR):
    shutil.rmtree(STAGE_DIR)
  os.makedirs(STAGE_DIR)

  for directory in ("bitmaps", "templates", "docs", "data"):
    shutil.copytree(os.path.join(ROOT, directory), os.path.join(STAGE_DIR, directory))

  for filename in ("LICENSE.txt", "README.md"):
    shutil.copy2(os.path.join(ROOT, filename), os.path.join(STAGE_DIR, filename))

  sys.path.insert(0, ROOT)
  sys.path.insert(0, os.path.join(ROOT, "lib"))
  from dbr.language import compileMO, parsePO

  locale_root = os.path.join(ROOT, "locale")
  for language in os.listdir(locale_root):
    po_path = os.path.join(locale_root, language, "debreate.po")
    if not os.path.isfile(po_path):
      continue
    mo_path = os.path.join(STAGE_DIR, "locale", language, "LC_MESSAGES", "debreate.mo")
    compileMO(parsePO(po_path), mo_path)

  shutil.copy2(
      os.path.join(ROOT, "packaging", "windows", "configure-wsl.cmd"),
      os.path.join(STAGE_DIR, "configure-wsl.cmd"))
  shutil.copy2(
      os.path.join(ROOT, "docs", "windows-wsl.md"),
      os.path.join(STAGE_DIR, "README-WSL.md"))
  return STAGE_DIR


def generateIcon():
  """Generate a PNG-backed Windows icon from the existing artwork."""
  os.makedirs(BUILD_DIR, exist_ok=True)
  source = os.path.join(ROOT, "bitmaps", "icon", "64", "logo.png")
  target = os.path.join(BUILD_DIR, "Debreate.ico")
  with open(source, "rb") as image:
    png = image.read()
  if png[:8] != b"\x89PNG\r\n\x1a\n" or png[12:16] != b"IHDR":
    raise RuntimeError("Invalid PNG application icon: {}".format(source))
  width, height = struct.unpack(">II", png[16:24])
  if not (1 <= width <= 256 and 1 <= height <= 256):
    raise RuntimeError("Application icon dimensions must fit in an ICO entry")
  header = struct.pack("<HHH", 0, 1, 1)
  entry = struct.pack(
      "<BBBBHHII", 0 if width == 256 else width, 0 if height == 256 else height,
      0, 0, 1, 32, len(png), 22)
  with open(target, "wb") as icon:
    icon.write(header + entry + png)
  return target


def writeVersionInclude():
  """Write the generated Inno Setup version include."""
  os.makedirs(BUILD_DIR, exist_ok=True)
  target = os.path.join(BUILD_DIR, "version.iss")
  with open(target, "w", encoding="utf-8", newline="\n") as include:
    include.write('#define DebreateVersion "{}"\n'.format(readVersion()))
  return target


def runPyInstaller():
  """Build the onedir application with resources beside the executable."""
  subprocess.run([
      sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
      "--distpath", os.path.join(BUILD_DIR, "dist"),
      "--workpath", os.path.join(BUILD_DIR, "pyinstaller"),
      SPEC_PATH,
      ], cwd=ROOT, check=True)


def findInnoSetup():
  """Locate the Inno Setup 6 command-line compiler."""
  candidates = [
      os.environ.get("ISCC"),
      shutil.which("ISCC.exe"),
      r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
      r"C:\Program Files\Inno Setup 6\ISCC.exe",
      ]
  for candidate in candidates:
    if candidate and os.path.isfile(candidate):
      return candidate
  raise RuntimeError("Inno Setup 6 was not found; install it with 'choco install innosetup'")


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--stage-only", action="store_true",
      help="only stage resources, translations, icon, and version files")
  parser.add_argument("--skip-installer", action="store_true",
      help="build the application without compiling the Inno Setup installer")
  options = parser.parse_args()

  stageFiles()
  generateIcon()
  writeVersionInclude()
  if options.stage_only:
    return 0

  runPyInstaller()
  if not options.skip_installer:
    subprocess.run([findInnoSetup(), INNO_SCRIPT], cwd=ROOT, check=True)
  return 0


if __name__ == "__main__":
  sys.exit(main())
