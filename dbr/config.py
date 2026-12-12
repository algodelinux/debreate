
# ******************************************************
# * Copyright © 2016-2023 - Jordan Irwin (AntumDeluge) *
# ******************************************************
# * This software is licensed under the MIT license.   *
# * See: LICENSE.txt for details.                      *
# ******************************************************

## Parsing & writing configuration.
#
#  @module dbr.config

import os
import sys

import wx

import libdbr.config

from dbr.functions   import GetBoolean
from dbr.functions   import GetIntTuple
from dbr.functions   import IsIntTuple
from dbr.language    import GT
from libdbr          import paths
from libdbr          import strings
from libdbr.fileio   import readFile
from libdbr.fileio   import writeFile
from libdbr.logger   import Logger


__logger = Logger(__name__)

## Configuration codes
class ConfCode:
  SUCCESS = 0
  ERR_READ = wx.NewId()
  ERR_WRITE = wx.NewId()
  FILE_NOT_FOUND = wx.NewId()
  WRONG_TYPE = wx.NewId()
  KEY_NO_EXIST = wx.NewId()
  KEY_NOT_DEFINED = wx.NewId()

  string = {
    SUCCESS: "SUCCESS",
    ERR_READ: "ERR_READ",
    ERR_WRITE: "ERR_WRITE",
    FILE_NOT_FOUND: "FILE_NOT_FOUND",
    WRONG_TYPE: "WRONG_TYPE",
    KEY_NO_EXIST: "KEY_NO_EXIST",
    KEY_NOT_DEFINED: "KEY_NOT_DEFINED",
  }

# Version of configuration to use
config_version = (1, 1)

# Default configuration
default_config_dir = "{}/.config/debreate".format(paths.getUserHome())
default_config = "{}/config".format(default_config_dir)

# helper class
class _IntPair:
  def __init__(self, value):
    Logger(__name__).deprecated(_IntPair, alt="libdbr.types.Pair")

    self.first = 0
    self.second = 0
    if type(value) in (list, tuple):
      self.first = value[0]
      self.second = value[1]
    else:
      tmp = value.split(",")
      self.first = tmp[0]
      if len(tmp) > 1:
        self.second = tmp[1]
    self.first = int(self.first)
    self.second = int(self.second)

  def __tuple__(self):
    return (self.first, self.second)

  def __call__(self):
    return self.__tuple__()

  def __str__(self):
    return str(self.__tuple__())

  def __eq__(self, other):
    return other == self.__tuple__()

__defaults = {
  "center": "True",
  "maximize": "False",
  "position": "0,0",
  "size": "960,600",
  "theme": "system",
  "projectdir": paths.join(paths.getUserHome(), "Debreate projects"),
  "workingdir": paths.getUserHome(),
  "tooltips": "True",
  "dist_list": ""
}

__defaults_handlers = {
  "center": bool,
  "maximize": bool,
  "position": _IntPair,
  "size": _IntPair,
  "theme": str,
  "projectdir": str,
  "workingdir": str,
  "tooltips": bool,
  "dist_list": str
}

def getConfiguration():
  cfg_user = libdbr.config.get("user")

  ## Reads a comma-separated integer pair, falling back to the default
  #  value if the stored entry is missing or malformed
  #  (prevents IndexError on startup with a corrupted config file)
  def getIntPair(key):
    values = tuple(cfg_user.getList(key, __defaults[key], sep=",", handler=int))
    if len(values) < 2:
      return tuple(int(V) for V in __defaults[key].split(","))
    return values

  return {
    "center": cfg_user.getBool("center", __defaults["center"]),
    "maximize": cfg_user.getBool("maximize", __defaults["maximize"]),
    "position": getIntPair("position"),
    "size": getIntPair("size"),
    "theme": cfg_user.getValue("theme", __defaults["theme"]),
    "projectdir": cfg_user.getValue("projectdir", __defaults["projectdir"]),
    "workingdir": cfg_user.getValue("workingdir", __defaults["workingdir"]),
    "tooltips": cfg_user.getBool("tooltips", __defaults["tooltips"]),
    "dist_list": cfg_user.getValue("dist_list", __defaults["dist_list"])
  }

def getDefault(key):
  if key not in __defaults:
    return None
  return __defaults[key]


## Retrieves a copy of all default configuration values.
#
#  @return
#    \b \e dict : Default key/value pairs.
def getDefaultConfig():
  return dict(__defaults)


