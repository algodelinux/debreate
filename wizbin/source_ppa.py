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
import subprocess
import time

import wx

import ui.app
import ui.page

from dbr.language       import GT
from dbr.sourcebuild    import buildSourcePackage
from libdebreate.ident  import btnid
from libdebreate.ident  import inputid
from libdebreate.ident  import pgid
from ui.button          import AccentButton
from ui.dialog          import ShowErrorDialog
from ui.helper          import GetField
from ui.layout          import BoxSizer
from ui.panel           import BorderedPanel
from ui.progress        import ProgressDialog
from ui.style           import layout as lyt


## IDs for the source packaging options
ID_FMT_NATIVE = wx.NewId()
ID_FMT_QUILT = wx.NewId()
ID_BTN_SIGN = wx.NewId()
ID_BTN_UPLOAD = wx.NewId()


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


## Lists the user's secret GPG keys as (label, fingerprint) tuples.
#
#  Primary keys only (subkeys are skipped); parsed from 'gpg --with-colons'.
#
#  @return
#    \b \e list : [(uid_label, fingerprint), ...]
def _listSecretKeys():
  try:
    result = subprocess.run(("gpg", "--list-secret-keys", "--with-colons"),
        capture_output=True, text=True)

  except OSError:
    return []

  keys = []
  fpr = None
  added = set()

  for line in result.stdout.splitlines():
    fields = line.split(":")

    if fields[0] == "sec":
      fpr = None

    elif fields[0] == "fpr":
      if fpr is None:
        fpr = fields[9]

    elif fields[0] == "uid" and fpr and fpr not in added:
      # Strip the email part for a compact label: 'Name <email>' -> 'Name'
      label = fields[9].split(" <")[0].strip()
      keys.append((label, fpr))
      added.add(fpr)

  return keys


