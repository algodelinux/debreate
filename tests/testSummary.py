
# ****************************************************
# * Copyright (C) 2026 - Esteban Manuel Navas Martin *
# ****************************************************
# * This software is licensed under the MIT license. *
# * See: docs/LICENSE.txt for details.               *
# ****************************************************

import os

from dbr.sourcebuild import DISTRIBUTION_CODENAMES
from libdebreate.ident import chkid
from wizbin.summary import DIST_CHOICES


def init():
  assert DIST_CHOICES, "DIST_CHOICES is empty"
  assert DIST_CHOICES[0] == "unstable", "'unstable' must be the default target"
  for codename in DIST_CHOICES:
    assert codename in DISTRIBUTION_CODENAMES, "unknown codename: {}".format(codename)
  assert chkid.BUILD_DEB != chkid.BUILD_SRC, "build target ids must differ"
