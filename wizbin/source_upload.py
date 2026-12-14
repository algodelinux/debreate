# ****************************************************
# * Copyright © 2026 - Esteban Manuel Navas Martin   *
# ****************************************************
# * This software is licensed under the MIT license. *
# * See: LICENSE.txt for details.                    *
# ****************************************************

## Upload an existing source package to a PPA.
#
#  Nothing is built here: the page takes the artifacts of an already
#  built source package (a '.changes' plus its '.dsc' and tarballs),
#  signs them if needed and uploads them with 'dput'.
#
#  @module wizbin.source_upload

import os
import re
import subprocess
import time
import threading

import wx

import ui.app
import ui.page

import dbr.theme

from dbr.config          import GetPPATarget
from dbr.config          import SetPPATarget
from dbr.language         import GT
from dbr.launchpad        import CreatePPA
from dbr.launchpad        import GetGPGKeysURL
from dbr.launchpad        import KEYSERVER
from dbr.sourcebuild      import stripVersionCodename
from dbr.sourcebuild      import stripVersionRevision
from libdebreate.ident    import pgid
from ui.button            import AccentButton
from ui.dialog            import BaseDialog
from ui.dialog            import ConfirmationDialog
from ui.dialog            import ShowErrorDialog
from ui.layout            import BoxSizer
from ui.output          import TerminalLog
from ui.panel             import BorderedPanel
from ui.progress          import ProgressDialog
from ui.progress          import TimedProgressDialog
from wizbin.source_ppa    import DISTRIBUTIONS
from wizbin.source_ppa    import GPGKeyDialog
from wizbin.source_ppa    import NewPPADialog
from wizbin.source_ppa    import PPA_GENERIC_SERIES
from wizbin.source_ppa    import UBUNTU_SERIES
from wizbin.source_ppa    import _distFromLabel
from wizbin.source_ppa    import _distLabel
from wizbin.source_ppa    import _listSecretKeys
from wizbin.source_ppa    import _runWithProgress


## Parses the first paragraph of a Debian control-style file
#  ('.changes'/'.dsc') into a field map. Continuation lines (Files,
#  Checksums-*) are collected into lists.
def _parseControlFields(path):
  fields = {}
  current = None

  try:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
      lines = f.read().splitlines()

  except OSError:
    return fields

  preamble = False

  for line in lines:
    if not line.strip():
      if preamble:
        # End of the PGP clearsigned preamble: the fields follow it
        preamble = False
        continue

      # The first paragraph holds the metadata; stop there
      break

    if preamble:
      # PGP preamble header lines such as 'Hash:'
      continue

    if line.startswith("-----BEGIN PGP SIGNED MESSAGE-----"):
      # Signed .changes files start with a clearsigned preamble whose
      # blank separator line must not end the metadata paragraph
      preamble = True
      continue

    if line.startswith(" ") and current:
      values = fields.get(current)

      if isinstance(values, list):
        values.append(line.strip())

      else:
        # First continuation line: the header value becomes the first entry
        fields[current] = [values] if values else []
        fields[current].append(line.strip())

    elif ":" in line:
      key, value = line.split(":", 1)
      current = key
      fields[key] = value.strip()

  return fields


## Reads the latest (top) entry of a Debian changelog.
#
#  Used to prefill the 'Generate Changes File' dialog from the source
#  tree's own debian/changelog.
#
#  @param path
#    Absolute path to a Debian changelog file.
#  @return
#    \b \e tuple : (version, distribution, message), or `None` if the
#    file cannot be read or has no valid entry heading.
def _parseChangelogHead(path):
  try:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
      lines = f.read().splitlines()

  except OSError:
    return None

  heading = None
  body = []

  for line in lines:
    if heading:
      # Message body: indented lines until the ' -- ' maintainer signature
      if line.startswith(" -- "):
        break

      if line.strip():
        body.append(line.strip())

    elif re.match(r"^\S+\s*\([^)]+\)\s*\S+\s*;\s*urgency=\S+", line):
      heading = line

  if not heading:
    return None

  fields = re.match(r"^\S+\s*\(([^)]+)\)\s*([^;\s]+)", heading)

  if not fields:
    return None

  return (fields.group(1).strip(), fields.group(2).strip(), "\n".join(body))


