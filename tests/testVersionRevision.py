
# ****************************************************
# * Copyright (C) 2026 - Esteban Manuel Navas Martin *
# ****************************************************
# * This software is licensed under the MIT license. *
# * See: docs/LICENSE.txt for details.               *
# ****************************************************

import os

from dbr.sourcebuild import getVersionRevision


def init():
  assert getVersionRevision("3.22") == 0, "plain version has no revision"
  assert getVersionRevision("3.22~noble") == 0, "codename without digits"
  assert getVersionRevision("3.22~noble1") == 1, "codename plus revision"
  assert getVersionRevision("3.22~noble12") == 12, "multi-digit revision"
  assert getVersionRevision("3.22~jammy2") == 2, "jammy revision"
  assert getVersionRevision("1.4~beta1") == 0, "non-codename suffix untouched"
