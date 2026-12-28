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

import ui.app
import ui.page

from dbr.icon          import Icon
from dbr.language      import GT
from globals.bitmaps   import LOGO
from libdebreate.ident import menuid
from libdebreate.ident import pgid
from ui.button         import AccentButton
from ui.layout         import BoxSizer


## The initial wizard page
class Page(ui.page.Page):
  def __init__(self, parent):
    super().__init__(parent, pgid.GREETING)

    # --- Welcome title with logo ---
    title_font = wx.Font(18, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD)
    subtitle_font = wx.Font(11, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)

    m1 = GT("Welcome to Debreate!")
    m2 = GT("Debreate aids in building packages for installation on Debian based systems.")
    m3 = GT("Use the page buttons in the left sidebar, the navigation arrows, or the \"Page\" menu to navigate through the program.")
    m4 = GT("For some information on Debian packages use the reference links in the \"Help\" menu.")

    # Logo
    logo_bmp = Icon(LOGO, 64)
    img_logo = wx.StaticBitmap(self, bitmap=logo_bmp)

    # Title
    lbl_title = wx.StaticText(self, label=m1)
    lbl_title.SetFont(title_font)

    # Subtitle
    lbl_sub = wx.StaticText(self, label=m2)
    lbl_sub.SetFont(subtitle_font)
    lbl_sub.Wrap(500)

    # Quick action buttons
    btn_new = AccentButton(self, menuid.NEW, GT("New Project"))
    btn_open = wx.Button(self, menuid.OPEN, GT("Open Project"))
    btn_build_binary = wx.Button(self, menuid.SRCBINARY, GT("Build binary"))
    btn_help = wx.Button(self, menuid.HELP, GT("Help"))

    btn_new.Bind(wx.EVT_BUTTON, self.__onNew)
    btn_open.Bind(wx.EVT_BUTTON, self.__onOpen)
    btn_build_binary.Bind(wx.EVT_BUTTON, self.__onBuildBinary)
    btn_help.Bind(wx.EVT_BUTTON, self.__onHelp)

    lyt_actions = BoxSizer(wx.HORIZONTAL)
    lyt_actions.Add(btn_new, 0, wx.ALL, 5)
    lyt_actions.Add(btn_open, 0, wx.ALL, 5)
    lyt_actions.Add(btn_build_binary, 0, wx.ALL, 5)
    lyt_actions.Add(btn_help, 0, wx.ALL, 5)

    # Info text
    lbl_info = wx.StaticText(self, label="{}\n\n{}".format(m3, m4))
    lbl_info.SetFont(subtitle_font)
    lbl_info.Wrap(500)

    # --- Layout ---
    lyt_header = BoxSizer(wx.HORIZONTAL)
    lyt_header.Add(img_logo, 0, wx.ALIGN_CENTER_VERTICAL|wx.RIGHT, 15)
    lyt_header.Add(lbl_title, 0, wx.ALIGN_CENTER_VERTICAL)

    lyt_main = BoxSizer(wx.VERTICAL)
    lyt_main.Add(lyt_header, 0, wx.EXPAND|wx.ALL, 20)
    lyt_main.Add(lbl_sub, 0, wx.LEFT|wx.RIGHT|wx.BOTTOM, 20)
    lyt_main.Add(lyt_actions, 0, wx.LEFT|wx.BOTTOM, 20)
    lyt_main.Add(lbl_info, 1, wx.EXPAND|wx.ALL, 20)

    self.SetAutoLayout(True)
    self.SetSizer(lyt_main)
    self.Layout()

  def __onNew(self, event):
    main_win = ui.app.getMainWindow()
    if main_win:
      main_win.OnProjectNew(event)

  def __onOpen(self, event):
    main_win = ui.app.getMainWindow()
    if main_win:
      main_win.OnProjectOpen(event)

  def __onBuildBinary(self, event):
    main_win = ui.app.getMainWindow()
    if main_win:
      main_win.OnSourceBinary(event)

  def __onHelp(self, event):
    main_win = ui.app.getMainWindow()
    if main_win:
      main_win.OnHelp(event)

  ## @override ui.page.Page.init
  def init(self):
    return True

  ## @override ui.page.Page.toString
  def toString(self):
    return None

  ## @override ui.page.Page.reset
  def reset(self):
    pass
