# ****************************************************** #
# * Copyright © 2016-2023 - Jordan Irwin (AntumDeluge) * #
# *                                                    * #
# * This software is licensed under the MIT license.   * #
# * See: LICENSE.txt for details.                      * #
# ****************************************************** #

## Copy an existing Debian source package for another distribution.
#
#  The source tarball is extracted, the changelog heading is rewritten
#  with the target distribution and a '~<distribution><rev>' version suffix
#  (the revision is the source's plus one, or 1 when it carries none), and
#  the source is rebuilt with
#  'dpkg-buildpackage -S' so the checksums of the generated artifacts
#  are correct. The artifacts are written to a '<package>_<version>_source'
#  directory inside the Debreate projects directory.
#
#  @module wizbin.source_retarget

import os

import wx

import ui.app
import ui.page

import dbr.theme

from dbr.config             import GetDistributionList
from dbr.config             import GetPPATarget
from dbr.config             import GetProjectDir
from dbr.config             import SetPPATarget
from dbr.language           import GT
from dbr.sourceretarget     import computeTargetVersion
from dbr.sourceretarget     import retargetSourcePackage
from dbr.sourcebuild        import extractVersionCodename
from dbr.sourceimport       import findChangesFile
from dbr.sourceimport       import prepareProjectFromSource
from dbr.sourceimport       import readChangesDistribution
from dbr.sourceimport       import readSourceInfo
from libdebreate.ident      import pgid
from ui.button              import AccentButton
from ui.dialog              import ShowErrorDialog
from ui.layout              import BoxSizer
from ui.output              import TerminalLog
from ui.panel               import BorderedPanel
from ui.progress            import ProgressDialog
from wizbin.source_import   import _DscPicker
from wizbin.source_ppa      import DISTRIBUTIONS
from wizbin.source_ppa      import _detectDistribution
from wizbin.source_ppa      import _listSecretKeys
from wizbin.source_ppa      import _runWithProgress


