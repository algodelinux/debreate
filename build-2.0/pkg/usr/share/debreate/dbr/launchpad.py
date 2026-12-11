# ****************************************************
# * Copyright © 2026 - Esteban Manuel Navas Martin   *
# ****************************************************
# * This software is licensed under the MIT license. *
# * See: LICENSE.txt for details.                    *
# ****************************************************

## Launchpad integration helpers.
#
#  Wraps 'launchpadlib' to authenticate against Launchpad (OAuth, token
#  cached in the user's config directory) and to manage Personal Package
#  Archives (PPAs). Requires the 'python3-launchpadlib' package, which is
#  only a Recommends of debreate, so every call degrades gracefully to a
#  clear error message when the module is not installed.
#
#  @module dbr.launchpad

import os

from dbr.language import GT

## Launchpad service to talk to
SERVICE_ROOT = "production"

## Application name shown on the Launchpad authorization page
APP_NAME = "debreate"

## Default keyserver used to publish GPG public keys
KEYSERVER = "keyserver.ubuntu.com"


## Returns the directory where the OAuth credentials are cached.
#
#  @return
#    \b \e string : path to the debreate config directory
def GetCredentialsDir():
  conf_dir = os.path.join(os.path.expanduser("~"), ".config", "debreate")

  if not os.path.isdir(conf_dir):
    os.makedirs(conf_dir, exist_ok=True)

  return conf_dir


## Returns an authenticated Launchpad handle.
#
#  On first use the default browser is opened so the user can authorize
#  debreate; the resulting token is cached and reused silently afterwards.
#
#  @return
#    \b \e Launchpad object
#  @exception
#    \b \e RuntimeError : launchpadlib is not installed or login failed
def Login():
  try:
    from launchpadlib.launchpad import Launchpad

  except ImportError:
    raise RuntimeError(GT(
        "The 'launchpadlib' module is not installed.\n"
        "Install it with: sudo apt install python3-launchpadlib"))

  return Launchpad.login_with(APP_NAME, SERVICE_ROOT,
      credential_save_path=GetCredentialsDir())


## Lists the PPAs of the logged-in user.
#
#  @return
#    \b \e list : [{name, display_name, description, url}, ...]
def GetPPAs():
  lp = Login()
  ppas = []

  for ppa in lp.me.ppas:
    ppas.append({
      "name": ppa.name,
      "display_name": ppa.displayname,
      "description": ppa.description or "",
      "url": ppa.web_link,
      })

  return ppas


## Creates a new PPA for the logged-in user.
#
#  @param name
#    \b \e string : short name, lowercase letters/digits/dashes
#  @param display_name
#    \b \e string : human-readable name shown on Launchpad
#  @param description
#    \b \e string : free-form description
#  @return
#    \b \e dict : {owner, name, address, url} of the created PPA
def CreatePPA(name, display_name, description):
  lp = Login()
  ppa = lp.me.createPPA(name=name, displayname=display_name,
      description=description)

  return {
    "owner": lp.me.name,
    "name": ppa.name,
    "address": "ppa:{}/{}".format(lp.me.name, ppa.name),
    "url": ppa.web_link,
    }


## Returns the Launchpad profile URL where a new GPG key can be registered.
#
#  @return
#    \b \e string : URL
def GetGPGKeysURL():
  return "https://launchpad.net/people/+me/+editpgpkeys"
