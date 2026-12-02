# ****************************************************
# * Copyright © 2026 - Esteban Manuel Navas Martin   *
# ****************************************************
# * This software is licensed under the MIT license. *
# * See: LICENSE.txt for details.                    *
# ****************************************************

## Source package & PPA page.
#
#  Generates a Debian source package (.dsc, source tarballs, .changes) from
#  the current project data with standard tools, validated with lintian.
#
#  @module wizbin.source_ppa

import os

import wx

import ui.app
import ui.page

from dbr.language       import GT
from dbr.sourcebuild    import buildSourcePackage
from libdebreate.ident  import btnid
from libdebreate.ident  import inputid
from libdebreate.ident  import pgid
from ui.button          import CreateButton
from ui.dialog          import ShowErrorDialog
from ui.helper          import GetField
from ui.layout          import BoxSizer
from ui.panel           import BorderedPanel
from ui.progress        import ProgressDialog
from ui.style           import layout as lyt


## IDs for the source packaging options
ID_FMT_NATIVE = wx.NewId()
ID_FMT_QUILT = wx.NewId()


## Detects the running Debian/Ubuntu distribution codename.
#
#  @return
#    \b \e string or \c None
def _detectDistribution():
  try:
    with open("/etc/os-release", "r") as f:
      for line in f:
        if "=" not in line:
          continue
        key, value = line.strip().split("=", 1)
        if key == "VERSION_CODENAME":
          return value
  except OSError:
    pass
  return None


