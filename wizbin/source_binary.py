"""Build binary packages directly from a Debian source package."""

import os

import wx

import ui.app
import ui.page

import dbr.theme

from dbr.language import GT
from dbr.sourcebinary import buildBinaryFromSource
from dbr.sourceimport import readSourceInfo
from libdebreate.ident import btnid
from libdebreate.ident import pgid
from ui.button import AccentButton
from ui.dialog import ShowErrorDialog
from ui.layout import BoxSizer
from ui.output import TerminalLog
from ui.panel import BorderedPanel
from ui.progress import ProgressDialog
from wizbin.source_import import _DscPicker


class Page(ui.page.Page):
  """Page for building binary packages from a source .dsc file."""

  def __init__(self, parent):
    super().__init__(parent, pgid.SOURCE_BINARY)

    self.__fields = None

    self.pnl_source = BorderedPanel(self)
    txt_source = wx.StaticText(self.pnl_source, label=GT("Source package (.dsc)"))
    self.file_dsc = _DscPicker(self.pnl_source)

    self.pnl_info = BorderedPanel(self)
    txt_info = wx.StaticText(self.pnl_info, label=GT("Package information"))
    self.txt_info = TerminalLog(self.pnl_info)
    self.txt_info.SetMinSize(wx.Size(-1, 100))

    self.pnl_build = BorderedPanel(self)
    txt_output = wx.StaticText(self.pnl_build, label=GT("Output directory"))
    self.txt_output = wx.TextCtrl(self.pnl_build)
    self.btn_browse_output = wx.Button(self.pnl_build, wx.ID_ANY, "...")
    self.txt_output_note = wx.StaticText(self.pnl_build,
        label=GT("The .deb files are copied here after a successful build. "
          "Existing files are not overwritten."))
    self.txt_requirements = wx.StaticText(self.pnl_build,
        label=GT("Requires dpkg-dev and the build dependencies declared by "
          "the source package."))
    self.txt_warning = wx.StaticText(self.pnl_build,
        label=GT("Build uses the package's debian/rules and may execute "
          "arbitrary code. Only build source packages you trust."))
    self.btn_build = AccentButton(self.pnl_build, btnid.BUILD, GT("Build binary"))
    self.btn_build.Enable(False)

    self.pnl_result = BorderedPanel(self)
    self.txt_result = wx.StaticText(self.pnl_result, label=wx.EmptyString)
    self.txt_log = TerminalLog(self.pnl_result, style=wx.HSCROLL)
    self.txt_log.SetMinSize(wx.Size(-1, 160))

    self.file_dsc.Bind(wx.EVT_FILEPICKER_CHANGED, self.OnDscPicked)
    self.btn_browse_output.Bind(wx.EVT_BUTTON, self.OnBrowseOutput)
    self.btn_build.Bind(wx.EVT_BUTTON, self.OnBuildBinary)

    lyt_source = BoxSizer(wx.VERTICAL)
    lyt_source.Add(txt_source, 0, wx.LEFT|wx.RIGHT, 4)
    lyt_source.Add(self.file_dsc, 0, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP, 4)
    lyt_source.AddSpacer(6)
    self.pnl_source.SetSizer(lyt_source)
    self.pnl_source.SetAutoLayout(True)

    lyt_info = BoxSizer(wx.VERTICAL)
    lyt_info.Add(txt_info, 0)
    lyt_info.Add(self.txt_info, 0, wx.EXPAND|wx.TOP, 3)
    self.pnl_info.SetSizer(lyt_info)
    self.pnl_info.SetAutoLayout(True)

    lyt_output = BoxSizer(wx.HORIZONTAL)
    lyt_output.Add(self.txt_output, 1, wx.EXPAND)
    lyt_output.Add(self.btn_browse_output, 0, wx.LEFT, 6)

    lyt_build = BoxSizer(wx.VERTICAL)
    lyt_build.Add(txt_output, 0)
    lyt_build.Add(lyt_output, 0, wx.EXPAND|wx.TOP, 3)
    lyt_build.Add(self.txt_output_note, 0, wx.TOP, 6)
    lyt_build.Add(self.txt_requirements, 0, wx.TOP, 6)
    lyt_build.Add(self.txt_warning, 0, wx.TOP, 6)
    lyt_build.Add(self.btn_build, 0, wx.TOP, 10)
    self.pnl_build.SetSizer(lyt_build)
    self.pnl_build.SetAutoLayout(True)

    lyt_result = BoxSizer(wx.VERTICAL)
    lyt_result.Add(self.txt_result, 0, wx.BOTTOM, 6)
    lyt_result.Add(self.txt_log, 1, wx.EXPAND)
    self.pnl_result.SetSizer(lyt_result)
    self.pnl_result.SetAutoLayout(True)

    lyt_main = BoxSizer(wx.VERTICAL)
    lyt_main.Add(self.pnl_source, 0, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP, 20)
    lyt_main.Add(self.pnl_info, 0, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP, 20)
    lyt_main.Add(self.pnl_build, 0, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP, 20)
    lyt_main.Add(self.pnl_result, 1, wx.EXPAND|wx.ALL, 20)

    self.txt_output_note.Wrap(620)
    self.txt_requirements.Wrap(620)
    self.txt_warning.Wrap(620)
    self.SetAutoLayout(True)
    self.SetSizer(lyt_main)
    self.Layout()
    self.__updateInfo()

  def init(self):
    """Initialize the page."""
    return True

  def toString(self):
    """Return no project data for this action page."""
    return None

  def Get(self):
    """Return no project data for this action page."""
    return None

  def reset(self):
    """Clear the selected source, output and build result."""
    self.__fields = None
    self.file_dsc.SetPath("")
    self.txt_output.SetValue(wx.EmptyString)
    self.txt_result.SetLabel(wx.EmptyString)
    self.txt_log.SetValue(wx.EmptyString)
    self.__updateInfo()

  def __updateInfo(self):
    if not self.__fields:
      self.txt_info.SetValue(GT("Select a source package (.dsc)"))
      self.btn_build.Enable(False)
      return

    lines = [
        GT("Package: {}").format(self.__fields.get("Source", GT("(unknown)"))),
        GT("Version: {}").format(self.__fields.get("Version", GT("(unknown)"))),
        GT("Binary: {}").format(self.__fields.get("Binary", GT("(unknown)"))),
        ]
    self.txt_info.SetValue("\n".join(lines))
    self.btn_build.Enable(True)

  def OnDscPicked(self, _event=None):
    """Read the selected source package and set the default output directory."""
    dsc_path = self.file_dsc.GetPath()
    self.__fields = None
    self.txt_result.SetLabel(wx.EmptyString)
    self.txt_log.SetValue(wx.EmptyString)

    if dsc_path and os.path.isfile(dsc_path):
      try:
        self.__fields = readSourceInfo(dsc_path)
        default_output = os.path.join(os.path.dirname(os.path.abspath(dsc_path)),
            "debreate-binary")
        self.txt_output.SetValue(default_output)
      except (RuntimeError, OSError) as error:
        ShowErrorDialog(str(error))

    self.__updateInfo()

  def OnBrowseOutput(self, _event=None):
    """Open a directory chooser for the binary packages."""
    dialog = wx.DirDialog(self, GT("Select the output directory"),
        self.txt_output.GetValue() or os.getcwd(),
        style=wx.DD_DEFAULT_STYLE|wx.DD_NEW_DIR_BUTTON)
    path = dialog.GetPath() if dialog.ShowModal() == wx.ID_OK else None
    dialog.Destroy()
    if path:
      self.txt_output.SetValue(path)

  def OnBuildBinary(self, _event=None):
    """Build the selected source package and display the result."""
    dsc_path = self.file_dsc.GetPath()
    out_dir = self.txt_output.GetValue().strip()

    if not self.__fields or not os.path.isfile(dsc_path):
      ShowErrorDialog(GT("Select a valid source package (.dsc)"))
      return

    if not out_dir:
      ShowErrorDialog(GT("Select an output directory"))
      return

    failure = None
    progress = None
    self.btn_build.Enable(False)

    try:
      progress = ProgressDialog(ui.app.getMainWindow(),
          GT("Building binary package"), GT("Extracting source package"),
          maximum=100, style=wx.PD_APP_MODAL)
      packages, output = buildBinaryFromSource(dsc_path, out_dir, progress=progress)
    except RuntimeError as error:
      failure = (GT("Binary package build failed"), error)
    except Exception as error:
      failure = (GT("Unexpected error while building the deb package"), error)
    finally:
      if progress is not None:
        progress.Destroy()
      self.btn_build.Enable(True)

    if failure is not None:
      self.__showFailure(*failure)
      return

    self.txt_result.SetForegroundColour(
        wx.Colour(getattr(dbr.theme, "SUCCESS_COLOR", "#28a745")))
    self.txt_result.SetLabel(GT("✓ {} binary package(s) built").format(len(packages)))
    lines = [output] if output else []
    lines.extend(GT("Binary package: {}").format(path) for path in packages)
    self.txt_log.SetValue("\n\n".join(lines))

  def __showFailure(self, message, error):
    self.txt_result.SetForegroundColour(wx.Colour("#c0392b"))
    self.txt_result.SetLabel(GT("Build failed"))
    self.txt_log.SetValue(str(error))
    ShowErrorDialog(message, str(error))
