# ****************************************************
# * Copyright © 2026 - Esteban Manuel Navas Martin   *
# ****************************************************
# * This software is licensed under the MIT license. *
# * See: LICENSE.txt for details.                    *
# ****************************************************

## Source package & PPA page.
#
#  Generates a Debian source package (.dsc, source tarballs, .changes) from
#  the current project data or from an existing binary .deb, with standard
#  tools, validated with lintian. The progressive flow also signs the
#  artifacts with the user's GPG key and uploads them to a PPA.
#
#  @module wizbin.source_ppa

import os
import re
import shutil
import subprocess
import threading
import time

import wx

import ui.app
import ui.page

from dbr.config        import GetDistributionList
from dbr.config        import GetProjectDir
from dbr.config        import GetPPATarget
from dbr.config        import SetPPATarget
from dbr.language       import GT
import dbr.theme

from dbr.debrebuild     import readDebInfo
from dbr.debrebuild     import rebuildSourceFromDeb
from dbr.launchpad      import CreatePPA
from dbr.launchpad      import GetGPGKeysURL
from dbr.launchpad      import KEYSERVER
from dbr.sourcebuild    import extractVersionCodename
from dbr.sourceimport    import buildDebFromProject
from dbr.templates      import GetCustomLicenses
from dbr.templates      import GetLocalLicenses
from dbr.templates      import GetSysLicenses
from dbr.templates      import GetLicenseTemplateFile
from globals.dateinfo   import GetYear
from libdbr             import fileio
from libdebreate.ident  import btnid
from libdebreate.ident  import pgid
from ui.button          import AccentButton
from ui.dialog          import BaseDialog
from ui.dialog          import ConfirmationDialog
from ui.dialog          import ShowErrorDialog
from ui.layout          import BoxSizer
from ui.output          import TerminalLog
from ui.panel           import BorderedPanel
from ui.progress        import ProgressDialog
from ui.progress        import ProgressSlice
from ui.progress        import TimedProgressDialog
from ui.style           import layout as lyt

from wizbin.copyright   import copyright_header


ID_BTN_SIGN = wx.NewId()
ID_BTN_UPLOAD = wx.NewId()
ID_BTN_GPGNEW = wx.NewId()
ID_BTN_PPANEW = wx.NewId()
ID_BTN_COPYRIGHT = wx.NewId()

## Valid PPA names on Launchpad: lowercase alphanumerics, '+' and '-'
PPA_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9+-]{1,62}$")


## Debian releases + Ubuntu series offered in the publish wizard.
#
#  Several can be checked at once: one source package is built per
#  checked distribution. Launchpad PPAs only accept Ubuntu series, so
#  Debian builds are signed and left in the output directory for
#  upload to other repositories.
DEBIAN_RELEASES = ("unstable", "trixie", "bookworm", "bullseye")
UBUNTU_SERIES = ("devel", "ubuntu", "resolute", "questing", "plucky",
    "oracular", "noble", "jammy", "focal", "bionic")
DISTRIBUTIONS = DEBIAN_RELEASES + UBUNTU_SERIES

## Ubuntu 'series' that are NOT concrete PPA upload targets: 'ubuntu' is
##  generic and 'devel' is not a series accepted by Launchpad.
PPA_GENERIC_SERIES = ("ubuntu", "devel")


## Display label for a distribution: Ubuntu series get a 'PPA' hint,
##  since only they can be uploaded to a Launchpad PPA.
def _distLabel(name):
  if name in UBUNTU_SERIES:
    return "{} (PPA)".format(name)

  return name


## Lists the first level of a directory (e.g. a '<pkg>_<version>_source'
#  directory) for the build log: directories with a trailing '/'.
#
#  @param root
#    \b \e string : Directory to list.
#  @return
#    \b \e list : One entry per line.
def _listDirLevel(root):
  entries = []

  for name in sorted(os.listdir(root)):
    if os.path.isdir(os.path.join(root, name)):
      entries.append("{}/".format(name))

    else:
      entries.append(name)

  return entries


## Distribution name from a display label produced by '_distLabel'.
def _distFromLabel(label):
  if label.endswith(" (PPA)"):
    return label[:-len(" (PPA)")]

  return label


## Detects the running Ubuntu/Debian series codename.
#
#  @return
#    Codename string or None if it cannot be determined.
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
def _runWithProgress(progress, args, input_text=None, cwd=None):
  # NOTE: devscripts tools (debsign, dput) mishandle paths containing
  # spaces, so callers pass a basename + the artifact directory as 'cwd'
  try:
    proc = subprocess.Popen(args,
        stdin=(subprocess.PIPE if input_text else subprocess.DEVNULL),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=cwd)

  except OSError as err:
    # devscripts tools (debsign, dput) are only Recommends: report a
    # missing tool instead of crashing
    return 127, str(err)

  # Drain the pipe on a separate thread: polling without reading would
  # deadlock once the output fills the OS pipe buffer
  output_reader = []

  def _reader():
    try:
      output_reader.append(proc.stdout.read())

    except OSError:
      output_reader.append("")

  reader_thread = threading.Thread(target=_reader, daemon=True)
  reader_thread.start()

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

  reader_thread.join()

  output = (output_reader[0] if output_reader else "")
  output = (output or "").strip()

  return proc.returncode, output


