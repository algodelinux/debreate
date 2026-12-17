
# ****************************************************** #
# * Copyright © 2016-2023 - Jordan Irwin (AntumDeluge) * #
# *                                                    * #
# * This software is licensed under the MIT license.   * #
# * See: LICENSE.txt for details.                      * #
# ****************************************************** #

## Import an existing Debian source package (.dsc) as a Debreate project
## and optionally sign & upload it to a PPA.
#
#  Unlike the 'Source & PPA' page, no source package is built here: the
#  artifacts are the ones already present next to the picked .dsc.
#
#  @module wizbin.source_import

import os
import re
import threading

import wx

import ui.app
import ui.page

import dbr.theme

from dbr.config           import GetDistributionList
from dbr.config           import GetPPATarget
from dbr.config           import SetPPATarget
from dbr.language         import GT
from dbr.launchpad        import CreatePPA
from dbr.launchpad        import GetGPGKeysURL
from dbr.launchpad        import KEYSERVER
from dbr.sourceimport     import buildDebFromProject
from dbr.sourceimport     import copyChangesForDistribution
from dbr.sourceimport     import exportProjectForDistribution
from dbr.sourceimport     import findChangesFile
from dbr.sourceimport     import getProjectPathForSource
from dbr.sourceimport     import prepareProjectFromSource, sourceHasCopyright
from dbr.sourceimport     import readChangesDistribution
from dbr.sourceimport     import readSourceInfo
from libdebreate.ident    import btnid
from libdebreate.ident    import pgid
from ui.button            import AccentButton
from ui.dialog            import ConfirmationDialog
from ui.dialog            import ShowErrorDialog
from ui.layout            import BoxSizer
from ui.output          import TerminalLog
from ui.panel             import BorderedPanel
from ui.progress          import ProgressDialog
from ui.progress          import ProgressSlice
from ui.progress          import TimedProgressDialog
from wizbin.source_ppa    import DISTRIBUTIONS
from wizbin.source_ppa    import GPGKeyDialog
from wizbin.source_ppa    import NewPPADialog
from wizbin.source_ppa    import StepBadge
from wizbin.source_ppa    import PPA_GENERIC_SERIES
from wizbin.source_ppa    import UBUNTU_SERIES
from wizbin.source_ppa    import _detectDistribution
from wizbin.source_ppa    import _listSecretKeys
from wizbin.source_ppa    import _runWithProgress


## File picker that shows a translatable placeholder while no file is chosen.
#
#  wx.FilePickerCtrl renders an empty value as '(None)', which cannot be
#  translated; this composite shows a real message instead.
class _DscPicker(wx.Panel):
  ## Constructor
  def __init__(self, parent):
    super().__init__(parent)

    self.__handler = None
    self.__path = None

    self.txt_path = wx.TextCtrl(self, style=wx.TE_READONLY)
    self.btn_browse = AccentButton(self, wx.ID_ANY, "...")

    lyt = BoxSizer(wx.HORIZONTAL)
    lyt.AddSpacer(2)
    lyt.Add(self.txt_path, 1, wx.EXPAND)
    lyt.Add(self.btn_browse, 0, wx.LEFT, 10)
    lyt.AddSpacer(2)

    self.SetSizer(lyt)
    self.SetAutoLayout(True)

    self.__showPlaceholder()

    self.btn_browse.Bind(wx.EVT_BUTTON, self.OnBrowse)

  ## Stores the handler fired when a new file is picked
  def Bind(self, event, handler):
    self.__handler = handler

  ## Current path, or an empty string when no file is selected
  def GetPath(self):
    return self.__path or ""

  ## Updates the displayed path without firing the change handler
  def SetPath(self, path):
    self.__path = path

    if path:
      self.txt_path.SetValue(path)
      self.txt_path.SetForegroundColour(
          wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOWTEXT))

    else:
      self.__showPlaceholder()

  ## Shows the translatable placeholder instead of '(None)'
  def __showPlaceholder(self):
    self.txt_path.SetValue("(None)")
    self.txt_path.SetForegroundColour(wx.Colour(128, 128, 128))

  ## Opens the file dialog & fires the change handler on success
  def OnBrowse(self, event=None): #@UnusedVariable
    dialog = wx.FileDialog(self, GT("Select the source package (.dsc)"),
        wildcard="Source package (*.dsc)|*.dsc",
        style=wx.FD_OPEN|wx.FD_FILE_MUST_EXIST)

    if dialog.ShowModal() != wx.ID_OK:
      dialog.Destroy()
      return

    path = dialog.GetPath()
    dialog.Destroy()

    self.SetPath(path)

    if self.__handler:
      self.__handler()