## Source package & PPA page
class Page(ui.page.Page):
  ## Constructor
  #
  #  @param parent
  #    Parent <b><i>wx.Window</i></b> instance
  def __init__(self, parent):
    super().__init__(parent, pgid.SOURCE_PPA)

    # *** Source format *** #

    pnl_format = BorderedPanel(self)

    txt_format = wx.StaticText(pnl_format, label=GT("Source format"))
    self.rb_native = wx.RadioButton(pnl_format, ID_FMT_NATIVE, GT("Native (3.0) — recommended for scripts & data"),
        name=GT("native"), style=wx.RB_GROUP)
    self.rb_quilt = wx.RadioButton(pnl_format, ID_FMT_QUILT, GT("Quilt (3.0) — for existing upstream sources"),
        name=GT("quilt"))

    self.rb_native.SetValue(True)

    # *** Upstream directory (quilt) *** #

    txt_upstream = wx.StaticText(pnl_format, label=GT("Upstream source directory"))
    self.dir_upstream = wx.DirPickerCtrl(pnl_format, wx.ID_ANY, os.getcwd(),
        message=GT("Select the upstream source directory"))

    # *** Distribution (changelog target series) *** #

    txt_distribution = wx.StaticText(pnl_format, label=GT("Distribution (changelog)"))
    self.chc_distribution = wx.Choice(pnl_format, choices=[
        "unstable",
        "noble",
        "jammy",
        "focal",
        "devel",
        ])

    # Auto-detect the running Ubuntu/Debian series
    detected = _detectDistribution()
    if detected and detected not in self.chc_distribution.GetStrings():
      self.chc_distribution.Append(detected)

    if detected:
      self.chc_distribution.SetStringSelection(detected)
    else:
      self.chc_distribution.SetStringSelection("unstable")

    # *** Output directory *** #

    txt_output = wx.StaticText(pnl_format, label=GT("Output directory"))
    self.dir_output = wx.DirPickerCtrl(pnl_format, wx.ID_ANY, os.getcwd(),
        message=GT("Select the output directory"))

    # *** Build button (same style/size as the Build page's) *** #

    btn_build = CreateButton(self, btnid.BUILD, GT("Build Source Package"), "build", 64)

    # *** Log output *** #

    self.txt_log = wx.TextCtrl(self, style=wx.TE_MULTILINE|wx.TE_READONLY|wx.TE_RICH2|wx.HSCROLL)
    self.txt_log.SetMinSize(wx.Size(-1, 180))

    # *** Event Handling *** #

    self.rb_native.Bind(wx.EVT_RADIOBUTTON, self.OnChangeFormat)
    self.rb_quilt.Bind(wx.EVT_RADIOBUTTON, self.OnChangeFormat)
    btn_build.Bind(wx.EVT_BUTTON, self.OnBuildSource)

    # *** Layout *** #

    lyt_format_opts = BoxSizer(wx.VERTICAL)
    lyt_format_opts.Add(self.rb_native, 0)
    lyt_format_opts.Add(self.rb_quilt, 0, wx.TOP, 4)
    lyt_format_opts.Add(txt_upstream, 0, wx.TOP, 10)
    lyt_format_opts.Add(self.dir_upstream, 0, wx.EXPAND|wx.TOP, 3)
    lyt_format_opts.Add(txt_distribution, 0, wx.TOP, 10)
    lyt_format_opts.Add(self.chc_distribution, 0, wx.EXPAND|wx.TOP, 3)
    lyt_format_opts.Add(txt_output, 0, wx.TOP, 10)
    lyt_format_opts.Add(self.dir_output, 0, wx.EXPAND|wx.TOP, 3)

    lyt_format = BoxSizer(wx.HORIZONTAL)
    lyt_format.Add(txt_format, 0, wx.TOP, 3)
    lyt_format.AddSpacer(10)
    lyt_format.Add(lyt_format_opts, 1, wx.EXPAND)

    pnl_format.SetSizer(lyt_format)
    pnl_format.SetAutoLayout(True)

    lyt_buttons = BoxSizer(wx.HORIZONTAL)
    lyt_buttons.Add(btn_build, 1)

    lyt_main = BoxSizer(wx.VERTICAL)
    lyt_main.Add(pnl_format, 0, wx.EXPAND|wx.ALL, 5)
    lyt_main.Add(lyt_buttons, 0, lyt.ALGN_C)
    lyt_main.Add(self.txt_log, 1, wx.EXPAND|wx.ALL, 5)

    self.SetAutoLayout(True)
    self.SetSizer(lyt_main)
    self.Layout()

    self.OnChangeFormat()

  ## @override ui.page.Page.init
  def init(self):
    return True

  ## @override ui.page.Page.toString
  def toString(self):
    return None

  ## @override ui.page.Page.Get
  def Get(self):
    return None

  ## @override ui.page.Page.reset
  def reset(self):
    self.txt_log.SetValue(wx.EmptyString)

  ## Enables/disables the upstream directory picker for the selected format
  def OnChangeFormat(self, event=None): #@UnusedVariable
    self.dir_upstream.Enable(self.rb_quilt.GetValue())

  ## Builds the source package
  def OnBuildSource(self, event=None): #@UnusedVariable
    native = self.rb_native.GetValue()
    upstream_dir = self.dir_upstream.GetPath()
    output_dir = self.dir_output.GetPath()
    distribution = self.chc_distribution.GetStringSelection()

    if not native and not os.path.isdir(upstream_dir):
      ShowErrorDialog(GT("Select a valid upstream source directory for quilt format"))
      return

    if not os.path.isdir(output_dir):
      ShowErrorDialog(GT("Select a valid output directory"))
      return

    # Minimum required fields on the Control page
    pg_control = ui.app.getPage(pgid.CONTROL)
    for input_id in (inputid.PACKAGE, inputid.VERSION, inputid.MAINTAINER, inputid.EMAIL):
      field = GetField(pg_control, input_id)
      if not field or not field.GetValue().strip():
        ShowErrorDialog(GT("Required field is empty on the Control page: {}").format(field.GetName().title() if field else input_id))
        return

    progress = ProgressDialog(ui.app.getMainWindow(), GT("Building source package"),
        GT("Preparing"), maximum=100)

    try:
      changes_file, lintian_output, build_output, warnings = buildSourcePackage(
          output_dir, native=native, upstream_dir=upstream_dir, progress=progress,
          distribution=distribution)
    except RuntimeError as e:
      progress.Destroy()
      ShowErrorDialog(str(e))
      return
    except Exception as e:
      progress.Destroy()
      ShowErrorDialog(GT("Unexpected error while building source package"), str(e))
      return

    progress.Destroy()

    log = []
    if warnings:
      log.append(GT("Completed with warnings:"))
      for warning in warnings:
        log.append("  ⚠ {}".format(warning))
      log.append("")

    log.append(GT("Source package built successfully"))
    log.append("")
    log.append(GT("Artifacts written to: {}").format(os.path.dirname(changes_file)))
    log.append(GT("Changes file: {}").format(os.path.basename(changes_file)))
    log.append("")
    log.append(GT("=== lintian ==="))
    log.append(lintian_output or GT("(no output)"))

    self.txt_log.SetValue("\n".join(log))