## Distribution to preselect in the 'Generate Changes File' dialog.
#
#  Only a concrete Ubuntu series can be uploaded to a PPA: a changelog
#  targeting a generic series ('ubuntu', 'devel'), a Debian release or a
#  custom name keeps the dialog's default series instead of producing a
#  .changes that dput would reject.
#
#  @param distribution
#    Distribution of the changelog's top entry.
#  @return
#    \b \e str : concrete Ubuntu series to preselect, or `None` to keep
#    the dialog's default.
def _prefillableDistribution(distribution):
  if distribution in UBUNTU_SERIES and distribution not in PPA_GENERIC_SERIES:
    return distribution

  return None


## Target version proposed in the 'Generate Changes File' dialog.
#
#  Seals the version for the selected target series (e.g. '2.0.1' ->
#  '2.0.1~noble'). A '~codename' suffix pointing at another series, with
#  or without rebuild revision, is replaced by the new one
#  ('2.0.1~noble1' -> '2.0.1~jammy'); a '~codename' suffix that is not a
#  known codename (e.g. '1.4~beta1') is left untouched. Only concrete
#  Ubuntu series add a suffix; anything else returns the clean base.
#
#  @param version
#    Version of the changelog's top entry, or typed by the user.
#  @param distribution
#    Selected target distribution.
#  @return
#    \b \e str : proposed version.
def _versionForDistribution(version, distribution):
  if not version:
    return version

  base = stripVersionCodename(stripVersionRevision(version))

  if _prefillableDistribution(distribution):
    return "{}~{}".format(base, distribution)

  return base


## Ensures a control-style file of the source tree carries the target version.
#
#  'debian/control' usually has no Version field (dpkg takes the version
#  from the changelog), but some hand-maintained packages carry one: it is
#  updated when it differs from the version entered in the dialog. The
#  generated .dsc/.changes are always rebuilt by dpkg-buildpackage.
#
#  @param path
#    Absolute path to a Debian control-style file.
#  @param version
#    Target version of the 'Generate Changes File' dialog.
#  @return
#    \b \e str : previous version, or `None` if there was nothing to update.
def _updateControlVersion(path, version):
  try:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
      lines = f.read().splitlines()

  except OSError:
    return None

  for index, line in enumerate(lines):
    if line.startswith("Version:"):
      current = line.split(":", 1)[1].strip()

      if current == version:
        return None

      lines[index] = "Version: {}".format(version)

      try:
        with open(path, "w", encoding="utf-8") as f:
          f.write("\n".join(lines) + "\n")

      except OSError:
        return None

      return current

  return None


## File picker that shows a translatable placeholder while no file is chosen.
class _ChangesPicker(wx.Panel):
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
    dialog = wx.FileDialog(self, GT("Select the changes file (.changes)"),
        wildcard="Changes file (*.changes)|*.changes",
        style=wx.FD_OPEN|wx.FD_FILE_MUST_EXIST)

    if dialog.ShowModal() != wx.ID_OK:
      dialog.Destroy()
      return

    path = dialog.GetPath()
    dialog.Destroy()

    self.SetPath(path)

    if self.__handler:
      wx.CallAfter(self.__handler)