## Source package import page
class Page(ui.page.Page):
  ## Constructor
  #
  #  @param parent
  #    Parent <b><i>wx.Window</i></b> instance
  def __init__(self, parent):
    super().__init__(parent, pgid.SOURCE_IMPORT)

    # *** Import flow: create project -> sign artifacts -> upload to PPA *** #

    self.__dsc_path = None
    self.__changes_file = None
    self.__project_file = None
    self.__built_deb = None
    self.__signed = False
    self.__signed_changes = {}
    self.__step = 1

    # *** Source package *** #

    self.pnl_source = BorderedPanel(self)

    txt_source = wx.StaticText(self.pnl_source, label=GT("Source package (.dsc)"))
    self.file_dsc = _DscPicker(self.pnl_source)

    # *** Read-only package information *** #

    self.pnl_info = BorderedPanel(self)

    txt_info = wx.StaticText(self.pnl_info, label=GT("Package information"))
    self.txt_info = TerminalLog(self.pnl_info)
    self.txt_info.SetValue(GT("Select a source package (.dsc)"))
    self.txt_info.SetMinSize(wx.Size(-1, 150))

    # *** Import flow (fixed-height stepper) *** #

    self.pnl_flow = BorderedPanel(self)

    # Step indicator: a badge + a label per step
    self.__step_marks = []
    self.__step_labels = []

    for step_no, step_label in ((1, GT("Build Deb Package")),
        (2, GT("Sign")),):
      mark = StepBadge(self.pnl_flow, step_no)
      self.__step_marks.append(mark)

      lbl = wx.StaticText(self.pnl_flow, label=step_label)
      self.__step_labels.append(lbl)

    # Content of the active step: only one of these is shown at a time
    self.pnl_step_build = wx.Panel(self.pnl_flow)
    txt_build_dists = wx.StaticText(self.pnl_step_build,
        label=GT("Distributions (one package per distribution)"))

    dist_choices = list(DISTRIBUTIONS)

    for NAME in GetDistributionList():
      if NAME not in dist_choices:
        dist_choices.append(NAME)

    self.lst_build_distributions = wx.CheckListBox(self.pnl_step_build, choices=dist_choices)
    self.lst_build_distributions.SetMinSize(wx.Size(-1, 96))

    detected = _detectDistribution()

    if detected and detected not in dist_choices:
      self.lst_build_distributions.Append(detected)

    # No distribution is checked by default: the binary build is optional
    # (a 'Continue' button allows skipping to the Sign Artifacts step)

    btn_build = AccentButton(self.pnl_step_build, btnid.BUILD, GT("Build Deb Package"))
    btn_build.Bind(wx.EVT_BUTTON, self.OnBuildDeb)

    self.btn_continue = AccentButton(self.pnl_step_build, wx.ID_ANY, GT("Continue"))
    self.btn_continue.Bind(wx.EVT_BUTTON, self.OnContinueBuild)

    self.pnl_step_sign = wx.Panel(self.pnl_flow)
    txt_gpgkey = wx.StaticText(self.pnl_step_sign, label=GT("GPG key"))
    self.chc_gpgkey = wx.Choice(self.pnl_step_sign)
    self.__refreshGPGKeys()

    txt_sign_note = wx.StaticText(self.pnl_step_sign,
        label=GT("The .dsc and .changes files are signed with the selected key"))

    btn_gpgnew = AccentButton(self.pnl_step_sign, wx.ID_ANY, GT("Create GPG Key..."))
    btn_gpgnew.Bind(wx.EVT_BUTTON, self.OnCreateGPGKey)

    btn_sign = AccentButton(self.pnl_step_sign, wx.ID_ANY, GT("Sign"))

    # *** Optional 'Publish to PPA' (not a flow step) *** #
    # The panel is always visible but stays disabled until the artifacts
    # of the current build are signed & a concrete Ubuntu series exists.
    self.pnl_step_upload = wx.Panel(self.pnl_flow)
    self.txt_publish = wx.StaticText(self.pnl_step_upload,
        label=GT("Publish to PPA (optional - available after signing)"))
    txt_ppa = wx.StaticText(self.pnl_step_upload, label=GT("PPA target"))
    self.txt_ppa = wx.TextCtrl(self.pnl_step_upload, value=GetPPATarget())
    self.btn_ppanew = AccentButton(self.pnl_step_upload, wx.ID_ANY, GT("New PPA..."))
    self.btn_ppanew.Bind(wx.EVT_BUTTON, self.OnNewPPA)
    self.btn_upload = AccentButton(self.pnl_step_upload, wx.ID_ANY, GT("Upload to PPA"))
    self.__setPublishEnabled(False)

    # Target series: Launchpad builds the series named in the 'Distribution'
    # field of the .changes file, so one signed .changes copy is generated &
    # signed in the Sign Artifacts step per checked series, and uploaded in
    # the next step. PPAs only build Ubuntu series, so only those are offered.
    txt_distributions = wx.StaticText(self.pnl_step_sign, label=GT("Distributions"))

    self.lst_distributions = wx.CheckListBox(self.pnl_step_sign,
        choices=list(UBUNTU_SERIES))
    self.lst_distributions.SetMinSize(wx.Size(-1, 96))

    txt_sign_dists_note = wx.StaticText(self.pnl_step_sign,
        label=GT("One signed .changes copy is generated per checked distribution"))

    # Optional: a copy of the project file sealed per checked series
    # ('<package>~<series>.dbp'), for series that need their own packaging
    self.chk_export_project = wx.CheckBox(self.pnl_step_sign,
        label=GT("Export a project copy per checked distribution"))

    detected = _detectDistribution()

    if detected in UBUNTU_SERIES:
      self.lst_distributions.Check(self.lst_distributions.FindString(detected))

    self.__step_font = self.__step_labels[0].GetFont()

    # One-line result of the last completed step
    self.txt_step_result = wx.StaticText(self.pnl_flow, label=wx.EmptyString)
    self.txt_step_result.SetForegroundColour(
        wx.Colour(getattr(dbr.theme, "SUCCESS_COLOR", "#28a745")))

    # *** Log output *** #

    self.txt_log = TerminalLog(self.pnl_flow, style=wx.HSCROLL)
    self.txt_log.SetMinSize(wx.Size(-1, 90))

    # *** Event Handling *** #

    self.file_dsc.Bind(wx.EVT_FILEPICKER_CHANGED, self.OnDscPicked)
    btn_sign.Bind(wx.EVT_BUTTON, self.OnSignArtifacts)
    self.btn_upload.Bind(wx.EVT_BUTTON, self.OnUploadToPPA)

    # *** Layout *** #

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

    lyt_steps = BoxSizer(wx.HORIZONTAL)
    lyt_steps.AddStretchSpacer()

    for i in range(len(self.__step_marks)):
      if i:
        lyt_steps.AddSpacer(8)
        lyt_steps.Add(wx.StaticText(self.pnl_flow, label="\u2192"), 0, wx.ALIGN_CENTER_VERTICAL)
        lyt_steps.AddSpacer(8)

      lyt_steps.Add(self.__step_marks[i], 0, wx.ALIGN_CENTER_VERTICAL)
      lyt_steps.AddSpacer(6)
      lyt_steps.Add(self.__step_labels[i], 0, wx.ALIGN_CENTER_VERTICAL)

    lyt_steps.AddStretchSpacer()

    lyt_step_build_buttons = BoxSizer(wx.HORIZONTAL)
    lyt_step_build_buttons.Add(btn_build, 0)
    lyt_step_build_buttons.Add(self.btn_continue, 0, wx.LEFT, 6)

    lyt_step_build = BoxSizer(wx.VERTICAL)
    lyt_step_build.Add(txt_build_dists, 0)
    lyt_step_build.Add(self.lst_build_distributions, 0, wx.EXPAND|wx.TOP, 3)
    lyt_step_build.Add(lyt_step_build_buttons, 0, wx.TOP, 6)

    self.pnl_step_build.SetSizer(lyt_step_build)
    self.pnl_step_build.SetAutoLayout(True)

    lyt_sign_row = BoxSizer(wx.HORIZONTAL)
    lyt_sign_row.Add(txt_gpgkey, 0, wx.ALIGN_CENTER_VERTICAL|wx.LEFT, 6)
    lyt_sign_row.Add(self.chc_gpgkey, 1, wx.EXPAND|wx.LEFT, 6)
    lyt_sign_row.Add(btn_sign, 0, wx.LEFT, 6)

    lyt_step_sign = BoxSizer(wx.VERTICAL)
    lyt_step_sign.Add(lyt_sign_row, 0, wx.EXPAND)
    lyt_step_sign.Add(txt_sign_note, 0, wx.LEFT|wx.TOP, 3)
    lyt_step_sign.Add(txt_distributions, 0, wx.TOP, 6)
    lyt_step_sign.Add(self.lst_distributions, 0, wx.EXPAND|wx.TOP, 3)
    lyt_step_sign.Add(txt_sign_dists_note, 0, wx.LEFT|wx.TOP, 3)
    lyt_step_sign.Add(self.chk_export_project, 0, wx.LEFT|wx.TOP, 3)
    lyt_step_sign.Add(btn_gpgnew, 0, wx.TOP, 6)

    self.pnl_step_sign.SetSizer(lyt_step_sign)
    self.pnl_step_sign.SetAutoLayout(True)

    lyt_ppa_row = BoxSizer(wx.HORIZONTAL)
    lyt_ppa_row.Add(txt_ppa, 0, wx.ALIGN_CENTER_VERTICAL|wx.LEFT, 6)
    lyt_ppa_row.Add(self.txt_ppa, 1, wx.EXPAND|wx.LEFT, 6)
    lyt_ppa_row.Add(self.btn_ppanew, 0, wx.LEFT, 6)
    lyt_ppa_row.Add(self.btn_upload, 0, wx.LEFT|wx.RIGHT, 6)

    lyt_step_upload = BoxSizer(wx.VERTICAL)
    lyt_step_upload.Add(self.txt_publish, 0, wx.LEFT|wx.TOP, 6)
    lyt_step_upload.Add(lyt_ppa_row, 0, wx.EXPAND)

    self.pnl_step_upload.SetSizer(lyt_step_upload)
    self.pnl_step_upload.SetAutoLayout(True)

    lyt_flow = BoxSizer(wx.VERTICAL)
    lyt_flow.Add(lyt_steps, 0, wx.EXPAND|wx.TOP|wx.BOTTOM, 8)
    lyt_flow.Add(self.pnl_step_build, 0, wx.EXPAND)
    lyt_flow.Add(self.pnl_step_sign, 0, wx.EXPAND)
    lyt_flow.Add(self.pnl_step_upload, 0, wx.EXPAND)
    lyt_flow.Add(self.txt_step_result, 0, wx.TOP, 6)
    lyt_flow.Add(self.txt_log, 1, wx.EXPAND|wx.TOP, 6)

    self.pnl_flow.SetSizer(lyt_flow)
    self.pnl_flow.SetAutoLayout(True)

    lyt_main = BoxSizer(wx.VERTICAL)
    lyt_main.Add(self.pnl_source, 0, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP, 20)
    lyt_main.Add(self.pnl_info, 0, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP, 20)
    lyt_main.Add(self.pnl_flow, 1, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP|wx.BOTTOM, 20)

    self.SetAutoLayout(True)
    self.SetSizer(lyt_main)
    self.Layout()

    self.__setStep(1)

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
    self.__dsc_path = None
    self.__changes_file = None
    self.__project_file = None
    self.__built_deb = None
    self.__signed = False
    self.__signed_changes = {}
    self.txt_step_result.SetLabel(wx.EmptyString)
    self.__setPublishEnabled(False)
    self.__setStep(1)

  ## Sets the active step of the import flow (1: build, 2: sign;
  #  any step > 2 marks every badge as done)
  def __setStep(self, step):
    self.__step = step

    clr_done = wx.Colour(getattr(dbr.theme, "SUCCESS_COLOR", "#28a745"))
    clr_active = wx.Colour(dbr.theme.ACCENT_COLOR)
    if dbr.theme.isDarkSurfaces():
      clr_pending = wx.Colour("#30363d")
      clr_pending_fg = wx.Colour("#b6bac2")

    else:
      clr_pending = wx.Colour("#e4e5ec")
      clr_pending_fg = wx.Colour("#8a8fa0")

    for n, mark in enumerate(self.__step_marks, 1):
      if n < step:
        mark.SetState(clr_done, "\u2713", wx.WHITE)

      elif n == step:
        mark.SetState(clr_active, str(n), wx.WHITE)

      else:
        mark.SetState(clr_pending, str(n), clr_pending_fg)

    for n, lbl in enumerate(self.__step_labels, 1):
      lbl.SetFont(lbl.GetFont().MakeBold() if n == step else self.__step_font)
      lbl.Refresh()

    self.pnl_step_build.Show(step == 1)
    self.pnl_step_sign.Show(step == 2)
    self.pnl_step_upload.Show()

    self.pnl_flow.Layout()
    self.Layout()

  ## Enables/disables the optional 'Publish to PPA' controls
  def __setPublishEnabled(self, enabled):
    self.txt_publish.Enable(enabled)
    self.txt_ppa.Enable(enabled)
    self.btn_ppanew.SetAccentEnabled(enabled)
    self.btn_upload.SetAccentEnabled(enabled)

  ## Fills the package information preview from the picked .dsc
  def __UpdateInfo(self):
    dsc_path = self.file_dsc.GetPath()

    if not dsc_path or not os.path.isfile(dsc_path):
      self.txt_info.SetValue(GT("Select a source package (.dsc)"))
      return

    try:
      fields = readSourceInfo(dsc_path)

    except RuntimeError as e:
      self.txt_info.SetValue(GT("Could not read package information:\n\n{}").format(e))
      return

    changes_file = findChangesFile(fields, dsc_path)

    lines = [
        GT("Package: {}").format(fields.get("Source", GT("(unknown)"))),
        GT("Version: {}").format(fields.get("Version", GT("(unknown)"))),
        GT("Binary: {}").format(fields.get("Binary", GT("(unknown)"))),
        "",
        GT("Changes file: {}").format(os.path.basename(changes_file) if changes_file
            else GT("(not found)")),
        ]

    self.txt_info.SetValue("\n".join(lines))

  ## Called when a new .dsc is picked
  def OnDscPicked(self, event=None): #@UnusedVariable
    dsc_path = self.file_dsc.GetPath()

    self.__dsc_path = dsc_path if dsc_path and os.path.isfile(dsc_path) else None
    self.__changes_file = None
    self.__project_file = None
    self.__built_deb = None
    self.__signed = False
    self.__signed_changes = {}
    self.__setPublishEnabled(False)

    if self.__dsc_path:
      try:
        self.__changes_file = findChangesFile(readSourceInfo(self.__dsc_path),
            self.__dsc_path)
      except RuntimeError:
        self.__changes_file = None

    if self.__changes_file:
      dist = readChangesDistribution(self.__changes_file)

      if dist and dist in UBUNTU_SERIES:
        self.lst_distributions.SetCheckedStrings([dist])

    # If a project for this source already exists, load it instead of
    # forcing a new one to be created
    if self.__dsc_path:
      try:
        project_path = getProjectPathForSource(self.__dsc_path)

      except (RuntimeError, OSError):
        project_path = None

      if project_path and os.path.isfile(project_path):
        self.__project_file = project_path

    self.__UpdateInfo()

    if self.__project_file:
      self.txt_step_result.SetLabel(GT("\u2713 Project loaded"))
      self.txt_log.SetValue(GT("Existing project loaded: {}").format(self.__project_file))
      self.__setStep(1)

    else:
      # The project is created automatically when the source package is
      # picked; the former 'Create Project' button/step was removed
      self.__createProject()

  ## Creates the .dbp project file from the picked source package.
  #
  #  Called automatically when a new .dsc is picked and no project exists
  #  yet for that source.
  def __createProject(self):
    if not self.__dsc_path:
      ShowErrorDialog(GT("Select a valid source package (.dsc)"))
      return

    # Ask before overwriting an existing project file
    try:
      source_name = readSourceInfo(self.__dsc_path)["Source"]

    except (RuntimeError, OSError):
      source_name = None

    if source_name:
      try:
        project_path = getProjectPathForSource(self.__dsc_path)

      except (RuntimeError, OSError):
        project_path = None

      if project_path and os.path.isfile(project_path):
        confirm = ConfirmationDialog(ui.app.getMainWindow(),
            GT("Project file already exists"),
            GT("The project file '{}' already exists.\n\nOverwrite it?").format(project_path))

        if not confirm.Confirmed():
          confirm.Destroy()
          return

        confirm.Destroy()

    # Launchpad warns about sources without a copyright file; give the user
    # the chance to select one before the project is created
    copyright_path = None

    if not sourceHasCopyright(self.__dsc_path):
      confirm = ConfirmationDialog(ui.app.getMainWindow(),
          GT("Copyright file missing"),
          GT("The source package does not include a copyright file.\n\n"
            "Would you like to select one to include in the project?"))

      confirmed = confirm.Confirmed()
      confirm.Destroy()

      if confirmed:
        picker = wx.FileDialog(ui.app.getMainWindow(), GT("Select a copyright file"),
            style=wx.FD_OPEN)

        if picker.ShowModal() == wx.ID_OK:
          copyright_path = picker.GetPath()

        picker.Destroy()

    progress = ProgressDialog(ui.app.getMainWindow(),
        GT("Importing project from source package"), GT("Preparing"), maximum=100)

    try:
      project_file, warnings = prepareProjectFromSource(self.__dsc_path, progress=progress,
          copyright_path=copyright_path)

    except RuntimeError as e:
      progress.Destroy()
      ShowErrorDialog(str(e))
      return

    except Exception as e:
      progress.Destroy()
      ShowErrorDialog(GT("Unexpected error while importing the source package"), str(e))
      return

    progress.Destroy()

    self.__project_file = project_file

    log = [GT("Project file: {}").format(project_file)]

    for warning in warnings:
      log.append("  \u26a0 {}".format(warning))

    if not self.__changes_file:
      log.append(GT("\u26a0 No .changes file found next to the .dsc; signing & uploading need one"))

    log.append(GT("\u2713 Project created"))
    self.txt_step_result.SetLabel(GT("\u2713 Project created"))

    self.txt_log.SetValue("\n".join(log))
    self.__setStep(1)

  ## Skips the binary build & moves on to the Sign Artifacts step
  def OnContinueBuild(self, event=None): #@UnusedVariable
    if not self.__project_file or not os.path.isfile(self.__project_file):
      ShowErrorDialog(GT("The project file is missing - select a valid source package (.dsc)"))
      return

    self.__built_deb = None

    log = [GT("Skipped: no binary packages built")]
    self.txt_step_result.SetLabel(GT("\u2713 Build skipped"))
    self.txt_log.AppendText("\n\n" + "\n".join(log))
    self.__setStep(2)

  ## Builds a binary .deb package from the created project file
  def OnBuildDeb(self, event=None): #@UnusedVariable
    if not self.__project_file or not os.path.isfile(self.__project_file):
      ShowErrorDialog(GT("The project file is missing - select a valid source package (.dsc)"))
      return

    if self.__dsc_path:
      out_dir = os.path.dirname(os.path.abspath(self.__dsc_path))
    else:
      out_dir = os.path.dirname(os.path.abspath(self.__project_file))

    distributions = list(self.lst_build_distributions.GetCheckedStrings())

    if not distributions:
      ShowErrorDialog(GT("Check at least one distribution"))
      return

    progress = ProgressDialog(ui.app.getMainWindow(),
        GT("Building deb packages"), GT("Preparing"), maximum=100)

    log = []
    failed = False
    built = 0
    total = len(distributions)

    for index, dist in enumerate(distributions):
      progress.Update(int(index * 100 / total),
          GT("Building for {}... ({}/{})").format(dist, index + 1, total))

      # Map each package's 0-100 progress onto its slice of the whole batch
      slice_progress = ProgressSlice(progress, index, total)

      log.append(GT("Building for {}...").format(dist))

      try:
        deb_path, output = buildDebFromProject(self.__project_file, out_dir,
            distribution=dist, progress=slice_progress)

      except RuntimeError as e:
        failed = True
        log.append(GT("=== Build failed ===\n{}\n").format(e))
        continue

      except Exception as e:
        progress.Destroy()
        ShowErrorDialog(GT("Unexpected error while building the deb package"), str(e))
        return

      built += 1
      self.__built_deb = deb_path
      log.append(GT("Deb package ({}): {}").format(dist, deb_path))

      if output:
        log.append(output.strip())

    progress.Destroy()

    if failed and not built:
      self.txt_step_result.SetLabel(GT("Build failed"))
      ShowErrorDialog(GT("Package build failed"))
      self.txt_log.AppendText("\n\n" + "\n".join(log))
      return

    if failed:
      self.txt_step_result.SetLabel(GT("\u26a0 Built with failures"))

    else:
      self.txt_step_result.SetLabel(GT("\u2713 {} deb package(s) built").format(built))

    log.append(GT("\u2713 {} deb package(s) built").format(built))

    self.txt_log.AppendText("\n\n" + "\n".join(log))
    self.__setStep(2)

  ## Repopulates the GPG key choice from the user's keyring
  def __refreshGPGKeys(self):
    self.chc_gpgkey.Clear()

    for label, fpr in _listSecretKeys():
      self.chc_gpgkey.Append(label, fpr)

    # Pre-select the user's first secret key, if any
    if self.chc_gpgkey.GetCount():
      self.chc_gpgkey.SetSelection(0)

  ## Signs the .dsc & .changes of the imported source package
  def OnSignArtifacts(self, event=None): #@UnusedVariable
    if not self.__dsc_path or not os.path.isfile(self.__dsc_path):
      ShowErrorDialog(GT("Select a valid source package (.dsc)"))
      return

    if not self.__changes_file or not os.path.isfile(self.__changes_file):
      ShowErrorDialog(GT("No .changes file found next to the .dsc file"))
      return

    selection = self.chc_gpgkey.GetSelection()

    if selection == wx.NOT_FOUND or not self.chc_gpgkey.GetClientData(selection):
      ShowErrorDialog(GT("No GPG secret key found - create one with 'Create GPG Key...'"))
      return

    fpr = self.chc_gpgkey.GetClientData(self.chc_gpgkey.GetSelection())

    distributions = list(self.lst_distributions.GetCheckedStrings())

    if not distributions:
      ShowErrorDialog(GT("Check at least one distribution"))
      return

    # Distribution of the source package: per-series copies keep the
    # plain version when it already targets the checked series
    original_distribution = readChangesDistribution(self.__changes_file)

    log = [GT("=== debsign ===")]
    failed = False
    self.__signed_changes = {}

    progress = ProgressDialog(ui.app.getMainWindow(), GT("Signing artifacts"),
        GT("Waiting for the GPG passphrase prompt..."))

    try:
      # The shared .dsc & the original .changes are signed once
      for artifact in (self.__dsc_path, self.__changes_file):
        # NOTE: pass a basename + cwd: devscripts tools break on paths
        # containing spaces
        returncode, output = _runWithProgress(progress,
            ("debsign", "-k", fpr, os.path.basename(artifact)),
            cwd=os.path.dirname(artifact))

        if returncode:
          failed = True
          log.append(GT("Failed to sign {}:").format(os.path.basename(artifact)))

        else:
          log.append(GT("Signed {}").format(os.path.basename(artifact)))

        if output:
          log.append(output)

      if not failed:
        # Binary entries are stripped from the copies: a PPA only accepts
        # source uploads, and the .deb files may have been rebuilt
        try:
          with open(self.__changes_file, "r", encoding="utf-8") as f:
            changes_text = f.read()

          if re.search(r"^ \S+ \d+ \S+( \S+)? \S+\.deb\r?\n", changes_text, re.M):
            log.append(GT("Removed binary package entries from the .changes (a PPA only accepts source uploads)"))

        except (IOError, OSError):
          pass

        # One signed .changes copy per checked distribution; Launchpad builds
        # the series named in the 'Distribution' field of the .changes file
        for dist in distributions:
          try:
            changes_file, series_dsc = copyChangesForDistribution(self.__changes_file, dist)

          except (IOError, OSError, RuntimeError) as e:
            failed = True
            log.append(GT("Could not prepare a .changes file for {}").format(dist))
            if str(e):
              log.append(str(e))
            continue

          if changes_file != self.__changes_file:
            # A copy targeting another series gets its own '~<series>' version,
            # so the per-series .dsc must be signed as well
            if series_dsc:
              # Answer 'n' to debsign's "already signed, use the current
              # signature?" prompt: the original signature is stale
              returncode, output = _runWithProgress(progress,
                  ("debsign", "-k", fpr, os.path.basename(series_dsc)),
                  input_text="n\n", cwd=os.path.dirname(series_dsc))

              if output:
                log.append(output)

              if returncode:
                failed = True
                log.append(GT("Failed to sign {}").format(os.path.basename(series_dsc)))
                continue

            # Answer 'n' to debsign's "already signed, use the current
            # signature?" prompt: the copy has different checksums, so the
            # old signature would be invalid and dput would reject it
            returncode, output = _runWithProgress(progress,
                ("debsign", "-k", fpr, os.path.basename(changes_file)),
                input_text="n\n", cwd=os.path.dirname(changes_file))

            if output:
              log.append(output)

            if returncode:
              failed = True
              log.append(GT("Failed to sign {}").format(
                  os.path.basename(changes_file)))
              continue

          log.append(GT("Signed {} ({})").format(
              os.path.basename(changes_file), dist))
          self.__signed_changes[dist] = changes_file

          # Optional: export a project copy sealed for this series
          if self.chk_export_project.GetValue():
            if not self.__project_file or not os.path.isfile(self.__project_file):
              log.append(GT("Could not export the project copy for {}").format(dist))

            else:
              try:
                project_copy = exportProjectForDistribution(self.__project_file,
                    dist, original_distribution)

                log.append(GT("Exported project copy: {}").format(project_copy))

              except (IOError, OSError, RuntimeError) as e:
                log.append(GT("Could not export the project copy for {}").format(dist))
                if str(e):
                  log.append(str(e))

    finally:
      progress.Destroy()

    if failed:
      log.append(GT("Signing failed (is the GPG passphrase prompt available?)"))
      self.__signed = False

    else:
      log.append(GT("All artifacts signed"))
      self.__signed = True
      self.txt_step_result.SetLabel(GT("\u2713 Artifacts signed"))

      # The flow is complete: every step badge shows as done
      self.__setStep(3)

      # The publish controls are available once the artifacts are signed
      self.__setPublishEnabled(True)

    self.txt_log.AppendText("\n\n" + "\n".join(log))

  ## Opens the 'Create GPG Key' dialog & generates a new key
  def OnCreateGPGKey(self, event=None): #@UnusedVariable
    dialog = GPGKeyDialog(ui.app.getMainWindow())
    confirmed = dialog.ShowModal() == wx.ID_OK
    name, email, passphrase = dialog.GetValues()
    dialog.Destroy()

    if not confirmed:
      return

    uid = "{} <{}>".format(name, email)
    known_keys = [fpr for _, fpr in _listSecretKeys()]

    cmd = ["gpg", "--batch", "--yes", "--quick-generate-key", uid, "ed25519", "sign", "0"]

    if passphrase:
      cmd = ["gpg", "--batch", "--yes", "--pinentry-mode", "loopback",
          "--passphrase-fd", "0", "--quick-generate-key", uid, "ed25519", "sign", "0"]

    log = [GT("=== gpg ==="), GT("Creating a new GPG key for {}...").format(uid)]

    progress = ProgressDialog(ui.app.getMainWindow(), GT("Creating GPG Key"),
        GT("Generating key..."))

    try:
      returncode, output = _runWithProgress(progress, cmd, input_text=(passphrase or None))

    finally:
      progress.Destroy()

    if returncode:
      log.append(GT("Key creation failed:"))
      if output:
        log.append(output)
      self.txt_log.AppendText("\n\n" + "\n".join(log))
      ShowErrorDialog(GT("Failed to create the GPG key"), details=output)
      return

    # Detect the new key as the one that was not in the keyring before
    new_keys = [fpr for _, fpr in _listSecretKeys() if fpr not in known_keys]
    fpr = new_keys[-1] if new_keys else None

    if not fpr:
      log.append(GT("Warning: could not detect the new key fingerprint"))
      self.txt_log.AppendText("\n\n" + "\n".join(log))
      return

    log.append(GT("Key created: {}").format(fpr))

    # Publish the public key so Launchpad can find it
    progress = ProgressDialog(ui.app.getMainWindow(), GT("Publishing Key"),
        GT("Uploading public key to {}...").format(KEYSERVER))

    try:
      returncode, output = _runWithProgress(progress,
          ("gpg", "--send-keys", "--keyserver", KEYSERVER, fpr))

    finally:
      progress.Destroy()

    if returncode:
      log.append(GT("Warning: could not upload the key to {}").format(KEYSERVER))
      if output:
        log.append(output)

    else:
      log.append(GT("Public key uploaded to {}").format(KEYSERVER))

    self.__refreshGPGKeys()

    # Preselect the new key
    for i in range(self.chc_gpgkey.GetCount()):
      if self.chc_gpgkey.GetClientData(i) == fpr:
        self.chc_gpgkey.SetSelection(i)
        break

    self.txt_step_result.SetLabel(GT("\u2713 GPG key created"))
    self.txt_log.AppendText("\n\n" + "\n".join(log))

    # Copy the fingerprint & offer to open the Launchpad confirmation page
    if wx.TheClipboard and wx.TheClipboard.Open():
      wx.TheClipboard.SetData(wx.TextDataObject(fpr))
      wx.TheClipboard.Close()

    confirm = ConfirmationDialog(ui.app.getMainWindow(),
        GT("Confirm the key on Launchpad"),
        GT("The fingerprint was copied to the clipboard.\n"
            "Launchpad requires you to confirm the key on your account before\n"
            "a PPA accepts packages signed with it.\n\nOpen the Launchpad page now?"))

    if confirm.Confirmed():
      wx.LaunchDefaultBrowser(GetGPGKeysURL())

    confirm.Destroy()

  ## Opens the 'Create New PPA' dialog & creates the PPA via the Launchpad API
  def OnNewPPA(self, event=None): #@UnusedVariable
    dialog = NewPPADialog(ui.app.getMainWindow())
    confirmed = dialog.ShowModal() == wx.ID_OK
    name, display_name, description = dialog.GetValues()
    dialog.Destroy()

    if not confirmed:
      return

    log = [GT("=== Launchpad ==="), GT("Creating PPA '{}'...").format(name)]

    progress = TimedProgressDialog(ui.app.getMainWindow(), GT("Creating PPA"),
        GT("Contacting Launchpad (authorize debreate in the browser if asked)..."))
    progress.Start()
    wx.GetApp().Yield()

    def worker():
      try:
        info = CreatePPA(name, display_name, description)
        wx.CallAfter(self.__onPPACreated, progress, info, None)

      except Exception as error:
        wx.CallAfter(self.__onPPACreated, progress, None, str(error))

    threading.Thread(target=worker, daemon=True).start()

  ## Callback run on the main thread when the PPA creation finishes
  def __onPPACreated(self, progress, info, error):
    progress.Stop()

    if error:
      self.txt_log.AppendText("\n\n".join((
          GT("=== Launchpad ==="), GT("PPA creation failed:"), error)))
      ShowErrorDialog(GT("Could not create the PPA"), details=error)
      return

    self.txt_ppa.SetValue(info["address"])
    SetPPATarget(info["address"])

    self.txt_step_result.SetLabel(GT("\u2713 PPA created"))

    self.txt_log.AppendText("\n\n".join((
        GT("=== Launchpad ==="),
        GT("PPA created: {}").format(info["address"]),
        GT("URL: {}").format(info["url"]),
        GT("(A PPA only accepts uploads signed with a GPG key confirmed on the Launchpad account)"),
        )))

  ## Uploads the signed source package to the target PPA
  def OnUploadToPPA(self, event=None): #@UnusedVariable
    if not self.__changes_file or not os.path.isfile(self.__changes_file):
      ShowErrorDialog(GT("Import a source package first"))
      return

    if not self.__signed:
      ShowErrorDialog(GT("Sign the artifacts before uploading"))
      return

    ppa = self.txt_ppa.GetValue().strip()

    if not ppa:
      ShowErrorDialog(GT("Enter the PPA target (e.g. ppa:user/ppa)"))
      return

    # Remember the target for the other pages and the next sessions
    SetPPATarget(ppa)

    if not self.__signed_changes:
      ShowErrorDialog(GT("Sign the artifacts before uploading"))
      return

    log = [GT("=== dput ===")]

    progress = ProgressDialog(ui.app.getMainWindow(), GT("Uploading to PPA"),
        GT("Uploading to {}...").format(ppa))

    failed = False

    try:
      # The per-series .changes files were generated & signed in the
      # 'Sign Artifacts' step; here they are only uploaded
      for dist in sorted(self.__signed_changes):
        changes_file = self.__signed_changes[dist]

        # Modern dput versions skip an upload if a marker '.upload' file
        # exists next to the .changes, even when the previous attempt was
        # rejected by the archive. Remove it so retries are always uploaded
        marker = changes_file + ".upload"

        if os.path.isfile(marker):
          os.remove(marker)

        log.append(GT("Uploading {} ({}) to {}...").format(
            os.path.basename(changes_file), dist, ppa))

        returncode, output = _runWithProgress(progress,
            ("dput", ppa, changes_file), input_text="y\n")

        if output:
          log.append(output)

        if returncode:
          failed = True
          log.append(GT("Upload failed for {}").format(dist))
        else:
          log.append(GT("Upload accepted for {}").format(dist))

    finally:
      progress.Destroy()

    if failed:
      self.txt_step_result.SetLabel(GT("Upload failed"))

    else:
      self.txt_step_result.SetLabel(GT("\u2713 Uploaded to PPA"))

    self.txt_log.AppendText("\n\n" + "\n".join(log))