## Rewrites the 'Version' field of a Debreate project text.
#
#  Used when exporting a project copy for a target distribution: the
#  version gets the distribution suffix ('~<dist>') used by the build.
#
#  @param project_text
#    \b \e string : Full project file text.
#  @param version
#    \b \e string : New 'Version' value (already suffixed).
#  @return
#    \b \e string : Project text with the new version.
def _projectTextForVersion(project_text, version):
  head, sep, tail = project_text.partition("<<CTRL>>")

  if not sep:
    return project_text

  ctrl, sep2, rest = tail.partition("<</CTRL>>")

  if not sep2:
    return project_text

  new_lines = []

  for LINE in ctrl.split("\n"):
    if LINE.startswith("Version:"):
      new_lines.append("Version: {}".format(version))

    else:
      new_lines.append(LINE)

  return "{}<<CTRL>>{}<</CTRL>>{}".format(head, "\n".join(new_lines), rest)


## A circular step badge for the publish flow indicator.
#
#  Painted with wx.PaintDC so it is a true circle (a plain StaticText
#  with a background colour renders as a square).
class StepBadge(wx.Panel):
  def __init__(self, parent, number):
    wx.Panel.__init__(self, parent, size=wx.Size(26, 26), style=wx.BORDER_NONE)

    self.SetMinSize(wx.Size(26, 26))

    self.label = str(number)
    self.clr_bg = wx.Colour("#e4e5ec")
    self.clr_fg = wx.Colour("#8a8fa0")

    self.Bind(wx.EVT_PAINT, self.OnPaint)

  ## Sets the badge state: background colour, label & text colour
  def SetState(self, colour, label, fgcolour):
    self.clr_bg = colour
    self.label = label
    self.clr_fg = fgcolour
    self.Refresh()

  def OnPaint(self, event): #@UnusedVariable
    dc = wx.PaintDC(self)
    width, height = self.GetClientSize()

    dc.SetBrush(wx.Brush(self.clr_bg))
    dc.SetPen(wx.TRANSPARENT_PEN)
    dc.DrawEllipse(0, 0, width, height)

    dc.SetFont(self.GetFont().MakeBold())
    dc.SetTextForeground(self.clr_fg)

    text_width, text_height = dc.GetTextExtent(self.label)
    dc.DrawText(self.label,
        int((width - text_width) / 2), int((height - text_height) / 2))


## Dialog for creating a new GPG key.
#
#  Collects the identity (name, email) and an optional passphrase.
class GPGKeyDialog(BaseDialog):
  def __init__(self, parent):
    BaseDialog.__init__(self, parent, wx.ID_ANY, GT("Create GPG Key"))

    self.txt_name = wx.TextCtrl(self)
    self.txt_email = wx.TextCtrl(self)
    self.txt_pass = wx.TextCtrl(self, style=wx.TE_PASSWORD)
    self.txt_pass_confirm = wx.TextCtrl(self, style=wx.TE_PASSWORD)

    lyt_fields = wx.FlexGridSizer(4, 2, 6, 8)

    for label, field in (
        (GT("Name"), self.txt_name),
        (GT("Email"), self.txt_email),
        (GT("Passphrase (optional)"), self.txt_pass),
        (GT("Confirm passphrase"), self.txt_pass_confirm),
        ):
      lyt_fields.Add(wx.StaticText(self, label=label), 0, wx.ALIGN_CENTER_VERTICAL)
      lyt_fields.Add(field, 0, wx.EXPAND)

    lyt_fields.AddGrowableCol(1)

    btn_create = AccentButton(self, wx.ID_OK, GT("Create"))
    btn_cancel = AccentButton(self, wx.ID_CANCEL, GT("Cancel"))

    btn_create.Bind(wx.EVT_BUTTON, self.OnConfirm)
    btn_cancel.Bind(wx.EVT_BUTTON, self.OnCancel)

    lyt_buttons = BoxSizer(wx.HORIZONTAL)
    lyt_buttons.Add(btn_create, 0)
    lyt_buttons.AddSpacer(6)
    lyt_buttons.Add(btn_cancel, 0)

    lyt_main = BoxSizer(wx.VERTICAL)
    lyt_main.Add(lyt_fields, 0, wx.EXPAND|wx.ALL, 12)
    lyt_main.Add(lyt_buttons, 0, wx.ALIGN_RIGHT|wx.LEFT|wx.RIGHT|wx.BOTTOM, 12)

    self.SetSizer(lyt_main)
    self.Fit()
    self.SetMinSize(self.GetSize())

  ## Values entered in the dialog
  #
  #  @return
  #    \b \e tuple : (name, email, passphrase)
  def GetValues(self):
    return (self.txt_name.GetValue().strip(),
        self.txt_email.GetValue().strip(), self.txt_pass.GetValue())

  ## Validates the fields & closes the dialog on success
  def OnConfirm(self, event=None):
    name, email, passphrase = self.GetValues()
    passphrase_confirm = self.txt_pass_confirm.GetValue()

    if not name or not email:
      ShowErrorDialog(GT("Name and email are required"), parent=self)
      return

    if "@" not in email or email.startswith("@") or email.endswith("@"):
      ShowErrorDialog(GT("Invalid email address"), parent=self)
      return

    if passphrase != passphrase_confirm:
      ShowErrorDialog(GT("Passphrases do not match"), parent=self)
      return

    self.EndModal(wx.ID_OK)

  ## Closes the dialog without creating a key
  def OnCancel(self, event=None):
    self.EndModal(wx.ID_CANCEL)


