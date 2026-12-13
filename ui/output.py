
# ******************************************************
# * Copyright © 2016-2023 - Jordan Irwin (AntumDeluge) *
# ******************************************************
# * This software is licensed under the MIT license.   *
# * See: LICENSE.txt for details.                      *
# ******************************************************

## @module ui.output

import sys

import wx

from input.text import TextAreaPanel


## A generic display area that captures \e stdout & \e stderr
class OutputLog(TextAreaPanel):
  def __init__(self, parent):
    TextAreaPanel.__init__(self, parent, style=wx.TE_READONLY)
    self.stdout = sys.stdout
    self.stderr = sys.stderr

  ## Adds test to the display area
  def write(self, string):
    self.MainCtrl.AppendText(string)

  ## @todo Doxygen
  def ToggleOutput(self, event=None):
    if sys.stdout == self:
      sys.stdout = self.stdout
      sys.stderr = self.stderr
    else:
      sys.stdout = self
      sys.stderr = self

## Colors of the terminal-like log panels.
CLR_LOG_BG = "#1e1f22"
CLR_LOG_DEFAULT = "#9aa0aa"
CLR_LOG_OK = "#7ec97e"
CLR_LOG_ERROR = "#e06c75"
CLR_LOG_WARN = "#e5a54a"


## A read-only, terminal-like log panel.
#
#  Dark background with light text; every appended line is colored by
#  content: green for success messages, red for errors, orange for
#  warnings and gray for the rest. Used by the source/PPA pages.
class TerminalLog(wx.TextCtrl):
  ## Constructor
  #
  #  @param style
  #    \b \e int : Extra window style (multiline & read-only are forced).
  def __init__(self, parent, win_id=wx.ID_ANY, value=wx.EmptyString,
      pos=wx.DefaultPosition, size=wx.DefaultSize, style=0):
    wx.TextCtrl.__init__(self, parent, win_id, value, pos, size,
        style|wx.TE_MULTILINE|wx.TE_READONLY)

    self.SetBackgroundColour(wx.Colour(CLR_LOG_BG))
    self.SetDefaultStyle(wx.TextAttr(wx.Colour(CLR_LOG_DEFAULT)))

  ## Chooses the color of a log line by its content.
  def ColourFor(self, line):
    stripped = line.strip()

    if not stripped:
      return wx.Colour(CLR_LOG_DEFAULT)

    if stripped.startswith(("\u26a0", "Warning", "warning")):
      return wx.Colour(CLR_LOG_WARN)

    if "failed" in stripped or "Failed" in stripped or "error" in stripped or "Error" in stripped:
      return wx.Colour(CLR_LOG_ERROR)

    for marker in ("Signed", "accepted", "generated", "created", "uploaded", "\u2713"):
      if marker in stripped:
        return wx.Colour(CLR_LOG_OK)

    return wx.Colour(CLR_LOG_DEFAULT)

  ## Appends text, coloring each line by content.
  def AppendText(self, text):
    if not text:
      return

    lines = text.split("\n")

    # A trailing newline only closes the last line: it must not add an
    # extra blank line to the log
    if lines and lines[-1] == "":
      lines.pop()

    for line in lines:
      self.SetDefaultStyle(wx.TextAttr(self.ColourFor(line)))
      wx.TextCtrl.AppendText(self, line + "\n")

  ## Replaces the content with the given text, coloring each line.
  def SetValue(self, text):
    wx.TextCtrl.SetValue(self, "")
    self.AppendText(text or "")

  ## OutputLog-compatible write method.
  def write(self, text):
    self.AppendText(text or "")
