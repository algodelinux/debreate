
# ****************************************************
# * Copyright (C) 2026 - Esteban Manuel Navas Martin *
# ****************************************************
# * This software is licensed under the MIT license. *
# * See: docs/LICENSE.txt for details.               *
# ****************************************************

import os

import wx_stub as _wx_stub
from dbr.sourcebuild import DISTRIBUTION_CODENAMES
from libdebreate.ident import chkid
from wizbin.source_ppa import DEBIAN_RELEASES, DISTRIBUTIONS, UBUNTU_SERIES
from wizbin.summary import DIST_CHOICES


def init():
  assert DIST_CHOICES == DEBIAN_RELEASES + UBUNTU_SERIES, \
      "Summary must offer the same distributions as the other selectors"
  assert DIST_CHOICES == DISTRIBUTIONS, \
      "Summary distribution set drifted from the shared one"
  assert DIST_CHOICES, "DIST_CHOICES is empty"
  assert DIST_CHOICES[0] == "unstable", "'unstable' must be the default target"
  for codename in DIST_CHOICES:
    assert codename in DISTRIBUTION_CODENAMES, "unknown codename: {}".format(codename)
  assert chkid.BUILD_DEB != chkid.BUILD_SRC, "build target ids must differ"