## Dialog for creating a new PPA on Launchpad.
class NewPPADialog(BaseDialog):
  def __init__(self, parent):
    BaseDialog.__init__(self, parent, wx.ID_ANY, GT("Create New PPA"))

    self.txt_name = wx.TextCtrl(self)
    self.txt_display = wx.TextCtrl(self)
    self.txt_description = wx.TextCtrl(self, style=wx.TE_MULTILINE)
    self.txt_description.SetMinSize(wx.Size(320, 80))

    lyt_fields = wx.FlexGridSizer(3, 2, 6, 8)

    for label, field in (
        (GT("Name"), self.txt_name),
        (GT("Display name"), self.txt_display),
        (GT("Description"), self.txt_description),
        ):
      lyt_fields.Add(wx.StaticText(self, label=label), 0, wx.ALIGN_CENTER_VERTICAL|wx.TOP, 4)
      lyt_fields.Add(field, 0, wx.EXPAND)

    lyt_fields.AddGrowableCol(1)

    txt_hint = wx.StaticText(self,
        label=GT("Name: lowercase letters, digits, '+' or '-' (e.g. 'my-app')"))

    btn_create = AccentButton(self, wx.ID_OK, GT("Create"))
    btn_cancel = AccentButton(self, wx.ID_CANCEL, GT("Cancel"))

    btn_create.Bind(wx.EVT_BUTTON, self.OnConfirm)
    btn_cancel.Bind(wx.EVT_BUTTON, self.OnCancel)

    lyt_buttons = BoxSizer(wx.HORIZONTAL)
    lyt_buttons.Add(btn_create, 0)
    lyt_buttons.AddSpacer(6)
    lyt_buttons.Add(btn_cancel, 0)

    lyt_main = BoxSizer(wx.VERTICAL)
    lyt_main.Add(lyt_fields, 0, wx.EXPAND|wx.ALL, 12)
    lyt_main.Add(txt_hint, 0, wx.LEFT|wx.RIGHT|wx.BOTTOM, 12)
    lyt_main.Add(lyt_buttons, 0, wx.ALIGN_RIGHT|wx.LEFT|wx.RIGHT|wx.BOTTOM, 12)

    self.SetSizer(lyt_main)
    self.Fit()
    self.SetMinSize(self.GetSize())

  ## Values entered in the dialog
  #
  #  @return
  #    \b \e tuple : (name, display_name, description)
  def GetValues(self):
    return (self.txt_name.GetValue().strip(),
        self.txt_display.GetValue().strip(),
        self.txt_description.GetValue().strip())

  ## Validates the fields & closes the dialog on success
  def OnConfirm(self, event=None):
    name, display_name, description = self.GetValues() #@UnusedVariable

    if not name:
      ShowErrorDialog(GT("PPA name is required"), parent=self)
      return

    if not PPA_NAME_RE.match(name):
      ShowErrorDialog(GT(
          "Invalid PPA name: use lowercase letters, digits, '+' or '-',\n"
          "starting with a letter or digit (2-63 characters)"), parent=self)
      return

    if not display_name:
      ShowErrorDialog(GT("Display name is required"), parent=self)
      return

    self.EndModal(wx.ID_OK)

  ## Closes the dialog without creating a PPA
  def OnCancel(self, event=None):
    self.EndModal(wx.ID_CANCEL)


## Dialog for adding a 'debian/copyright' file to a source package rebuilt
#  from a binary.
#
#  Reuses the license templates of the 'Copyright' page (dbr.templates):
#  the full license text or a short reference (copyright header + path).
class CopyrightDialog(BaseDialog):
  ## Constructor
  #
  #  @param initial_text
  #    Optional text to prefill the copyright area with.
  def __init__(self, parent, initial_text=""):
    BaseDialog.__init__(self, parent, wx.ID_ANY, GT("Add Copyright"))

    # Same license sources as the 'Available Templates' list of the
    # Copyright page: user's local licenses + system licenses
    # (/usr/share/common-licenses) + the app's templates.
    licenses = GetLocalLicenses()
    for LIC in GetSysLicenses():
      if LIC not in licenses:
        licenses.append(LIC)
    for LIC in GetCustomLicenses():
      if LIC not in licenses:
        licenses.append(LIC)
    licenses.sort(key=str.lower)

    self.chc_license = wx.Choice(self, choices=licenses)

    if licenses:
      self.chc_license.SetSelection(0)

    self.rb_full = wx.RadioButton(self, label=GT("Full Template"), style=wx.RB_GROUP)
    self.rb_short = wx.RadioButton(self, label=GT("Short Template"))
    self.rb_full.SetValue(True)

    txt_note = wx.StaticText(self,
        label=GT("The binary package does not include a copyright file."))

    self.txt_copyright = wx.TextCtrl(self, style=wx.TE_MULTILINE)
    self.txt_copyright.SetMinSize(wx.Size(440, 220))

    if initial_text:
      self.txt_copyright.SetValue(initial_text)

    self.chc_license.Bind(wx.EVT_CHOICE, self.__updatePreview)
    self.rb_full.Bind(wx.EVT_RADIOBUTTON, self.__updatePreview)
    self.rb_short.Bind(wx.EVT_RADIOBUTTON, self.__updatePreview)

    btn_add = AccentButton(self, wx.ID_OK, GT("Add"))
    btn_cancel = AccentButton(self, wx.ID_CANCEL, GT("Cancel"))

    btn_add.Bind(wx.EVT_BUTTON, self.OnConfirm)
    btn_cancel.Bind(wx.EVT_BUTTON, self.OnCancel)

    lyt_license_row = BoxSizer(wx.HORIZONTAL)
    lyt_license_row.Add(wx.StaticText(self, label=GT("License")), 0,
        wx.ALIGN_CENTER_VERTICAL)
    lyt_license_row.Add(self.chc_license, 0, wx.LEFT, 8)
    lyt_license_row.AddSpacer(12)
    lyt_license_row.Add(self.rb_full, 0, wx.ALIGN_CENTER_VERTICAL)
    lyt_license_row.AddSpacer(8)
    lyt_license_row.Add(self.rb_short, 0, wx.ALIGN_CENTER_VERTICAL)

    lyt_buttons = BoxSizer(wx.HORIZONTAL)
    lyt_buttons.Add(btn_add, 0)
    lyt_buttons.AddSpacer(6)
    lyt_buttons.Add(btn_cancel, 0)

    lyt_main = BoxSizer(wx.VERTICAL)
    lyt_main.Add(txt_note, 0, wx.LEFT|wx.RIGHT|wx.TOP, 12)
    lyt_main.Add(lyt_license_row, 0, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP, 10)
    lyt_main.Add(self.txt_copyright, 0, wx.EXPAND|wx.ALL, 10)
    lyt_main.Add(lyt_buttons, 0, wx.ALIGN_RIGHT|wx.LEFT|wx.RIGHT|wx.BOTTOM, 12)

    self.SetSizer(lyt_main)
    self.Fit()
    self.SetMinSize(self.GetSize())

    self.__updatePreview()

  ## Fills the text area with the selected license template
  def __updatePreview(self, event=None): #@UnusedVariable
    license_name = self.chc_license.GetStringSelection()

    if not license_name:
      return

    template_path = GetLicenseTemplateFile(license_name)

    if not template_path:
      return

    if self.rb_full.GetValue():
      self.txt_copyright.SetValue(fileio.readFile(template_path) or "")

    else:
      self.txt_copyright.SetValue("{}\n\n{}\n".format(
          copyright_header.format(GetYear()), template_path))

  ## Copyright text entered in the dialog
  def GetValues(self):
    return self.txt_copyright.GetValue()

  ## Closes the dialog
  def OnConfirm(self, event=None): #@UnusedVariable
    self.EndModal(wx.ID_OK)

  ## Closes the dialog without changes
  def OnCancel(self, event=None): #@UnusedVariable
    self.EndModal(wx.ID_CANCEL)


