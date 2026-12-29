"""WSL command adapter for the native Windows Build binary backend."""

import ntpath
import os
import re
import subprocess
import sys

from dbr.language import GT


DEFAULT_DISTRO = "Debian"


def enabled():
  """Return whether commands should be executed through WSL."""
  if sys.platform != "win32" or os.environ.get("MSYSTEM"):
    return False
  return os.environ.get("DEBREATE_WSL") == "1" or bool(getattr(sys, "frozen", False))


def getDistro():
  """Return the configured WSL distribution."""
  return os.environ.get("DEBREATE_WSL_DISTRO", "").strip() or DEFAULT_DISTRO


def getExecutable():
  """Return the WSL launcher executable."""
  return os.environ.get("DEBREATE_WSL_EXE", "").strip() or "wsl.exe"


def toWslPath(path):
  """Convert a Windows drive, WSL UNC, or POSIX path for use inside WSL."""
  path = os.fspath(path)
  unc = re.match(r"^\\\\(?:wsl\$|wsl\.localhost)\\[^\\]+\\(.*)$", path,
      flags=re.IGNORECASE)
  if unc:
    return "/" + unc.group(1).lstrip("\\/").replace("\\", "/")

  drive, tail = ntpath.splitdrive(path)
  if re.match(r"^[A-Za-z]:$", drive):
    tail = tail.replace("\\", "/").lstrip("/")
    return "/mnt/{}/{}".format(drive[0].lower(), tail)

  return path.replace("\\", "/")


def command(args, cwd=None):
  """Build a WSL command, converting its working directory and path arguments."""
  converted = [os.fspath(args[0])]
  converted.extend(toWslPath(arg) for arg in args[1:])
  result = [getExecutable(), "-d", getDistro()]
  if cwd is not None:
    result.extend(("--cd", toWslPath(cwd)))
  result.append("--exec")
  result.extend(converted)
  return result


def _unavailableError():
  message = GT("WSL is not available. Install it with: wsl --install -d {}")
  return RuntimeError(message.format(getDistro()))


def run(args, cwd=None, **kwargs):
  """Run a command locally or through WSL, depending on the active backend."""
  if not enabled():
    return subprocess.run(args, cwd=cwd, **kwargs)
  try:
    return subprocess.run(command(args, cwd), **kwargs)
  except FileNotFoundError as error:
    raise _unavailableError() from error


def popen(args, cwd=None, **kwargs):
  """Open a local or WSL subprocess with streaming output."""
  if not enabled():
    return subprocess.Popen(args, cwd=cwd, **kwargs)
  try:
    return subprocess.Popen(command(args, cwd), **kwargs)
  except FileNotFoundError as error:
    raise _unavailableError() from error


def requireTool(name):
  """Return a tool name if it is installed in the configured WSL distro."""
  result = run(("bash", "-lc", "command -v \"$1\"", "bash", name),
      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
  output = result.stdout.strip()
  if result.returncode or not output:
    message = GT("Missing required tool '{}' in WSL distribution '{}'. Install the Debian build tools with: wsl -u root -d {} --exec bash -lc \"apt-get update && apt-get install -y build-essential dpkg-dev fakeroot lintian\"")
    error = message.format(name, getDistro(), getDistro())
    if output:
      error = "{}\n\n{}".format(error, output)
    raise RuntimeError(error)
  return name