## Retrieves the list of user-defined distribution names.
#
#  @return
#    \b \e tuple : Distribution names without duplicates.
def GetDistributionList():
  cfg_user = libdbr.config.get("user")

  if not cfg_user:
    return tuple()

  dist_list = cfg_user.getList("dist_list", __defaults["dist_list"], sep=",")

  names = []
  for NAME in dist_list:
    NAME = NAME.strip()
    if NAME and NAME not in names:
      names.append(NAME)

  return tuple(names)


## Adds a new distribution name to the user configuration, if not already stored.
#
#  @param name
#    \b \e string : Distribution name to remember.
#  @return
#    \b \e boolean : True if the name was added.
def AddDistributionName(name):
  cfg_user = libdbr.config.get("user")

  if not cfg_user:
    __logger.error("cannot add distribution name, user config not initialized")

    return False

  dist_list = list(GetDistributionList())

  if name in dist_list:
    return False

  dist_list.append(name)

  cfg_user.setValue("dist_list", strings.toString(dist_list, ","))
  cfg_user.save()

  return True


## Retrieves the directory where generated project files (.dbp) are stored.
#
#  @return
#    \b \e string : Absolute path to the projects directory.
def GetProjectDir():
  cfg_user = libdbr.config.get("user")

  if not cfg_user:
    project_dir = __defaults["projectdir"]

  else:
    project_dir = cfg_user.getValue("projectdir", __defaults["projectdir"])

  # Make sure the directory exists (e.g. on the first run, before any
  # project has been saved)
  try:
    if not os.path.isdir(project_dir):
      __logger.debug("creating projects directory: {}".format(project_dir))
      os.makedirs(project_dir)

  except OSError as e:
    __logger.error("could not create the projects directory '{}': {}".format(project_dir, e))

  return project_dir


## Stores a new projects directory in the user configuration.
#
#  @param path
#    \b \e string : New projects directory.
def SetProjectDir(path):
  cfg_user = libdbr.config.get("user")

  if not cfg_user:
    __logger.error("cannot set projects directory, user config not initialized")

    return False

  cfg_user.setValue("projectdir", path)
  cfg_user.save()

  return True


## Default PPA target used by the 'Publish to PPA' pages.
DEFAULT_PPA_TARGET = "ppa:algodelinux/ppa"


## Retrieves the last PPA target used in the 'Publish to PPA' pages.
#
#  @return
#    \b \e string : Stored PPA target or the default one.
def GetPPATarget():
  cfg_user = libdbr.config.get("user")

  if not cfg_user:
    return DEFAULT_PPA_TARGET

  return cfg_user.getValue("ppa_target", DEFAULT_PPA_TARGET)


## Stores a new PPA target in the user configuration.
#
#  @param target
#    \b \e string : New PPA target (e.g. 'ppa:user/ppa').
#  @return
#    \b \e boolean : True if the target was stored.
def SetPPATarget(target):
  cfg_user = libdbr.config.get("user")

  if not cfg_user:
    __logger.error("cannot set PPA target, user config not initialized")

    return False

  cfg_user.setValue("ppa_target", target)
  cfg_user.save()

  return True


## @todo Doxygen
def SetDefaultConfigKey(key, value):
  # ~ __logger.deprecated(SetDefaultConfigKey, alt=libdbr.config)

  __defaults[key] = strings.toString(value)


## Function used to create the initial configuration file.
#
#  @param conf
#    File to be written.
#  @return
#    ConfCode.
#  @deprecated
def initialize(conf=default_config):
  __logger.deprecated(initialize)

  cfg_user = libdbr.config.get("user")
  cfg_user.setFile(conf)
  for V in __defaults:
    cfg_user.setValue(V, __defaults[V])
  cfg_user.save()
  return ConfCode.SUCCESS


## Retrieves default configuration value for a key.
#
#  @param key
#    Key identifier.
#  @return
#    Default value for the key or ConfCode.KEY_NO_EXIST.
def GetDefaultConfigValue(key):
  if key in default_config:
    # FIXME: may be returning wrong type
    return strings.fromString(__defaults[key], handler=__defaults_handlers[key])
  return ConfCode.KEY_NO_EXIST


## Checks if value type is correct
def _check_config_values(keys):
  for key in keys:
    try:
      handler = __defaults_handlers[key]
      value = handler(__defaults[key])
      if not isinstance(value, handler):
        sys.stderr.write("Config error:\n")
        sys.stderr.write("  Key: {}\n".format(key))
        sys.stderr.write("  Value: {}\n".format(value))
        sys.stderr.write("  Value type: {}\n".format(type(value)))
        sys.stderr.write("  Target type: {}\n".format(handler))
        sys.stderr.write("Bad value type\n")
        return False
    except KeyError:
      sys.stderr.write("Config error:\n")
      sys.stderr.write("  KeyError: {}\n".format(key))
      return False
  return True