class Page(ui.page.Page):
  ## Constructor
  #
  #  @param parent
  #    Parent <b><i>wx.Window</i></b> instance
  def __init__(self, parent):
    super().__init__(parent, pgid.SOURCE_PPA)

    # *** Source options (the page always rebuilds from a binary package) *** #

    self.pnl_format = BorderedPanel(self)

    # *** Binary package *** #

    self.txt_deb = wx.StaticText(self.pnl_format, label=GT("Binary package"))
    self.file_deb = wx.FilePickerCtrl(self.pnl_format, wx.ID_ANY, wx.EmptyString,
        message=GT("Select the binary package"), wildcard="*.deb")

    # *** Distributions (changelog target series) *** #

    txt_distribution = wx.StaticText(self.pnl_format,
        label=GT("Distributions (changelog)"))

    # Debian + Ubuntu series; several can be checked and one source
    # package is built per checked distribution
    dist_choices = list(DISTRIBUTIONS)

    # Include user-defined distribution names (Changelog page)
    for NAME in GetDistributionList():
      if NAME not in dist_choices:
        dist_choices.append(NAME)

    detected = _detectDistribution()
    if detected and detected not in dist_choices:
      dist_choices.append(detected)

    # Ubuntu series are marked with a ' (PPA)' suffix: only they can be
    # uploaded to a Launchpad PPA
    self.lst_distributions = wx.CheckListBox(self.pnl_format,
        choices=[_distLabel(NAME) for NAME in dist_choices])
    # Compact: 4 rows are enough (it scrolls)
    self.lst_distributions.SetMinSize(wx.Size(-1, 96))

    # Default: the distribution carried by the selected .deb's version
    # (e.g. '1.4~noble' -> 'noble'). If the package carries none, or no
    # .deb is selected yet, nothing is checked; OnBuildSource warns in
    # that case.
    self.__applyDefaultDistribution()

    # Hint: PPAs only build Ubuntu series
    txt_dist_note = wx.StaticText(self.pnl_format,
        label=GT("Only Ubuntu series are uploaded to the PPA; Debian distributions are left in the output directory"))

    # *** Output directory *** #

    txt_output = wx.StaticText(self.pnl_format, label=GT("Output directory"))
    # Default to the configured projects directory, but the user can
    # still pick any other one
    self.dir_output = wx.DirPickerCtrl(self.pnl_format, wx.ID_ANY,
        GetProjectDir() or os.getcwd(),
        message=GT("Select the output directory"))

    # *** Publish flow: build -> sign -> upload (fixed-height stepper) *** #

    self.__last_artifacts = []
    self.__signed = False
    self.__step = 1
    self.__upload_available = False

    # Optional copyright/license text for 'debian/copyright' when the
    # binary package does not ship one (see OnBuildSource)
    self.__copyright_text = None

    self.pnl_flow = BorderedPanel(self)

    # Step indicator: a badge + a label per step
    self.__step_marks = []
    self.__step_labels = []

    for step_no, step_label in ((1, GT("Build Source Package")), (2, GT("Sign")),):
      mark = StepBadge(self.pnl_flow, step_no)
      self.__step_marks.append(mark)

      lbl = wx.StaticText(self.pnl_flow, label=step_label)
      self.__step_labels.append(lbl)

    # Content of the active step: only one of these is shown at a time
    self.pnl_step_build = wx.Panel(self.pnl_flow)
    btn_build = AccentButton(self.pnl_step_build, btnid.BUILD, GT("Build Source Package"))

    # Optional: also build each distribution's binary package from the
    # per-distribution project file
    self.chk_build_binaries = wx.CheckBox(self.pnl_step_build,
        label=GT("Build the binary package for each distribution"))
    self.chk_build_binaries.SetValue(True)

    # Add or change the 'debian/copyright' text of the rebuilt source
    self.btn_copyright = AccentButton(self.pnl_step_build, ID_BTN_COPYRIGHT, GT("Copyright..."))

    self.pnl_step_sign = wx.Panel(self.pnl_flow)
    txt_gpgkey = wx.StaticText(self.pnl_step_sign, label=GT("GPG key"))
    self.chc_gpgkey = wx.Choice(self.pnl_step_sign)
    self.__refreshGPGKeys()

    txt_sign_note = wx.StaticText(self.pnl_step_sign,
        label=GT("The .dsc and .changes files are signed with the selected key"))

    btn_gpgnew = AccentButton(self.pnl_step_sign, ID_BTN_GPGNEW, GT("Create GPG Key..."))
    btn_gpgnew.Bind(wx.EVT_BUTTON, self.OnCreateGPGKey)

    btn_sign = AccentButton(self.pnl_step_sign, ID_BTN_SIGN, GT("Sign"))

    # *** Optional 'Publish to PPA' (not a flow step) *** #
    # The panel is always visible but stays disabled until the artifacts
    # of the current build are signed & a concrete Ubuntu series exists.
    self.pnl_step_upload = wx.Panel(self.pnl_flow)
    self.txt_publish = wx.StaticText(self.pnl_step_upload,
        label=GT("Publish to PPA (optional - available after signing)"))
    txt_ppa = wx.StaticText(self.pnl_step_upload, label=GT("PPA target"))
    self.txt_ppa = wx.TextCtrl(self.pnl_step_upload, value=GetPPATarget())
    self.btn_ppanew = AccentButton(self.pnl_step_upload, ID_BTN_PPANEW, GT("New PPA..."))
    self.btn_ppanew.Bind(wx.EVT_BUTTON, self.OnNewPPA)
    self.btn_upload = AccentButton(self.pnl_step_upload, ID_BTN_UPLOAD, GT("Upload to PPA"))
    self.__setPublishEnabled(False)

    self.__step_font = self.__step_labels[0].GetFont()

    # One-line result of the last completed step
    self.txt_step_result = wx.StaticText(self.pnl_flow, label=wx.EmptyString)
    self.txt_step_result.SetForegroundColour(
        wx.Colour(getattr(dbr.theme, "SUCCESS_COLOR", "#28a745")))

    # *** Log output (compact, inside the flow panel) *** #

    self.txt_log = TerminalLog(self.pnl_flow, style=wx.HSCROLL|wx.BORDER_SUNKEN)
    # The log takes most of the remaining vertical space (no max cap:
    # it grows when the window is enlarged)
    self.txt_log.SetMinSize(wx.Size(-1, 220))
    # Placeholder so the (empty) log area is clearly visible
    self.txt_log.SetValue(GT("The build output is shown here"))

    # *** Event Handling *** #

    self.file_deb.Bind(wx.EVT_FILEPICKER_CHANGED, self.OnDebPicked)
    btn_build.Bind(wx.EVT_BUTTON, self.OnBuildSource)
    self.btn_copyright.Bind(wx.EVT_BUTTON, self.OnCopyright)
    btn_sign.Bind(wx.EVT_BUTTON, self.OnSignArtifacts)
    self.btn_upload.Bind(wx.EVT_BUTTON, self.OnUploadToPPA)

    # *** Layout *** #

    # Left column: distributions checklist
    lyt_format_left = BoxSizer(wx.VERTICAL)
    lyt_format_left.Add(txt_distribution, 0)
    lyt_format_left.Add(self.lst_distributions, 0, wx.EXPAND|wx.TOP, 3)

    # Right column: binary package / upstream dir, output dir & note
    lyt_format_right = BoxSizer(wx.VERTICAL)
    lyt_format_right.Add(self.txt_deb, 0)
    lyt_format_right.Add(self.file_deb, 0, wx.EXPAND|wx.TOP, 3)
    lyt_format_right.Add(txt_output, 0, wx.TOP, 10)
    lyt_format_right.Add(self.dir_output, 0, wx.EXPAND|wx.TOP, 3)
    lyt_format_right.Add(txt_dist_note, 0, wx.TOP, 3)

    # Two columns sharing the panel width: binary package & output
    # settings on the left, distributions checklist on the right
    lyt_format_cols = BoxSizer(wx.HORIZONTAL)
    lyt_format_cols.Add(lyt_format_right, 1, wx.EXPAND)
    lyt_format_cols.AddSpacer(16)
    lyt_format_cols.Add(lyt_format_left, 0, wx.EXPAND)

    self.pnl_format.SetSizer(lyt_format_cols)
    self.pnl_format.SetAutoLayout(True)

    # Step content panels
    lyt_step_build = BoxSizer(wx.VERTICAL)
    lyt_step_build.Add(self.chk_build_binaries, 0, wx.ALIGN_CENTER_HORIZONTAL|wx.TOP, 4)

    lyt_step_build_btns = BoxSizer(wx.HORIZONTAL)
    lyt_step_build_btns.AddStretchSpacer()
    lyt_step_build_btns.Add(self.btn_copyright, 0)
    lyt_step_build_btns.AddSpacer(12)
    lyt_step_build_btns.Add(btn_build, 0)
    lyt_step_build_btns.AddStretchSpacer()
    lyt_step_build.Add(lyt_step_build_btns, 0, wx.EXPAND|wx.TOP, 4)
    self.pnl_step_build.SetSizer(lyt_step_build)

    lyt_sign_row = BoxSizer(wx.HORIZONTAL)
    lyt_sign_row.Add(txt_gpgkey, 0, wx.TOP|wx.LEFT, 6)
    lyt_sign_row.AddSpacer(8)
    lyt_sign_row.Add(self.chc_gpgkey, 1, wx.EXPAND|wx.TOP, 6)
    lyt_sign_row.AddSpacer(8)
    lyt_sign_row.Add(btn_sign, 0, wx.TOP, 6)
    lyt_sign_row.AddSpacer(8)
    lyt_sign_row.Add(btn_gpgnew, 0, wx.TOP|wx.RIGHT, 6)

    lyt_step_sign = BoxSizer(wx.VERTICAL)
    lyt_step_sign.Add(lyt_sign_row, 0, wx.EXPAND)
    lyt_step_sign.Add(txt_sign_note, 0, wx.LEFT|wx.TOP, 3)
    self.pnl_step_sign.SetSizer(lyt_step_sign)

    lyt_ppa_row = BoxSizer(wx.HORIZONTAL)
    lyt_ppa_row.Add(txt_ppa, 0, wx.ALIGN_CENTER_VERTICAL|wx.TOP, 6)
    lyt_ppa_row.AddSpacer(8)
    lyt_ppa_row.Add(self.txt_ppa, 1, wx.EXPAND|wx.TOP, 6)
    lyt_ppa_row.AddSpacer(8)
    lyt_ppa_row.Add(self.btn_upload, 0, wx.TOP, 6)
    lyt_ppa_row.AddSpacer(8)
    lyt_ppa_row.Add(self.btn_ppanew, 0, wx.TOP|wx.RIGHT, 6)

    lyt_step_upload = BoxSizer(wx.VERTICAL)
    lyt_step_upload.Add(self.txt_publish, 0, wx.LEFT|wx.TOP, 6)
    lyt_step_upload.Add(lyt_ppa_row, 0, wx.EXPAND)
    self.pnl_step_upload.SetSizer(lyt_step_upload)

    # Step indicator row
    lyt_steps = BoxSizer(wx.HORIZONTAL)
    lyt_steps.AddStretchSpacer()

    for i in range(len(self.__step_marks)):
      if i:
        arrow = wx.StaticText(self.pnl_flow, label="\u2192")
        arrow.SetForegroundColour(wx.Colour("#8a8fa0"))
        lyt_steps.AddSpacer(12)
        lyt_steps.Add(arrow, 0, wx.ALIGN_CENTER_VERTICAL)
        lyt_steps.AddSpacer(12)

      lyt_steps.Add(self.__step_marks[i], 0, wx.ALIGN_CENTER_VERTICAL)
      lyt_steps.AddSpacer(6)
      lyt_steps.Add(self.__step_labels[i], 0, wx.ALIGN_CENTER_VERTICAL)

    lyt_steps.AddStretchSpacer()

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
    lyt_main.Add(self.pnl_format, 0, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP, 10)
    lyt_main.Add(self.pnl_flow, 1, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP|wx.BOTTOM, 10)

    self.SetAutoLayout(True)
    self.SetSizer(lyt_main)
    self.Layout()

    self.__UpdateDebInfo()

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
    self.txt_log.SetValue(GT("The build output is shown here"))
    self.__last_artifacts = []
    self.__signed = False
    self.__upload_available = False
    self.__copyright_text = None
    self.txt_step_result.SetLabel(wx.EmptyString)
    self.__setPublishEnabled(False)
    self.__setStep(1)
    for i in range(self.lst_distributions.GetCount()):
      self.lst_distributions.Check(i, False)

  ## Sets the active step of the publish flow (1: build, 2: sign;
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

  ## Shows the information of the picked binary package (.deb) in the
  #  log area
  def __UpdateDebInfo(self):

    deb_path = self.file_deb.GetPath()

    if not deb_path or not os.path.isfile(deb_path):
      self.txt_log.SetValue(GT("Select a binary package (.deb)"))
      return

    try:
      fields = readDebInfo(deb_path)

    except RuntimeError as e:
      self.txt_log.SetValue(GT("Could not read package information:\n\n{}").format(e))
      return

    heading = "=== {} ===".format(GT("Package information"))

    lines = [
        heading,
        GT("Package: {}").format(fields.get("Package", GT("(unknown)"))),
        GT("Version: {}").format(fields.get("Version", GT("(unknown)"))),
        GT("Architecture: {}").format(fields.get("Architecture", GT("(unknown)"))),
        GT("Maintainer: {}").format(fields.get("Maintainer", GT("(unknown)"))),
        "",
        GT("Description:"),
        (fields.get("Description", GT("(none)")) or GT("(none)")),
        ]

    self.txt_log.SetValue("\n".join(lines))

  ## Called when a new .deb is picked: resets the page so the newly
  ##  selected package can be built from scratch, then shows its info
  ##  and pre-checks the distribution carried by its version.
  def OnDebPicked(self, event=None): #@UnusedVariable
    self.reset()
    self.__UpdateDebInfo()
    self.__applyDefaultDistribution()

  ## Checks the distribution carried by the selected .deb's version as the
  ##  only default. If the package carries no known distribution codename,
  ##  or no .deb is selected, every distribution is left unchecked.
  def __applyDefaultDistribution(self):
    deb_path = self.file_deb.GetPath()

    codename = None
    if deb_path and os.path.isfile(deb_path):
      try:
        fields = readDebInfo(deb_path)
        codename = extractVersionCodename(fields.get("Version", ""))
      except RuntimeError:
        codename = None

    # Uncheck everything first
    for i in range(self.lst_distributions.GetCount()):
      self.lst_distributions.Check(i, False)

    if codename:
      idx = self.lst_distributions.FindString(_distLabel(codename))
      if idx != wx.NOT_FOUND:
        self.lst_distributions.Check(idx, True)

  ## Builds the source package
  ## Repopulates the distribution list, preserving checked items.
  #
  #  Called when a new distribution name is remembered on the Changelog
  #  page, so it is selectable here without restarting the application.
  def reloadDistributions(self):
    dist_choices = list(DISTRIBUTIONS)

    for NAME in GetDistributionList():
      if NAME not in dist_choices:
        dist_choices.append(NAME)

    # Preserve the current checks; drop names no longer listed
    checked = [_distLabel(_distFromLabel(N)) for N in self.lst_distributions.GetCheckedStrings()
        if _distFromLabel(N) in dist_choices]

    self.lst_distributions.Set([_distLabel(NAME) for NAME in dist_choices])
    self.lst_distributions.SetCheckedStrings(checked)

  ## Checks if a binary package ships a 'copyright' file
  def __debShipsCopyright(self, deb_path):
    result = subprocess.run(("dpkg-deb", "-c", deb_path),
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    return "/copyright" in result.stdout.decode("utf-8", "replace")

  ## Opens the copyright dialog and stores the chosen text
  def OnCopyright(self, event=None): #@UnusedVariable
    dialog = CopyrightDialog(ui.app.getMainWindow(),
        initial_text=self.__copyright_text or "")

    if dialog.ShowModal() == wx.ID_OK:
      self.__copyright_text = dialog.GetValues().strip() or None

    dialog.Destroy()

  def OnBuildSource(self, event=None): #@UnusedVariable
    output_dir = self.dir_output.GetPath()

    # One source package is built per checked distribution
    distributions = [_distFromLabel(N) for N in self.lst_distributions.GetCheckedStrings()]

    if not distributions:
      ShowErrorDialog(GT("No distribution selected. Check at least one distribution in the list."))
      return

    deb_path = self.file_deb.GetPath()

    if not os.path.isdir(output_dir):
      ShowErrorDialog(GT("Select a valid output directory"))
      return

    if not deb_path or not os.path.isfile(deb_path):
      ShowErrorDialog(GT("Select a valid binary package (.deb)"))
      return

    # The binary does not ship a copyright file: offer adding one from a
    # license template before building (the source tarball is sealed by
    # dpkg-buildpackage, so it cannot be changed afterwards)
    if not self.__copyright_text and not self.__debShipsCopyright(deb_path):
      self.OnCopyright()

    progress = ProgressDialog(ui.app.getMainWindow(),
        GT("Building source packages"), GT("Preparing"), maximum=100)

    # Build results per distribution
    results = []

    try:
      total = len(distributions)

      for index, distribution in enumerate(distributions):
        progress.Update(int(index * 100 / total),
            GT("Building for {}... ({}/{})").format(distribution, index + 1, total))

        # Map each package's 0-100 progress onto its slice of the whole batch
        slice_progress = ProgressSlice(progress, index, total)

        # Each distribution gets its own source package, with the
        # codename appended to the Debian version ('~<dist>') so the
        # artifact names don't collide. 'unstable' keeps the plain
        # version, following Debian convention; 'ubuntu' is generic and
        # keeps the plain version too
        version_suffix = "" if distribution in ("unstable", "ubuntu") else "~{}".format(distribution)

        # Rebuild the source from the binary package
        changes_file, lintian_output, build_output, warnings, project_file = rebuildSourceFromDeb(
            deb_path, output_dir, distribution=distribution, progress=slice_progress,
            version_suffix=version_suffix, copyright_text=self.__copyright_text)

        # Create a project file per distribution, named after the source
        # output directory ('pkgsync_3.22~noble_source' -> 'pkgsync_3.22~noble.dbp')
        project_created = None

        source_dir = os.path.basename(os.path.dirname(changes_file))

        if source_dir.endswith("_source"):
          project_created = os.path.join(GetProjectDir(),
              "{}.dbp".format(source_dir[:-len("_source")]))

          try:
            if project_file:
              # The project generated from the .deb carries the ORIGINAL
              # version: stamp this distribution's version on the copy
              with open(project_file, "r", encoding="utf-8") as f:
                project_text = f.read()

              with open(project_created, "w", encoding="utf-8") as f:
                f.write(_projectTextForVersion(project_text,
                    source_dir[:-len("_source")].split("_", 1)[-1]))

          except OSError as e:
            warnings.append(GT("Could not create project {}: {}").format(project_created, e))
            project_created = None

        # Optionally build this distribution's binary package from the
        # per-distribution project (its version is already suffixed, so no
        # further distribution stamping is passed)
        deb_file = None

        if project_created and self.chk_build_binaries.GetValue():
          try:
            deb_file, deb_output = buildDebFromProject(project_created,
                os.path.dirname(changes_file), progress=slice_progress)

          except RuntimeError as e:
            warnings.append(GT("Could not build the binary package for {}: {}").format(distribution, e))

        results.append({
          "distribution": distribution,
          "changes_file": changes_file,
          "lintian_output": lintian_output,
          "warnings": warnings,
          "project_file": project_file,
          "project_created": project_created,
          "deb_file": deb_file,
          })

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

    if self.__copyright_text:
      log.append(GT("Copyright: added to the source packages"))

    for res in results:
      log.append(GT("=== {} ===").format(res["distribution"]))

      if res["warnings"]:
        for warning in res["warnings"]:
          log.append("  ⚠ {}".format(warning))

      log.append(GT("Source package built successfully"))
      log.append(GT("Changes file: {}").format(res["changes_file"]))

      if res["project_created"]:
        log.append(GT("Project created: {}").format(res["project_created"]))

      elif res["project_file"]:
        log.append(GT("Project file: {}").format(res["project_file"]))

      if res["deb_file"]:
        log.append(GT("Deb package ({}): {}").format(res["distribution"], res["deb_file"]))

      log.append(GT("=== lintian ({}) ===").format(res["distribution"]))
      log.append(res["lintian_output"] or GT("(no output)"))
      log.append("")

    # Remember the artifacts for the sign & upload actions
    self.__last_artifacts = [(r["changes_file"], r["distribution"]) for r in results]
    self.__signed = False

    # 'Upload to PPA' is only possible with a concrete Ubuntu series
    # (generic 'ubuntu'/'devel' and Debian distributions cannot be uploaded)
    self.__upload_available = any(
        d in UBUNTU_SERIES and d not in PPA_GENERIC_SERIES
        for _, d in self.__last_artifacts)

    # Fresh artifacts: the optional publish panel waits for a new signature
    self.__setPublishEnabled(False)

    # Advance the publish flow to the signing step
    self.txt_step_result.SetLabel(
        GT("\u2713 {} source package(s) built").format(len(results)))
    self.__setStep(2)

    self.txt_log.SetValue("\n".join(log))

  ## Signs the artifacts of the last build with the selected GPG key
  def OnSignArtifacts(self, event=None): #@UnusedVariable
    selection = self.chc_gpgkey.GetSelection()

    if selection == wx.NOT_FOUND or not self.chc_gpgkey.GetClientData(selection):
      ShowErrorDialog(GT("No GPG secret key found - create one with 'Create GPG Key...'"))
      return

    if not self.__last_artifacts:
      ShowErrorDialog(GT("Build a source package first"))
      return

    fpr = self.chc_gpgkey.GetClientData(self.chc_gpgkey.GetSelection())

    log = [GT("=== debsign ===")]
    failed = False

    progress = ProgressDialog(ui.app.getMainWindow(), GT("Signing artifacts"),
        GT("Waiting for the GPG passphrase prompt..."))

    try:
      for changes_file, _dist in self.__last_artifacts:
        # NOTE: signing the .changes is enough: 'debsign' signs the
        # referenced .dsc & .buildinfo as part of it. Signing the .dsc
        # separately first only triggers an 'already signed' prompt.
        if not changes_file or not os.path.isfile(changes_file):
          continue

        returncode, output = _runWithProgress(progress,
            ("debsign", "-k", fpr, os.path.basename(changes_file)),
            cwd=os.path.dirname(changes_file))

        if returncode:
          failed = True
          log.append(GT("Failed to sign {}:").format(os.path.basename(changes_file)))

        else:
          log.append(GT("Signed {}").format(os.path.basename(changes_file)))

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
      self.txt_step_result.SetLabel(GT("\u2713 Artifacts signed"))

      # Show the first level of each '_source' directory AFTER signing:
      # the per-series artifacts are complete by then
      for changes_file, _dist in self.__last_artifacts:
        res_dir = os.path.dirname(changes_file) if changes_file else None

        if res_dir and os.path.isdir(res_dir):
          log.append(GT("Source directory: {}").format(res_dir))

          try:
            log.extend("  {}".format(name) for name in _listDirLevel(res_dir))

          except OSError as e:
            log.append(GT("  \u26a0 Could not list the source directory: {}").format(e))

      # The flow is complete: every step badge shows as done
      self.__setStep(3)

      # The publish controls are available once the artifacts are signed
      self.__setPublishEnabled(True)

      if not self.__upload_available:
        log.append(GT("(No concrete Ubuntu series was built; the artifacts cannot be uploaded to a PPA)"))

    self.txt_log.AppendText("\n\n" + "\n".join(log))

  ## Repopulates the GPG key choice from the user's keyring
  def __refreshGPGKeys(self):
    self.chc_gpgkey.Clear()
    self.__gpg_keys = _listSecretKeys()

    for label, fpr in self.__gpg_keys:
      self.chc_gpgkey.Append("{} ({})".format(label, fpr[-8:]), fpr)

    if self.chc_gpgkey.GetCount():
      self.chc_gpgkey.SetSelection(0)

    else:
      # Placeholder so the control is never empty & cryptic
      self.chc_gpgkey.Append(GT("No GPG key found"), None)
      self.chc_gpgkey.SetSelection(0)

  ## Creates a new GPG key & publishes it on the Ubuntu keyserver.
  #
  #  Launchpad requires the key to be confirmed on the user's account
  #  (fingerprint checked on the web) before a PPA accepts uploads signed
  #  with it, so the user is offered to open the Launchpad page afterwards.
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

  ## Uploads the signed artifacts of the last build to the target PPA
  def OnUploadToPPA(self, event=None): #@UnusedVariable
    if not self.__last_artifacts:
      ShowErrorDialog(GT("Build a source package first"))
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

    # PPAs only build Ubuntu series; Debian distributions are left in the
    # output directory for the user's own repository.
    uploadable = [a for a in self.__last_artifacts
        if a[1] in UBUNTU_SERIES and a[1] not in PPA_GENERIC_SERIES]
    skipped = [a for a in self.__last_artifacts if a[1] not in UBUNTU_SERIES]

    if not uploadable:
      ShowErrorDialog(GT("None of the built distributions can be uploaded to a PPA (Ubuntu series only)"))
      return

    log = [GT("=== dput ===")]

    for changes_file, dist in skipped:
      log.append(GT("({} is a Debian distribution; its artifacts are left in the output directory)").format(dist))

    progress = ProgressDialog(ui.app.getMainWindow(), GT("Uploading to PPA"),
        GT("Uploading to {}...").format(ppa))

    failed = False

    try:
      for changes_file, dist in uploadable:
        log.append(GT("Uploading {} ({}) to {}...").format(os.path.basename(changes_file), dist, ppa))
        returncode, output = _runWithProgress(progress,
            ("dput", ppa, os.path.basename(changes_file)),
            input_text="y\n", cwd=os.path.dirname(changes_file))
        if output:
          log.append(output)
        if returncode:
          failed = True
          log.append(GT("Upload failed for {}").format(dist))
        else:
          log.append(GT("Upload accepted for {}").format(dist))

    finally:
      progress.Destroy()

    if not failed:
      log.append(GT("(Launchpad queues the build; check your PPA page or the notification email)"))

    self.txt_log.AppendText("\n\n" + "\n".join(log))
