
# ******************************************************
# * Copyright © 2016-2023 - Jordan Irwin (AntumDeluge) *
# ******************************************************
# * This software is licensed under the MIT license.   *
# * See: LICENSE.txt for details.                      *
# ******************************************************

## The initial wizard page.
#
#  @module ui.startpage

import wx

import ui.page

from dbr.language      import GT
from libdebreate.ident import pgid
from ui.layout         import BoxSizer


## The initial wizard page
class Page(ui.page.Page):
  def __init__(self, parent):
    super().__init__(parent, pgid.GREETING)

    m1 = GT("Welcome to Debreate!")
    m2 = GT("Debreate aids in building packages for installation on Debian based systems. Use the page buttons in the left sidebar, the navigation arrows, or the \"Page\" menu to navigate through the program. For some information on Debian packages use the reference links in the \"Help\" menu.")
    str_info = "{}\n\n{}".format(m1, m2)

    # --- Information to be displayed about each mode
    txt_info = wx.StaticText(self, label=str_info)
    # Keep characters within the width of the window
    txt_info.Wrap(600)


    # *** Layout *** #

    lyt_info = wx.GridSizer(1, 1, 0, 0)
    lyt_info.Add(txt_info, 1, wx.ALIGN_CENTER|wx.ALIGN_CENTER_VERTICAL)

    lyt_main = BoxSizer(wx.VERTICAL)
    lyt_main.Add(lyt_info, 1, wx.EXPAND|wx.ALL, 10)

    self.SetAutoLayout(True)
    self.SetSizer(lyt_main)
    self.Layout()

  ## @override ui.page.Page.init
  def init(self):
    return True

  ## @override ui.page.Page.toString
  def toString(self):
    return None

  ## @override ui.page.Page.reset
  def reset(self):
    pass
