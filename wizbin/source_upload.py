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
from libdebreate.ident    import pgid
from ui.button            import AccentButton
from ui.dialog            import ConfirmationDialog
from ui.dialog            import ShowErrorDialog
from ui.layout            import BoxSizer
from ui.panel             import BorderedPanel
from ui.progress          import ProgressDialog
from ui.progress          import TimedProgressDialog
from wizbin.source_ppa    import GPGKeyDialog
from wizbin.source_ppa    import NewPPADialog
from wizbin.source_ppa    import PPA_GENERIC_SERIES
from wizbin.source_ppa    import UBUNTU_SERIES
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

    txt_changes = wx.StaticText(self.pnl_changes, label=GT("Changes file (.changes)"))
    self.file_changes = _ChangesPicker(self.pnl_changes)
    self.file_changes.Bind(wx.EVT_BUTTON, self.OnChangesPicked)

    txt_changes_note = wx.StaticText(self.pnl_changes,
        label=GT("Pick the .changes of the source package to upload (the .dsc and tarballs are read from the same directory)"))
    txt_changes_note.Wrap(620)

    # *** Read-only package information *** #

    self.txt_info = wx.TextCtrl(self.pnl_changes, style=wx.TE_READONLY|wx.TE_MULTILINE)
    self.txt_info.SetMinSize(wx.Size(-1, 100))
    self.txt_info.SetValue(GT("Select a changes file (.changes)"))

    lyt_changes = BoxSizer(wx.VERTICAL)
    lyt_changes.Add(txt_changes, 0, wx.LEFT|wx.TOP, 5)
    lyt_changes.Add(self.file_changes, 0, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP, 5)
    lyt_changes.Add(txt_changes_note, 0, wx.LEFT|wx.RIGHT|wx.TOP, 4)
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
    lyt_ppa_row.Add(self.btn_ppanew, 0, wx.LEFT, 6)
    lyt_ppa_row.Add(self.btn_upload, 0, wx.LEFT|wx.RIGHT, 6)

    lyt_publish = BoxSizer(wx.VERTICAL)
    lyt_publish.Add(lyt_ppa_row, 0, wx.EXPAND|wx.TOP, 6)
    lyt_publish.Add(txt_upload_note, 0, wx.LEFT|wx.RIGHT|wx.TOP, 4)

    self.pnl_publish.SetSizer(lyt_publish)
    self.pnl_publish.SetAutoLayout(True)

    # *** Log *** #

    txt_log = wx.StaticText(self, label=GT("Details"))
    self.txt_log = wx.TextCtrl(self, style=wx.TE_READONLY|wx.TE_MULTILINE|wx.HSCROLL)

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

  ## Enables/disables the upload controls
  def __setPublishEnabled(self, enabled):
    self.txt_ppa.Enable(enabled)
    self.btn_ppanew.SetAccentEnabled(enabled)
    self.btn_upload.SetAccentEnabled(enabled)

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
    self.txt_info.SetValue(GT("Select a changes file (.changes)"))
    self.__setPublishEnabled(False)

  ## Initializes the page when shown
  def init(self):
    self.__refreshGPGKeys()

  ## @override ui.page.Page.toString
  def toString(self):
    return None