## Dialog asking for the version & distribution of the generated .changes.
class GenerateChangesDialog(BaseDialog):
  ## Constructor
  #
  #  @param changelog
  #    Optional \b \e tuple from the source tree's debian/changelog
  #    (version, distribution, message) used to prefill the fields.
  def __init__(self, parent, changelog=None):
    BaseDialog.__init__(self, parent, wx.ID_ANY, GT("Generate Changes File"))

    self.txt_version = wx.TextCtrl(self)

    dist_choices = [_distLabel(N) for N in DISTRIBUTIONS]
    self.chc_distribution = wx.Choice(self, choices=dist_choices)
    self.chc_distribution.SetStringSelection(_distLabel("noble"))

    self.txt_message = wx.TextCtrl(self)

    self.chc_distribution.Bind(wx.EVT_CHOICE, self.__proposeVersion)

    if changelog:
      version, distribution, message = changelog

      if version:
        self.txt_version.SetValue(version)

      distribution = _prefillableDistribution(distribution)

      if distribution:
        self.chc_distribution.SetStringSelection(_distLabel(distribution))

      if message:
        self.txt_message.SetValue(message)

    self.__proposeVersion()

    lyt_fields = wx.FlexGridSizer(3, 2, 6, 8)

    for label, field in (
        (GT("Distribution"), self.chc_distribution),
        (GT("Version"), self.txt_version),
        (GT("Changelog message"), self.txt_message),
        ):
      lyt_fields.Add(wx.StaticText(self, label=label), 0, wx.ALIGN_CENTER_VERTICAL)
      lyt_fields.Add(field, 0, wx.EXPAND)

    lyt_fields.AddGrowableCol(1)

    btn_ok = AccentButton(self, wx.ID_OK, GT("Generate"))
    btn_cancel = AccentButton(self, wx.ID_CANCEL, GT("Cancel"))

    btn_ok.Bind(wx.EVT_BUTTON, self.OnConfirm)
    btn_cancel.Bind(wx.EVT_BUTTON, self.OnCancel)

    lyt_buttons = BoxSizer(wx.HORIZONTAL)
    lyt_buttons.Add(btn_ok, 0)
    lyt_buttons.AddSpacer(6)
    lyt_buttons.Add(btn_cancel, 0)

    lyt_main = BoxSizer(wx.VERTICAL)
    lyt_main.Add(lyt_fields, 0, wx.EXPAND|wx.ALL, 12)
    lyt_main.Add(lyt_buttons, 0, wx.ALIGN_RIGHT|wx.LEFT|wx.RIGHT|wx.BOTTOM, 12)

    self.SetSizer(lyt_main)
    self.Fit()
    self.SetMinSize(self.GetSize())

  ## (Re)proposes the target version for the selected distribution
  def __proposeVersion(self, event=None): #@UnusedVariable
    version = self.txt_version.GetValue().strip()

    distribution = _distFromLabel(self.chc_distribution.GetStringSelection())
    proposed = _versionForDistribution(version, distribution)

    if proposed != version:
      self.txt_version.SetValue(proposed)

  ## Values entered in the dialog
  #
  #  @return
  #    \b \e tuple : (version, distribution, message)
  def GetValues(self):
    return (self.txt_version.GetValue().strip(),
        _distFromLabel(self.chc_distribution.GetStringSelection()),
        self.txt_message.GetValue().strip())

  ## Validates the fields & closes the dialog on success
  def OnConfirm(self, event=None):
    if not self.txt_version.GetValue().strip():
      ShowErrorDialog(GT("Enter the target version"), parent=self)
      return

    self.EndModal(wx.ID_OK)

  ## Closes the dialog without generating
  def OnCancel(self, event=None):
    self.EndModal(wx.ID_CANCEL)


