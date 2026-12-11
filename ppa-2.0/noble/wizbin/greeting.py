# ****************************************************
# * Copyright © 2023 - Jordan Irwin (AntumDeluge)    *
# ****************************************************
# * This software is licensed under the MIT license. *
# * See: LICENSE.txt for details.                    *
# ****************************************************

## @module wizbin.greeting

import wx

import ui.app
import ui.page

from dbr.language       import GT
from libdbr.logger      import Logger
from libdebreate        import appinfo
from libdebreate.ident  import btnid
from libdebreate.ident  import pgid
from ui.button          import CreateButton
from ui.layout          import BoxSizer
from ui.style           import layout as lyt


_logger = Logger(__name__)


## Welcome page shown at the start of the wizard.
##
#  First page of the wizard: it introduces Debreate and points to the
#  manual for further details.
class Page(ui.page.Page):
  ## Constructor
  #
  #  @param parent
  #    Parent <b><i>wx.Window</i></b> instance
  def __init__(self, parent):
    super().__init__(parent, pgid.GREETING)

    # *** Welcome message *** #

    self.txt_welcome = wx.TextCtrl(self, style=wx.TE_MULTILINE|wx.TE_READONLY)
    self.txt_welcome.SetMinSize(wx.Size(-1, 220))
    self.UpdateWelcome()

    # *** Manual button *** #

    btn_manual = CreateButton(self, btnid.HELP, GT("View Manual"))

    # *** Event Handling *** #

    btn_manual.Bind(wx.EVT_BUTTON, self.OnManual)

    # *** Layout *** #

    lyt_buttons = BoxSizer(wx.HORIZONTAL)
    lyt_buttons.AddStretchSpacer()
    lyt_buttons.Add(btn_manual, 0)
    lyt_buttons.AddStretchSpacer()

    lyt_main = BoxSizer(wx.VERTICAL)
    lyt_main.AddSpacer(10)
    lyt_main.Add(wx.StaticText(self, label=GT("Welcome to Debreate!")), 0, lyt.ALGN_L|wx.LEFT, 5)
    lyt_main.AddSpacer(5)
    lyt_main.Add(self.txt_welcome, 0, wx.EXPAND|wx.LEFT|wx.RIGHT, 5)
    lyt_main.AddSpacer(10)
    lyt_main.Add(lyt_buttons, 0, lyt.ALGN_C)

    self.SetAutoLayout(True)
    self.SetSizer(lyt_main)
    self.Layout()

  ## Fills the welcome text.
  def UpdateWelcome(self):
    lines = [
        GT("Debreate builds Debian binary packages (.deb) and source packages using a simple wizard."),
        GT("Fill in the pages listed in the side menu to describe your package."),
        GT("The Summary page shows which data are complete before building."),
        GT("Use File \u2192 Quick Build (F9) to build the binary package, or the Build page to build a source package."),
        GT("Save your work as a Debreate project (.dbp) with File \u2192 Save Project (Ctrl+S) and reopen it later."),
        GT("Press F1 or choose Help \u2192 Manual at any time to open the user manual."),
        ]
    self.txt_welcome.SetValue("\n".join(lines))

  ## Opens the offline manual, same as the 'Help' menu item.
  def OnManual(self, event=None): #@UnusedVariable
    ui.app.getMainWindow().OnHelp()

  ## Directives when page is added to wizard.
  def init(self):
    pass

  ## The greeting page holds no data to export.
  #
  #  @return
  #    Always `None`.
  def toString(self):
    return None

  ## The greeting page has no fields to reset.
  def reset(self):
    pass
