# ******************************************************
# * Copyright (C) 2016-2023 - Jordan Irwin (AntumDeluge) *
# ******************************************************
# * This software is licensed under the MIT license.   *
# * See: LICENSE.txt for details.                      *
# ******************************************************

## Offline manual viewer with print & PDF export support.
#
#  @module ui.manual

import os
import re
import subprocess

import wx

from ui.dialog import ShowErrorDialog

from dbr.language import GT
from libdbr import paths
from libdbr.logger import Logger

# WebKitGTK (backend of wx.html2.WebView) fails to render without GPU
# access (see ui/main.py). These variables must be set BEFORE importing
# wx.html2.
os.environ.setdefault("WEBKIT_DISABLE_COMPOSITING_MODE", "1")
os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")

import wx.html
try:
  import wx.html2
except ImportError:
  # wxPython < 4.1 has no wx.html2 module; ShowManualDialog falls back
  # to wx.html.HtmlWindow
  setattr(wx, "html2", None)

_logger = Logger(__name__)

## External HTML->PDF converters, in order of preference.
PDF_CONVERTERS = ("wkhtmltopdf", "weasyprint")


## Finds an installed external HTML->PDF converter.
#
#  @return
#    `(command, name)` tuple, or `None` if no converter is available.
def getPDFConverter():
  for name in PDF_CONVERTERS:
    cmd = paths.getExecutable(name)
    if cmd:
      return (cmd, name)

  return None


## Rewrites relative 'src'/'href' references of a manual HTML file to
#  absolute paths so the content can be rendered (or converted) from
#  any working directory.
#
#  @param html_file
#    \b \e string : Path to the manual HTML file.
#  @return
#    \b \e string : HTML text with absolute local references.
def localizeHtml(html_file):
  with open(html_file, encoding="utf-8") as f:
    html = f.read()

  dir_docs = os.path.dirname(os.path.abspath(html_file))

  def absolutize(match):
    attr, quote, ref = match.group(1), match.group(2), match.group(3)
    return "{}={}{}{}".format(attr, quote, os.path.join(dir_docs, ref), quote)

  pattern = r"(src|href)\s*=\s*([\"'])(?!https?:|file:|mailto:|#|data:)([^\"']+)\2"

  return re.sub(pattern, absolutize, html)


## Prints the manual with the system print dialog (wxHTML renderer).
#
#  On GTK the print dialog offers a 'Print to a file' option that can
#  generate a PDF, so this works even without external tools.
#  wxHTML does not support CSS, so relative image references are
#  converted to absolute paths before printing.
#
#  @param parent
#    <b><i>wx.Window</i></b> parent window for the print dialog.
#  @param html_file
#    \b \e string : Path to the manual HTML file.
#  @return
#    `True` if a print job was started.
def printManual(parent, html_file):
  printer = wx.html.HtmlEasyPrinting(GT("Debreate Manual"), parent)

  return printer.PrintText(localizeHtml(html_file))


## Exports the manual to a PDF file.
#
#  Uses an external HTML->PDF converter (wkhtmltopdf or weasyprint) for
#  high-fidelity output. If none is installed, the user is advised to
#  use 'Print' and the 'Print to a file' option of the print dialog.
#
#  @param parent
#    <b><i>wx.Window</i></b> parent window for the file dialog.
#  @param html_file
#    \b \e string : Path to the manual HTML file.
#  @return
#    `True` if the PDF was written.
def exportManualPdf(parent, html_file):
  converter = getPDFConverter()

  if not converter:
    wx.MessageBox(GT("Cannot export the manual as PDF. Install 'wkhtmltopdf' or 'weasyprint', or use 'Print' and choose 'Print to a file' to generate a PDF."),
        GT("Debreate Manual"), style=wx.ICON_INFORMATION)
    return False

  cmd, name = converter

  default_file = os.path.basename(html_file)
  default_file = os.path.splitext(default_file)[0] + ".pdf"

  with wx.FileDialog(parent, GT("Save as PDF"), defaultFile=default_file,
      wildcard="PDF|*.pdf", style=wx.FD_SAVE|wx.FD_OVERWRITE_PROMPT) as dlg_file:
    if dlg_file.ShowModal() != wx.ID_OK:
      return False

    dest = dlg_file.GetPath()

  # Run the converter from the manual's directory so that relative
  # references (e.g. 'manual-images/') resolve correctly
  if name == "wkhtmltopdf":
    proc_args = [cmd, "--enable-local-file-access", os.path.abspath(html_file), dest]
  else:
    proc_args = [cmd, os.path.abspath(html_file), dest]

  result = subprocess.run(proc_args, cwd=os.path.dirname(os.path.abspath(html_file)),
      stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

  if result.returncode != 0:
    details = result.stdout.decode(errors="replace")
    _logger.error("manual PDF export failed: {}".format(details))
    ShowErrorDialog(GT("Cannot export the manual as PDF. Install 'wkhtmltopdf' or 'weasyprint', or use 'Print' and choose 'Print to a file' to generate a PDF."), details)
    return False

  wx.MessageBox(GT("Manual exported to: {}").format(dest),
      GT("Debreate Manual"), style=wx.ICON_INFORMATION)

  return True


## Shows the manual in a dialog with 'Print' & 'Save as PDF' buttons.
#
#  @param parent
#    <b><i>wx.Window</i></b> parent window.
#  @param html_file
#    \b \e string : Path to the manual HTML file to display.
#  @param size
#    <b><i>wx.Size</i></b> initial dialog size.
def ShowManualDialog(parent, html_file, size=wx.Size(900, 640)):
  manual_dialog = wx.Dialog(parent, title=GT("Debreate Manual"), size=size,
      style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER)

  # NOTE: the webview must be created with its parent and loaded URL
  # in a single step, and added to a sizer so it is visible
  if wx.html2 is not None:
    webview = wx.html2.WebView.New(manual_dialog, wx.ID_ANY,
        "file://{}".format(html_file))

  else:
    # Fallback for wxPython < 4.1 (no wx.html2): plain HTML window
    webview = wx.html.HtmlWindow(manual_dialog, wx.ID_ANY)
    webview.SetPage("file://{}".format(html_file))

  btn_print = wx.Button(manual_dialog, wx.ID_ANY, GT("Print"))
  btn_pdf = wx.Button(manual_dialog, wx.ID_ANY, GT("Save as PDF"))

  btn_print.Bind(wx.EVT_BUTTON, lambda event: printManual(manual_dialog, html_file))
  btn_pdf.Bind(wx.EVT_BUTTON, lambda event: exportManualPdf(manual_dialog, html_file))

  lyt_manual = wx.BoxSizer(wx.VERTICAL)
  lyt_manual.Add(webview, 1, wx.EXPAND|wx.ALL, 8)

  # Standard OK button so the dialog can be closed with mouse/keyboard
  lyt_btns = manual_dialog.CreateStdDialogButtonSizer(wx.OK)

  lyt_actions = wx.BoxSizer(wx.HORIZONTAL)
  lyt_actions.Add(btn_print, 0)
  lyt_actions.Add(btn_pdf, 0, wx.LEFT, 8)
  lyt_actions.AddStretchSpacer()
  lyt_actions.Add(lyt_btns, 0, wx.LEFT, 16)

  lyt_manual.Add(lyt_actions, 0, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM, 8)

  manual_dialog.SetSizer(lyt_manual)
  manual_dialog.ShowModal()
  manual_dialog.Destroy()