## Page: copy an existing source package for another distribution.
class Page(ui.page.Page):
  ## Constructor
  #
  #  @param parent
  #    Parent <b><i>wx.Window</i></b> instance
  def __init__(self, parent):
    super().__init__(parent, pgid.SOURCE_RETARGET)

    self.__dsc_path = None
    self.__fields = None

    # *** Source package *** #

    self.pnl_source = BorderedPanel(self)

    txt_source = wx.StaticText(self.pnl_source, label=GT("Source package (.dsc)"))
    self.file_dsc = _DscPicker(self.pnl_source)

    # *** Read-only package information *** #

    self.pnl_info = BorderedPanel(self)

    txt_info = wx.StaticText(self.pnl_info, label=GT("Package information"))
    self.txt_info = TerminalLog(self.pnl_info)
    self.txt_info.SetValue(GT("Select a source package (.dsc)"))
    self.txt_info.SetMinSize(wx.Size(-1, 110))

    # *** Target distribution *** #

    self.pnl_target = BorderedPanel(self)

    txt_distribution = wx.StaticText(self.pnl_target, label=GT("Target distribution"))

    dist_choices = list(DISTRIBUTIONS)

    for NAME in GetDistributionList():
      if NAME not in dist_choices:
        dist_choices.append(NAME)

    detected = _detectDistribution()

    if detected and detected not in dist_choices:
      dist_choices.append(detected)

    self.chc_distribution = wx.Choice(self.pnl_target, choices=dist_choices)

    default_dist = detected if detected in dist_choices else "unstable"
    self.chc_distribution.SetSelection(self.chc_distribution.FindString(default_dist))

    txt_suffix_note = wx.StaticText(self.pnl_target,
        label=GT("Only the '~<distribution>' version suffix changes; the version base is kept and the rebuild revision is incremented (1 when the source carries none)"))

    self.btn_retarget = AccentButton(self.pnl_target, wx.ID_ANY, GT("Copy source"))

    # *** Sign & upload (enabled after a successful copy) *** #

    self.pnl_publish = BorderedPanel(self)

    self.__changes_file = None
    self.__signed = False

    txt_gpgkey = wx.StaticText(self.pnl_publish, label=GT("GPG key"))
    self.chc_gpgkey = wx.Choice(self.pnl_publish)
    self.__refreshGPGKeys()

    self.btn_sign = wx.Button(self.pnl_publish, wx.ID_ANY, GT("Sign"))

    txt_ppa = wx.StaticText(self.pnl_publish, label=GT("PPA target"))
    self.txt_ppa = wx.TextCtrl(self.pnl_publish, value=GetPPATarget())
    self.btn_upload = AccentButton(self.pnl_publish, wx.ID_ANY, GT("Upload to PPA"))

    self.__setPublishEnabled(False)

    # *** Result *** #

    self.pnl_result = BorderedPanel(self)

    self.txt_result = wx.StaticText(self.pnl_result, label=wx.EmptyString)
    self.txt_result.SetForegroundColour(
        wx.Colour(getattr(dbr.theme, "SUCCESS_COLOR", "#28a745")))

    self.txt_log = TerminalLog(self.pnl_result, style=wx.HSCROLL)
    self.txt_log.SetMinSize(wx.Size(-1, 90))

    # *** Event Handling *** #

    self.file_dsc.Bind(wx.EVT_FILEPICKER_CHANGED, self.OnDscPicked)
    self.chc_distribution.Bind(wx.EVT_CHOICE, self.OnChangeDistribution)
    self.btn_retarget.Bind(wx.EVT_BUTTON, self.OnCopySource)
    self.btn_sign.Bind(wx.EVT_BUTTON, self.OnSign)
    self.btn_upload.Bind(wx.EVT_BUTTON, self.OnUpload)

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

    lyt_target = BoxSizer(wx.VERTICAL)
    lyt_target.Add(txt_distribution, 0)
    lyt_target.Add(self.chc_distribution, 0, wx.EXPAND|wx.TOP, 3)
    lyt_target.Add(txt_suffix_note, 0, wx.LEFT|wx.TOP, 3)
    lyt_target.Add(self.btn_retarget, 0, wx.TOP, 8)

    self.pnl_target.SetSizer(lyt_target)
    self.pnl_target.SetAutoLayout(True)

    lyt_publish = BoxSizer(wx.VERTICAL)
    lyt_sign_row = BoxSizer(wx.HORIZONTAL)
    lyt_sign_row.Add(txt_gpgkey, 0, wx.ALIGN_CENTER_VERTICAL|wx.LEFT, 6)
    lyt_sign_row.Add(self.chc_gpgkey, 1, wx.EXPAND|wx.LEFT, 6)
    lyt_sign_row.Add(self.btn_sign, 0, wx.LEFT, 6)
    lyt_publish.Add(lyt_sign_row, 0, wx.EXPAND|wx.TOP, 4)
    lyt_ppa_row = BoxSizer(wx.HORIZONTAL)
    lyt_ppa_row.Add(txt_ppa, 0, wx.ALIGN_CENTER_VERTICAL|wx.LEFT, 6)
    lyt_ppa_row.Add(self.txt_ppa, 1, wx.EXPAND|wx.LEFT, 6)
    lyt_ppa_row.Add(self.btn_upload, 0, wx.LEFT, 6)
    lyt_publish.Add(lyt_ppa_row, 0, wx.EXPAND|wx.TOP, 4)

    self.pnl_publish.SetSizer(lyt_publish)
    self.pnl_publish.SetAutoLayout(True)

    lyt_result = BoxSizer(wx.VERTICAL)
    lyt_result.Add(self.txt_result, 0, wx.TOP, 4)
    lyt_result.Add(self.txt_log, 1, wx.EXPAND|wx.TOP, 6)

    self.pnl_result.SetSizer(lyt_result)
    self.pnl_result.SetAutoLayout(True)

    lyt_main = BoxSizer(wx.VERTICAL)
    lyt_main.Add(self.pnl_source, 0, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP, 20)
    lyt_main.Add(self.pnl_target, 0, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP, 20)
    lyt_main.Add(self.pnl_publish, 0, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP, 20)
    lyt_main.Add(self.pnl_info, 0, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP, 20)
    lyt_main.Add(self.pnl_result, 1, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP|wx.BOTTOM, 20)

    self.SetAutoLayout(True)
    self.SetSizer(lyt_main)
    self.Layout()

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
    self.__fields = None
    self.__changes_file = None
    self.__signed = False
    self.txt_result.SetLabel(wx.EmptyString)
    self.txt_log.SetValue(wx.EmptyString)
    self.txt_info.SetValue(GT("Select a source package (.dsc)"))
    self.__setPublishEnabled(False)
    self.__UpdateInfo()

  ## Current distribution selection, or None when there is none.
  def __GetDistribution(self):
    selected = self.chc_distribution.GetSelection()

    if selected == wx.NOT_FOUND:
      return None

    return self.chc_distribution.GetString(selected)

  ## Destination directory for the copied source, inside the projects
  #  directory (e.g. '~/Debreate projects/pkgsync_3.24~trixie_source').
  def __GetTargetDir(self):
    if not self.__fields or not self.__GetDistribution():
      return None

    package = self.__fields.get("Source", "")
    version = self.__fields.get("Version", "")
    new_version = computeTargetVersion(version, self.__GetDistribution())

    return os.path.join(GetProjectDir(), "{}_{}_source".format(package, new_version))

  ## Refreshes the package information panel and the version preview.
  def __UpdateInfo(self):
    if not self.__fields:
      self.btn_retarget.Enable(False)
      return

    package = self.__fields.get("Source", "?")
    version = self.__fields.get("Version", "?")
    distribution = self.__GetDistribution() or "?"

    lines = [
        "Source: {}".format(package),
        "Version: {}".format(version),
        "Target distribution: {}".format(distribution),
        "Target version: {}".format(computeTargetVersion(version, distribution)),
        "Target directory: {}".format(self.__GetTargetDir()),
        ]

    self.txt_info.SetValue("\n".join(lines))
    self.btn_retarget.Enable(True)

  ## Event handler: a .dsc file is picked.
  def OnDscPicked(self, event=None): #@UnusedVariable
    dsc_path = self.file_dsc.GetPath()

    self.__dsc_path = dsc_path if dsc_path and os.path.isfile(dsc_path) else None
    self.__fields = None
    self.__changes_file = None
    self.__signed = False

    self.txt_result.SetLabel(wx.EmptyString)
    self.txt_log.SetValue(wx.EmptyString)
    self.__setPublishEnabled(False)

    if self.__dsc_path:
      try:
        self.__fields = readSourceInfo(self.__dsc_path)

      except RuntimeError as e:
        ShowErrorDialog(str(e))
        self.__dsc_path = None

    # Default the target distribution to the one the source package
    # already targets: the 'Distribution' field of its .changes, or the
    # '~codename' suffix of its version as a fallback
    if self.__fields:
      dist = None

      try:
        changes = findChangesFile(self.__fields, self.__dsc_path)
        if changes:
          dist = readChangesDistribution(changes)

      except RuntimeError:
        dist = None

      if not dist:
        dist = extractVersionCodename(self.__fields.get("Version", ""))

      if dist:
        idx = self.chc_distribution.FindString(dist)
        if idx != wx.NOT_FOUND:
          self.chc_distribution.SetSelection(idx)

    self.__UpdateInfo()

  ## Event handler: the target distribution changes.
  def OnChangeDistribution(self, event=None): #@UnusedVariable
    self.__UpdateInfo()

  ## Repopulates the GPG key choice from the user's keyring, pre-selecting
  #  the first secret key when one exists.
  def __refreshGPGKeys(self):
    self.chc_gpgkey.Clear()

    for label, fpr in _listSecretKeys():
      self.chc_gpgkey.Append(label, fpr)

    if self.chc_gpgkey.GetCount():
      self.chc_gpgkey.SetSelection(0)

  ## Enables/disables the Sign & Upload controls following the flow:
  #  - Sign is enabled only after a successful 'Copy source'
  #  - Upload to PPA is enabled only after a successful 'Sign'
  def __setPublishEnabled(self, enabled):
    copied = enabled and self.__changes_file is not None
    self.btn_sign.Enable(copied)
    self.btn_upload.Enable(copied and self.__signed)
    self.chc_gpgkey.Enable(copied)
    self.txt_ppa.Enable(copied)

  ## Event handler: sign the copied .changes with the selected GPG key.
  def OnSign(self, event=None): #@UnusedVariable
    if not self.__changes_file or not os.path.isfile(self.__changes_file):
      ShowErrorDialog(GT("Copy a source package first"))
      return

    selection = self.chc_gpgkey.GetSelection()

    if selection == wx.NOT_FOUND or not self.chc_gpgkey.GetClientData(selection):
      ShowErrorDialog(GT("No GPG secret key found - create one first"))
      return

    fpr = self.chc_gpgkey.GetClientData(selection)

    progress = ProgressDialog(ui.app.getMainWindow(), GT("Signing"),
        GT("Waiting for the GPG passphrase prompt..."))

    try:
      # NOTE: pass a basename + cwd: devscripts tools break on paths
      # containing spaces
      returncode, output = _runWithProgress(progress,
          ("debsign", "-k", fpr, os.path.basename(self.__changes_file)),
          cwd=os.path.dirname(self.__changes_file))

    finally:
      progress.Destroy()

    if output:
      self.txt_log.AppendText("\n\n=== debsign ===\n" + output)

    if returncode:
      ShowErrorDialog(GT("Failed to sign {}").format(os.path.basename(self.__changes_file)))
      return

    self.__signed = True
    self.__setPublishEnabled(True)
    self.txt_log.AppendText("\n" + GT("Signed {}").format(os.path.basename(self.__changes_file)))

  ## Event handler: upload the signed .changes to the PPA.
  def OnUpload(self, event=None): #@UnusedVariable
    if not self.__changes_file or not os.path.isfile(self.__changes_file):
      ShowErrorDialog(GT("Copy a source package first"))
      return

    if not self.__signed:
      ShowErrorDialog(GT("Sign the .changes before uploading"))
      return

    ppa = self.txt_ppa.GetValue().strip()

    if not ppa:
      ShowErrorDialog(GT("Enter the PPA target (e.g. ppa:user/ppa)"))
      return

    # Remember the target for the other pages and the next sessions
    SetPPATarget(ppa)

    progress = ProgressDialog(ui.app.getMainWindow(), GT("Uploading to PPA"),
        GT("Uploading to {}...").format(ppa))

    try:
      returncode, output = _runWithProgress(progress,
          ("dput", ppa, os.path.basename(self.__changes_file)),
          input_text="y\n", cwd=os.path.dirname(self.__changes_file))

    finally:
      progress.Destroy()

    log = ["=== dput ==="]

    if output:
      log.append(output)

    if returncode:
      log.append(GT("Upload failed"))
      ShowErrorDialog(GT("Upload failed"), output or GT("dput returned an error"))

    else:
      log.append(GT("Upload accepted") + " ({})".format(ppa))
      log.append(GT("(Launchpad queues the build; check your PPA page or the notification email)"))

    self.txt_log.AppendText("\n\n" + "\n".join(log))

  ## Event handler: copy the source package for the target distribution.
  #
  #  The transformation runs synchronously (it is a fast repackage, not a
  #  compilation); the output of the build is written to the log.
  def OnCopySource(self, event=None): #@UnusedVariable
    if not self.__dsc_path:
      ShowErrorDialog(GT("Select a valid source package (.dsc)"))
      return

    distribution = self.__GetDistribution()

    if not distribution:
      ShowErrorDialog(GT("Select a target distribution"))
      return

    out_dir = self.__GetTargetDir()

    if not out_dir:
      ShowErrorDialog(GT("Select a valid source package (.dsc) and a target distribution"))
      return

    os.makedirs(out_dir, exist_ok=True)

    self.txt_result.SetLabel(wx.EmptyString)
    self.txt_log.SetValue(GT("Copying to {}...").format(distribution))

    progress = ProgressDialog(ui.app.getMainWindow(),
        GT("Copying source package"), GT("Preparing"), maximum=100)

    try:
      artifacts, output = retargetSourcePackage(self.__dsc_path, distribution,
          out_dir=out_dir, progress=progress)

    except RuntimeError as e:
      progress.Destroy()
      self.txt_log.SetValue(str(e))
      ShowErrorDialog(str(e))
      return

    except Exception as e:
      progress.Destroy()
      ShowErrorDialog(GT("Unexpected error while copying the source package"), str(e))
      return

    progress.Destroy()

    # The build output goes first; the list of created files closes
    # the log, where it is easier to spot
    lines = [output.strip()]

    lines.extend([
        "",
        GT("Source package created for {}").format(distribution),
        GT("Target directory: {}").format(out_dir),
        ])

    for PATH in artifacts:
      lines.append(GT("Artifact: {}").format(PATH))

    # Also create a Debreate project (.dbp) named after the NEW version
    # (e.g. 'cubic_2026.12.16~jammy1.dbp'), so the copy can be reopened
    # and rebuilt from the app
    new_dsc = next((P for P in artifacts if P.endswith(".dsc")), None)

    if new_dsc:
      try:
        project_file, proj_warnings = prepareProjectFromSource(new_dsc)
        lines.append(GT("Project: {}").format(project_file))

        for W in proj_warnings:
          lines.append(GT("Warning: {}").format(W))

      except Exception as e:
        lines.append(GT("Warning: could not create the project file: {}").format(e))

    self.txt_log.SetValue("\n".join(lines))
    self.txt_result.SetLabel("\u2713 {}".format(GT("Source package created for {}").format(distribution)))

    # Enable Sign & Upload for the generated .changes
    self.__changes_file = next((P for P in artifacts if P.endswith(".changes")), None)
    self.__signed = False
    self.__setPublishEnabled(self.__changes_file is not None)