## Source package upload page
class Page(ui.page.Page):
  ## Constructor
  #
  #  @param parent
  #    Parent <b><i>wx.Window</i></b> instance
  def __init__(self, parent):
    super().__init__(parent, pgid.SOURCE_UPLOAD)

    self.__changes_file = None
    self.__signed = False

    # *** Changes file *** #

    self.pnl_changes = BorderedPanel(self)

    # *** Upload mode: pick an existing .changes OR generate one *** #

    self.rb_changes = wx.RadioButton(self.pnl_changes, wx.ID_ANY,
        GT("Changes file (.changes)"), style=wx.RB_GROUP)
    self.rb_generate = wx.RadioButton(self.pnl_changes, wx.ID_ANY,
        GT("Generate .changes from a source directory"))

    self.file_changes = _ChangesPicker(self.pnl_changes)
    self.file_changes.Bind(wx.EVT_BUTTON, self.OnChangesPicked)

    self.rb_changes.Bind(wx.EVT_RADIOBUTTON, self.OnModeChanges)
    self.rb_generate.Bind(wx.EVT_RADIOBUTTON, self.OnModeChanges)

    txt_changes_note = wx.StaticText(self.pnl_changes,
        label=GT("Pick the .changes of the source package to upload (the .dsc and tarballs are read from the same directory)"))
    txt_changes_note.Wrap(620)

    # *** Generate the .changes from an existing source tree *** #

    self.dir_source = wx.DirPickerCtrl(self.pnl_changes, wx.ID_ANY, wx.EmptyString,
        message=GT("Select the source directory"))

    self.btn_generate = AccentButton(self.pnl_changes, wx.ID_ANY, GT("Generate .changes..."))
    self.btn_generate.Bind(wx.EVT_BUTTON, self.OnGenerateChanges)

    txt_generate_note = wx.StaticText(self.pnl_changes,
        label=GT("Adds the changelog entry (dch), builds the source package and leaves it ready to sign and upload"))
    txt_generate_note.Wrap(620)

    # *** Read-only package information *** #

    self.txt_info = TerminalLog(self.pnl_changes)
    self.txt_info.SetMinSize(wx.Size(-1, 100))
    self.txt_info.SetValue(GT("Select a changes file (.changes)"))

    lyt_changes = BoxSizer(wx.VERTICAL)
    lyt_changes.Add(self.rb_changes, 0, wx.LEFT|wx.TOP, 5)
    lyt_changes.Add(self.file_changes, 0, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP, 5)
    lyt_changes.Add(txt_changes_note, 0, wx.LEFT|wx.RIGHT|wx.TOP, 4)
    lyt_changes.AddSpacer(6)
    lyt_changes.Add(self.rb_generate, 0, wx.LEFT|wx.TOP, 5)
    lyt_changes.Add(self.dir_source, 0, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP, 5)
    lyt_changes.Add(self.btn_generate, 0, wx.LEFT|wx.TOP, 5)
    lyt_changes.Add(txt_generate_note, 0, wx.LEFT|wx.RIGHT|wx.TOP, 4)
    lyt_changes.AddSpacer(6)
    lyt_changes.Add(self.txt_info, 1, wx.EXPAND|wx.ALL, 5)

    self.pnl_changes.SetSizer(lyt_changes)
    self.pnl_changes.SetAutoLayout(True)

    # *** GPG key & signing *** #

    self.pnl_sign = BorderedPanel(self)

    txt_gpgkey = wx.StaticText(self.pnl_sign, label=GT("GPG key"))
    self.chc_gpgkey = wx.Choice(self.pnl_sign)

    # Sign is shown before 'Create GPG Key...'
    self.btn_sign = AccentButton(self.pnl_sign, wx.ID_ANY, GT("Sign"))
    self.btn_gpgnew = AccentButton(self.pnl_sign, wx.ID_ANY, GT("Create GPG Key..."))

    self.btn_sign.Bind(wx.EVT_BUTTON, self.OnSignArtifacts)
    self.btn_gpgnew.Bind(wx.EVT_BUTTON, self.OnCreateGPGKey)

    txt_sign_note = wx.StaticText(self.pnl_sign,
        label=GT("The .changes file is signed with the selected key (debsign also signs the referenced .dsc & .buildinfo)"))
    txt_sign_note.Wrap(620)

    lyt_sign_row = BoxSizer(wx.HORIZONTAL)
    lyt_sign_row.Add(txt_gpgkey, 0, wx.ALIGN_CENTER_VERTICAL|wx.LEFT, 6)
    lyt_sign_row.Add(self.chc_gpgkey, 1, wx.EXPAND|wx.LEFT, 6)
    lyt_sign_row.Add(self.btn_sign, 0, wx.LEFT, 6)
    lyt_sign_row.Add(self.btn_gpgnew, 0, wx.LEFT|wx.RIGHT, 6)

    lyt_sign = BoxSizer(wx.VERTICAL)
    lyt_sign.Add(lyt_sign_row, 0, wx.EXPAND|wx.TOP, 6)
    lyt_sign.Add(txt_sign_note, 0, wx.LEFT|wx.RIGHT|wx.TOP, 4)

    self.pnl_sign.SetSizer(lyt_sign)
    self.pnl_sign.SetAutoLayout(True)

    # *** PPA target & upload *** #

    self.pnl_publish = BorderedPanel(self)

    txt_ppa = wx.StaticText(self.pnl_publish, label=GT("PPA target"))
    self.txt_ppa = wx.TextCtrl(self.pnl_publish, value=GetPPATarget())

    self.btn_ppanew = AccentButton(self.pnl_publish, wx.ID_ANY, GT("New PPA..."))
    self.btn_upload = AccentButton(self.pnl_publish, wx.ID_ANY, GT("Upload to PPA"))

    self.btn_ppanew.Bind(wx.EVT_BUTTON, self.OnNewPPA)
    self.btn_upload.Bind(wx.EVT_BUTTON, self.OnUploadToPPA)

    txt_upload_note = wx.StaticText(self.pnl_publish,
        label=GT("The package is uploaded with dput; a PPA only accepts uploads signed with a GPG key confirmed on the Launchpad account"))
    txt_upload_note.Wrap(620)

    lyt_ppa_row = BoxSizer(wx.HORIZONTAL)
    lyt_ppa_row.Add(txt_ppa, 0, wx.ALIGN_CENTER_VERTICAL|wx.LEFT, 6)
    lyt_ppa_row.Add(self.txt_ppa, 1, wx.EXPAND|wx.LEFT, 6)
    lyt_ppa_row.Add(self.btn_upload, 0, wx.LEFT, 6)
    lyt_ppa_row.Add(self.btn_ppanew, 0, wx.LEFT|wx.RIGHT, 6)

    lyt_publish = BoxSizer(wx.VERTICAL)
    lyt_publish.Add(lyt_ppa_row, 0, wx.EXPAND|wx.TOP, 6)
    lyt_publish.Add(txt_upload_note, 0, wx.LEFT|wx.RIGHT|wx.TOP, 4)

    self.pnl_publish.SetSizer(lyt_publish)
    self.pnl_publish.SetAutoLayout(True)

    # *** Log *** #

    txt_log = wx.StaticText(self, label=GT("Details"))
    self.txt_log = TerminalLog(self, style=wx.HSCROLL)

    # *** Layout *** #

    lyt_page = BoxSizer(wx.VERTICAL)
    lyt_page.Add(self.pnl_changes, 0, wx.EXPAND|wx.TOP|wx.LEFT|wx.RIGHT, 5)
    lyt_page.Add(self.pnl_sign, 0, wx.EXPAND|wx.TOP|wx.LEFT|wx.RIGHT, 5)
    lyt_page.Add(self.pnl_publish, 0, wx.EXPAND|wx.TOP|wx.LEFT|wx.RIGHT, 5)
    lyt_page.Add(txt_log, 0, wx.LEFT|wx.TOP, 8)
    lyt_page.Add(self.txt_log, 1, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM, 5)

    self.SetSizer(lyt_page)
    self.SetAutoLayout(True)

    self.__setPublishEnabled(False)
    self.__UpdatePickersEnabled()

  ## Enables/disables the upload controls
  def __setPublishEnabled(self, enabled):
    self.txt_ppa.Enable(enabled)
    self.btn_ppanew.SetAccentEnabled(enabled)
    self.btn_upload.SetAccentEnabled(enabled)

  ## Toggles between the 'pick a .changes' and 'generate one' modes
  def OnModeChanges(self, event=None): #@UnusedVariable
    self.__UpdatePickersEnabled()

  ## Enables the controls of the active mode only (mutually exclusive)
  def __UpdatePickersEnabled(self):
    mode_changes = self.rb_changes.GetValue()

    self.file_changes.Enable(mode_changes)
    self.dir_source.Enable(not mode_changes)
    self.btn_generate.SetAccentEnabled(not mode_changes)

  ## True if the picked .changes file already carries a GPG signature
  def __changesIsSigned(self):
    if not self.__changes_file or not os.path.isfile(self.__changes_file):
      return False

    try:
      with open(self.__changes_file, "r", encoding="utf-8", errors="replace") as f:
        return "-----BEGIN PGP SIGNATURE-----" in f.read()

    except OSError:
      return False

  ## Fills the package information preview from the picked .changes
  def __UpdateInfo(self):
    fields = _parseControlFields(self.__changes_file)

    lines = [
        "{}: {}".format(GT("Source"), fields.get("Source", "?")),
        "{}: {}".format(GT("Version"), fields.get("Version", "?")),
        "{}: {}".format(GT("Distribution"), fields.get("Distribution", "?")),
        "{}: {}".format(GT("Architecture"), fields.get("Architecture", "?")),
        ]

    files = fields.get("Files", [])
    if isinstance(files, str):
      files = [files]

    dir_changes = os.path.dirname(self.__changes_file)
    missing = []

    for entry in files:
      parts = entry.split()
      filename = parts[-1] if parts else "?"

      if filename == "?" or not os.path.isfile(os.path.join(dir_changes, filename)):
        missing.append(filename)

    lines.append("{}: {}".format(GT("Files"), ", ".join(
        entry.split()[-1] for entry in files) or GT("none")))

    if missing:
      lines.append(GT("Warning: missing files next to the .changes: {}").format(", ".join(missing)))

    if self.__changesIsSigned():
      lines.append(GT("The .changes file is already signed"))

    else:
      lines.append(GT("The .changes file is not signed yet"))

    self.txt_info.SetValue("\n".join(lines))

  ## Repopulates the GPG key choice from the user's keyring
  def __refreshGPGKeys(self):
    self.chc_gpgkey.Clear()

    for label, fpr in _listSecretKeys():
      self.chc_gpgkey.Append("{} ({})".format(label, fpr[-8:]), fpr)

    if self.chc_gpgkey.GetCount():
      self.chc_gpgkey.SetSelection(0)

    else:
      # Placeholder so the control is never empty & cryptic
      self.chc_gpgkey.Append(GT("No GPG key found"), None)
      self.chc_gpgkey.SetSelection(0)

  ## Called when a changes file is picked
  def OnChangesPicked(self, event=None): #@UnusedVariable
    self.__changes_file = self.file_changes.GetPath()

    if not self.__changes_file or not os.path.isfile(self.__changes_file):
      self.__changes_file = None
      self.__signed = False
      self.__setPublishEnabled(False)
      self.txt_info.SetValue(GT("Select a changes file (.changes)"))
      return

    self.__signed = self.__changesIsSigned()
    self.__UpdateInfo()
    self.__setPublishEnabled(self.__signed)

    if self.__signed:
      self.txt_log.AppendText("\n\n" + GT(
          "The picked .changes file is already signed; it can be uploaded directly"))

  ## Runs a short command of the generate flow (dch, dpkg-buildpackage)
  #
  #  The environment is adjusted so that devscripts records the maintainer
  #  of 'debian/control'; a pulsing dialog keeps the UI responsive.
  #
  #  @param args
  #    \b \e tuple<string> : Command sequence.
  #  @param cwd
  #    \b \e string : Working directory.
  #  @param env
  #    \b \e dict : Full environment for the subprocess.
  #  @param message
  #    \b \e string : Text shown in the progress dialog.
  #  @return
  #    \b \e tuple : (returncode, combined_output)
  def __runGenerateCommand(self, args, cwd, env, message):
    progress = ProgressDialog(ui.app.getMainWindow(), GT("Working"), message)

    try:
      try:
        proc = subprocess.Popen(args, cwd=cwd, env=env,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

      except OSError as err:
        # dch & dpkg-buildpackage are only Recommends, not guaranteed
        # to be installed: report instead of crashing
        return 127, str(err)

      # Drain the pipe on a separate thread: polling without reading
      # would deadlock once the output fills the OS pipe buffer
      output_reader = []

      def _reader():
        try:
          output_reader.append(proc.stdout.read())

        except OSError:
          output_reader.append("")

      reader_thread = threading.Thread(target=_reader, daemon=True)
      reader_thread.start()

      while proc.poll() is None:
        progress.Pulse()
        wx.GetApp().Yield(True)
        time.sleep(0.08)

      reader_thread.join()

      output = (output_reader[0] if output_reader else "")
      output = (output or "").strip()

    finally:
      progress.Destroy()

    return proc.returncode, output

  ## Generates a .changes from an existing source tree
  #
  #  Asks for the target version & distribution, adds the changelog entry
  #  with 'dch' and builds the source package with 'dpkg-buildpackage
  #  -S -sa'. The signing & upload are left to the page's own buttons.
  def OnGenerateChanges(self, event=None): #@UnusedVariable
    source_dir = self.dir_source.GetPath()

    if not source_dir or not os.path.isdir(source_dir):
      ShowErrorDialog(GT("Select a valid source directory (it must contain debian/control and debian/changelog)"))
      return

    control_path = os.path.join(source_dir, "debian", "control")
    changelog_path = os.path.join(source_dir, "debian", "changelog")

    if not os.path.isfile(control_path) or not os.path.isfile(changelog_path):
      ShowErrorDialog(GT("Select a valid source directory (it must contain debian/control and debian/changelog)"))
      return

    dialog = GenerateChangesDialog(ui.app.getMainWindow(),
        changelog=_parseChangelogHead(changelog_path))
    confirmed = dialog.ShowModal() == wx.ID_OK
    version, distribution, message = dialog.GetValues()
    dialog.Destroy()

    if not confirmed:
      return

    log = [GT("=== Generating .changes: {} / {} ===").format(version, distribution)]

    # devscripts (dch) records the maintainer from the environment
    ctrl = _parseControlFields(control_path)
    maintainer = ctrl.get("Maintainer", "")
    name, _, email_part = maintainer.partition("<")
    env = dict(os.environ)
    env["DEBFULLNAME"] = name.strip() or "Unknown"
    env["DEBEMAIL"] = email_part.rstrip(">").strip() or "unknown@example.com"

    # Control-style files of the source tree must carry the target version
    # as well: debian/control is updated when it has a Version field
    old_version = _updateControlVersion(control_path, version)

    if old_version:
      log.append(GT("Updated the Version field of debian/control: {} -> {}").format(old_version, version))

    # 1) Add the changelog entry for the target version & distribution
    changelog_head = _parseChangelogHead(changelog_path)

    if changelog_head and changelog_head[0] == version and changelog_head[1] == distribution:
      # The top entry is already sealed with the target version &
      # distribution (e.g. by a previous run): dch would fail, keep it
      log.append(GT("=== dch ==="))
      log.append(GT("The changelog entry is already sealed with the target version"))

    else:
      log.append(GT("=== dch ==="))
      # '-b' (--force-bad-version): a '~series' suffix sorts below the
      # plain upstream version ('3.24~noble' < '3.24'), which is exactly
      # the convention used here, so dch must not refuse it as a downgrade
      returncode, output = self.__runGenerateCommand(
          ("dch", "-b", "-v", version, "--distribution", distribution, message or GT("New release")),
          source_dir, env, GT("Adding the changelog entry (dch)..."))

      if output:
        log.append(output)

      if returncode:
        log.append(GT("dch failed"))
        self.txt_log.AppendText("\n\n" + "\n".join(log))
        ShowErrorDialog(GT("dch failed"), details=output)
        return

    # 2) Build the source package ('-sa' includes the orig tarball)
    log.append(GT("=== dpkg-buildpackage ==="))
    returncode, output = self.__runGenerateCommand(
        ("dpkg-buildpackage", "-S", "-sa", "-us", "-uc"),
        source_dir, env, GT("Building the source package..."))

    if output:
      log.append(output)

    if returncode:
      log.append(GT("dpkg-buildpackage failed"))
      self.txt_log.AppendText("\n\n" + "\n".join(log))
      ShowErrorDialog(GT("dpkg-buildpackage failed"), details=output)
      return

    # dpkg-buildpackage writes the artifacts next to the source tree
    source_name = ctrl.get("Source") or ctrl.get("Package") or ""
    changes_file = os.path.join(os.path.dirname(source_dir.rstrip(os.sep)),
        "{}_{}_source.changes".format(source_name, version))

    if not os.path.isfile(changes_file):
      log.append(GT("Could not find the generated .changes file"))
      self.txt_log.AppendText("\n\n" + "\n".join(log))
      ShowErrorDialog(GT("Could not find the generated .changes file"),
          GT("Expected: {}").format(changes_file))
      return

    # Pick the generated file as if the user had chosen it
    self.__changes_file = changes_file
    self.__signed = False
    self.file_changes.SetPath(changes_file)
    self.__UpdateInfo()
    self.__setPublishEnabled(False)

    # Switch back to the 'changes file' mode: the generated file is now picked
    self.rb_changes.SetValue(True)
    self.__UpdatePickersEnabled()

    log.append(GT("Source package generated: {}").format(os.path.basename(changes_file)))
    log.append(GT("You can sign the package by clicking the 'Sign' button"))
    self.txt_log.AppendText("\n\n" + "\n".join(log))

  ## Signs the picked .changes file with the selected GPG key
  def OnSignArtifacts(self, event=None): #@UnusedVariable
    if not self.__changes_file or not os.path.isfile(self.__changes_file):
      ShowErrorDialog(GT("Select a changes file (.changes) first"))
      return

    selection = self.chc_gpgkey.GetSelection()

    if selection == wx.NOT_FOUND or not self.chc_gpgkey.GetClientData(selection):
      ShowErrorDialog(GT("No GPG secret key found - create one with 'Create GPG Key...'"))
      return

    fpr = self.chc_gpgkey.GetClientData(self.chc_gpgkey.GetSelection())

    log = [GT("=== debsign ===")]
    failed = False

    progress = ProgressDialog(ui.app.getMainWindow(), GT("Signing artifacts"),
        GT("Waiting for the GPG passphrase prompt..."))

    try:
      # NOTE: pass a basename + cwd: devscripts tools break on paths
      # containing spaces
      returncode, output = _runWithProgress(progress,
          ("debsign", "-k", fpr, os.path.basename(self.__changes_file)),
          cwd=os.path.dirname(self.__changes_file))

      if output:
        log.append(output)

      if returncode:
        failed = True
        log.append(GT("Failed to sign {}").format(os.path.basename(self.__changes_file)))

      else:
        log.append(GT("Signed {} (also signs the referenced .dsc & .buildinfo)").format(
            os.path.basename(self.__changes_file)))

    finally:
      progress.Destroy()

    if failed:
      log.append(GT("Signing failed (is the GPG passphrase prompt available?)"))
      self.__signed = False

    else:
      self.__signed = True
      self.__setPublishEnabled(True)
      log.append(GT("The package is signed: you can upload it to the PPA with the 'Upload to PPA' button"))

    self.__UpdateInfo()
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

    self.txt_log.AppendText("\n\n".join((
        GT("=== Launchpad ==="),
        GT("PPA created: {}").format(info["address"]),
        GT("URL: {}").format(info["url"]),
        GT("(A PPA only accepts uploads signed with a GPG key confirmed on the Launchpad account)"),
        )))

  ## Uploads the signed source package to the target PPA
  def OnUploadToPPA(self, event=None): #@UnusedVariable
    if not self.__changes_file or not os.path.isfile(self.__changes_file):
      ShowErrorDialog(GT("Select a changes file (.changes) first"))
      return

    if not self.__signed and not self.__changesIsSigned():
      ShowErrorDialog(GT("Sign the artifacts before uploading"))
      return

    ppa = self.txt_ppa.GetValue().strip()

    if not ppa:
      ShowErrorDialog(GT("Enter the PPA target (e.g. ppa:user/ppa)"))
      return

    # Remember the target for the other pages and the next sessions
    SetPPATarget(ppa)

    distribution = _parseControlFields(self.__changes_file).get("Distribution", "")

    if distribution not in UBUNTU_SERIES:
      ShowErrorDialog(GT("None of the built distributions can be uploaded to a PPA"),
          GT("dput only accepts Ubuntu series, but the changes file targets: {}").format(distribution or "?"))
      return

    if distribution in PPA_GENERIC_SERIES:
      ShowErrorDialog(GT("The target series is not concrete enough"),
          GT("Choose a concrete Ubuntu series (e.g. noble or jammy) in the changes file"))
      return

    log = [GT("=== dput ===")]

    progress = ProgressDialog(ui.app.getMainWindow(), GT("Uploading to PPA"),
        GT("Uploading to {}...").format(ppa))

    failed = False

    try:
      # Modern dput versions skip an upload if a marker '.upload' file
      # exists next to the .changes, even when the previous attempt was
      # rejected by the archive. Remove it so retries are always uploaded
      marker = self.__changes_file + ".upload"

      if os.path.isfile(marker):
        os.remove(marker)

      log.append(GT("Uploading {} to {}...").format(
          os.path.basename(self.__changes_file), ppa))

      returncode, output = _runWithProgress(progress,
          ("dput", ppa, os.path.basename(self.__changes_file)),
          input_text="y\n", cwd=os.path.dirname(self.__changes_file))

      if output:
        log.append(output)

      if returncode:
        failed = True
        log.append(GT("Upload failed"))

      else:
        log.append(GT("Upload accepted for {}").format(distribution))

    finally:
      progress.Destroy()

    self.txt_log.AppendText("\n\n" + "\n".join(log))

  ## Resets the page to its default state
  def reset(self):
    self.__changes_file = None
    self.__signed = False
    self.file_changes.SetPath(None)
    self.dir_source.SetPath("")
    self.txt_info.SetValue(GT("Select a changes file (.changes)"))
    self.__setPublishEnabled(False)

  ## Initializes the page when shown
  def init(self):
    self.__refreshGPGKeys()

  ## @override ui.page.Page.toString
  def toString(self):
    return None