## Source package & PPA page
## Runs a subprocess while pulsing a progress dialog.
#
#  The event loop is pumped between pulses so the dialog keeps animating
#  even though the subprocess blocks this thread.
#
#  @param progress
#    ProgressDialog instance to pulse.
#  @param args
#    Command sequence to run.
#  @param input_text
#    Optional text written to the subprocess' stdin.
#  @return
#    \b \e tuple : (returncode, combined_output)
def _runWithProgress(progress, args, input_text=None):
  proc = subprocess.Popen(args,
      stdin=(subprocess.PIPE if input_text else subprocess.DEVNULL),
      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

  if input_text and proc.stdin:
    try:
      proc.stdin.write(input_text)
      proc.stdin.flush()
      proc.stdin.close()
    except OSError:
      pass

  while proc.poll() is None:
    progress.Pulse()
    wx.GetApp().Yield(True)
    time.sleep(0.08)

  output = ""
  try:
    output = (proc.stdout.read() or "").strip()
  except OSError:
    pass

  return proc.returncode, output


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

    btn_build = AccentButton(self, btnid.BUILD, GT("Build Source Package"))

    # *** Step 2: signing (revealed after a successful build) *** #

    self.__last_dsc = None
    self.__last_changes = None
    self.__signed = False

    self.pnl_sign = BorderedPanel(self)

    txt_sign = wx.StaticText(self.pnl_sign, label=GT("Signing"))

    txt_gpgkey = wx.StaticText(self.pnl_sign, label=GT("GPG key"))
    self.chc_gpgkey = wx.Choice(self.pnl_sign)
    self.__gpg_keys = _listSecretKeys()

    for label, fpr in self.__gpg_keys:
      self.chc_gpgkey.Append("{} ({})".format(label, fpr[-8:]), fpr)

    if self.chc_gpgkey.GetCount():
      self.chc_gpgkey.SetSelection(0)

    btn_sign = AccentButton(self.pnl_sign, ID_BTN_SIGN, GT("Sign Artifacts"))

    # *** Step 3: upload (revealed after successful signing) *** #

    self.pnl_upload = BorderedPanel(self)

    txt_upload = wx.StaticText(self.pnl_upload, label=GT("Upload"))

    txt_ppa = wx.StaticText(self.pnl_upload, label=GT("PPA target"))
    self.txt_ppa = wx.TextCtrl(self.pnl_upload, value="ppa:algodelinux/ppa")

    btn_upload = AccentButton(self.pnl_upload, ID_BTN_UPLOAD, GT("Upload to PPA"))

    # The later steps stay hidden until the previous one completes
    self.pnl_sign.Show(False)
    self.pnl_upload.Show(False)

    # *** Log output *** #

    self.txt_log = wx.TextCtrl(self, style=wx.TE_MULTILINE|wx.TE_READONLY|wx.TE_RICH2|wx.HSCROLL)
    self.txt_log.SetMinSize(wx.Size(-1, 180))

    # *** Event Handling *** #

    self.rb_native.Bind(wx.EVT_RADIOBUTTON, self.OnChangeFormat)
    self.rb_quilt.Bind(wx.EVT_RADIOBUTTON, self.OnChangeFormat)
    btn_build.Bind(wx.EVT_BUTTON, self.OnBuildSource)
    btn_sign.Bind(wx.EVT_BUTTON, self.OnSignArtifacts)
    btn_upload.Bind(wx.EVT_BUTTON, self.OnUploadToPPA)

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

    lyt_sign_opts = BoxSizer(wx.VERTICAL)
    lyt_sign_opts.Add(txt_gpgkey, 0)
    lyt_sign_opts.Add(self.chc_gpgkey, 0, wx.EXPAND|wx.TOP, 3)
    lyt_sign_opts.Add(btn_sign, 0, lyt.ALGN_C|wx.TOP, 8)

    lyt_sign = BoxSizer(wx.HORIZONTAL)
    lyt_sign.Add(txt_sign, 0, wx.TOP, 3)
    lyt_sign.AddSpacer(10)
    lyt_sign.Add(lyt_sign_opts, 1, wx.EXPAND)

    self.pnl_sign.SetSizer(lyt_sign)
    self.pnl_sign.SetAutoLayout(True)

    lyt_upload_opts = BoxSizer(wx.VERTICAL)
    lyt_upload_opts.Add(txt_ppa, 0)
    lyt_upload_opts.Add(self.txt_ppa, 0, wx.EXPAND|wx.TOP, 3)
    lyt_upload_opts.Add(btn_upload, 0, lyt.ALGN_C|wx.TOP, 8)

    lyt_upload = BoxSizer(wx.HORIZONTAL)
    lyt_upload.Add(txt_upload, 0, wx.TOP, 3)
    lyt_upload.AddSpacer(10)
    lyt_upload.Add(lyt_upload_opts, 1, wx.EXPAND)

    self.pnl_upload.SetSizer(lyt_upload)
    self.pnl_upload.SetAutoLayout(True)

    lyt_build = BoxSizer(wx.HORIZONTAL)
    lyt_build.AddStretchSpacer()
    lyt_build.Add(btn_build, 0)
    lyt_build.AddStretchSpacer()

    lyt_main = BoxSizer(wx.VERTICAL)
    lyt_main.Add(pnl_format, 0, wx.EXPAND|wx.ALL, 5)
    lyt_main.Add(lyt_build, 0, wx.EXPAND|wx.TOP|wx.BOTTOM, 5)
    lyt_main.Add(self.pnl_sign, 0, wx.EXPAND|wx.LEFT|wx.RIGHT, 5)
    lyt_main.Add(self.pnl_upload, 0, wx.EXPAND|wx.LEFT|wx.RIGHT, 5)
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
    self.__last_dsc = None
    self.__last_changes = None
    self.__signed = False
    self.pnl_sign.Show(False)
    self.pnl_upload.Show(False)
    self.Layout()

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

    # Remember the artifacts for the sign & upload actions
    self.__last_changes = changes_file
    self.__last_dsc = changes_file.replace("_source.changes", ".dsc")
    self.__signed = False

    # Reveal step 2; step 3 stays hidden until signing succeeds
    self.pnl_upload.Show(False)
    self.pnl_sign.Show(True)
    self.Layout()

    self.txt_log.SetValue("\n".join(log))

  ## Signs the artifacts of the last build with the selected GPG key
  def OnSignArtifacts(self, event=None): #@UnusedVariable
    if self.chc_gpgkey.GetSelection() == wx.NOT_FOUND:
      ShowErrorDialog(GT("No GPG secret key found"))
      return

    if not self.__last_changes or not os.path.isfile(self.__last_changes):
      ShowErrorDialog(GT("Build a source package first"))
      return

    fpr = self.chc_gpgkey.GetClientData(self.chc_gpgkey.GetSelection())

    log = [GT("=== debsign ===")]
    failed = False

    progress = ProgressDialog(ui.app.getMainWindow(), GT("Signing artifacts"),
        GT("Waiting for the GPG passphrase prompt..."))

    try:
      for artifact in (self.__last_dsc, self.__last_changes):
        if not artifact or not os.path.isfile(artifact):
          continue

        returncode, output = _runWithProgress(progress,
            ("debsign", "-k", fpr, artifact))

        if returncode:
          failed = True
          log.append(GT("Failed to sign {}:").format(os.path.basename(artifact)))

        else:
          log.append(GT("Signed {}").format(os.path.basename(artifact)))

        if output:
          log.append(output)

    finally:
      progress.Destroy()

    if failed:
      log.append(GT("Signing failed (is the GPG passphrase prompt available?)"))
      self.__signed = False

    else:
      log.append(GT("All artifacts signed"))
      self.__signed = True
      self.pnl_upload.Show(True)
      self.Layout()

    self.txt_log.AppendText("\n\n" + "\n".join(log))

  ## Uploads the signed artifacts of the last build to the target PPA
  def OnUploadToPPA(self, event=None): #@UnusedVariable
    if not self.__last_changes or not os.path.isfile(self.__last_changes):
      ShowErrorDialog(GT("Build a source package first"))
      return

    if not self.__signed:
      ShowErrorDialog(GT("Sign the artifacts before uploading"))
      return

    ppa = self.txt_ppa.GetValue().strip()

    if not ppa:
      ShowErrorDialog(GT("Enter the PPA target (e.g. ppa:user/ppa)"))
      return

    log = [GT("=== dput ==="), GT("Uploading {} to {}...").format(os.path.basename(self.__last_changes), ppa)]

    progress = ProgressDialog(ui.app.getMainWindow(), GT("Uploading to PPA"),
        GT("Uploading to {}...").format(ppa))

    try:
      returncode, output = _runWithProgress(progress,
          ("dput", ppa, self.__last_changes), input_text="y\n")

    finally:
      progress.Destroy()

    if returncode:
      log.append(GT("Upload failed:"))

    else:
      log.append(GT("Upload accepted"))
      log.append(GT("(Launchpad queues the build; check your PPA page or the notification email)"))

    if output:
      log.append(output)

    self.txt_log.AppendText("\n\n" + "\n".join(log))
