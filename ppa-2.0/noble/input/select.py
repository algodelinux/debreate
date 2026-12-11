
# ******************************************************
# * Copyright © 2016-2023 - Jordan Irwin (AntumDeluge) *
# ******************************************************
# * This software is licensed under the MIT license.   *
# * See: LICENSE.txt for details.                      *
# ******************************************************

## @module input.select

import wx

from wx.adv import OwnerDrawnComboBox

from fields.ifield   import InputField
from input.essential import EssentialField
from libdbr          import strings
from ui.font         import MONOSPACED_MD


## Custom wx.Choice class.
class Choice(wx.Choice, InputField):
  def __init__(self, parent, win_id=wx.ID_ANY, pos=wx.DefaultPosition, size=wx.DefaultSize,
      choices=[], style=0, validator=wx.DefaultValidator, name=wx.ChoiceNameStr,
      defaultValue=0, required=False, outLabel=None):
    wx.Choice.__init__(self, parent, win_id, pos, size, choices, style, validator, name)
    InputField.__init__(self, defaultValue, required, outLabel)

  ## Set available values.
  #
  #  @param items
  #    List of items to be set.
  def Set(self, items):
    cached_value = self.GetStringSelection()
    if not isinstance(items, (tuple, list, dict,)):
      items = (items,)
    wx.Choice.Set(self, items)
    if cached_value:
      self.SetStringSelection(cached_value)


## Choice class that notifies main window to mark the project dirty.
#
#  This is a dummy class to facilitate merging to & from unstable branch.
class ChoiceESS(Choice, EssentialField):
  def __init__(self, parent, win_id=wx.ID_ANY, pos=wx.DefaultPosition, size=wx.DefaultSize,
      choices=[], style=0, validator=wx.DefaultValidator, name=wx.ChoiceNameStr,
      defaultValue=0, required=False, outLabel=None):

    Choice.__init__(self, parent, win_id, pos, size, choices, style, validator, name,
        defaultValue, required, outLabel)
    EssentialField.__init__(self)


## Custom combo box that sets background colors when enabled/disabled.
#
#  This is a workaround for wx versions older than 3.0.
#
#  Notes on processing combo box events (EVT_COMBOBOX)
#  wx 2.8:
#  	wx.combo.OwnerDrawnComboBox
#  		- Keyboard:	 Emits EVT_TEXT
#  		- Drop-down:	Emits EVT_COMBOBOX & 2 EVT_TEXT
#  		- Mouse scroll: Does nothing
#  	wx.ComboBox
#  		- Keyboard:	 Emits EVT_TEXT
#  		- Drop-down:	Emits EVT_COMBOBOX & EVT_TEXT
#  		- Mouse scroll: Emits EVT_COMBOBOX & EVT_TEXT (Note: Doesn't scroll until after drop-down select)
#  wx 3.0:
#  	wx.combo.OwnerDrawnComboBox
#  		- Keyboard:	 Emits EVT_TEXT
#  		- Drop-down:	Emits EVT_COMBOBOX & 2 EVT_TEXT
#  		- Mouse scroll: Emits EVT_COMBOBOX
#  		Other Notes: Mouse scroll emits EVT_KEY_DOWN
#  	wx.ComboBox
#  		- Keyboard:	 Emits EVT_TEXT
#  		- Drop-down:	Emits EVT_COMBOBOX & EVT_TEXT
#  		- Mouse scroll: Emits EVT_COMBOBOX & EVT_TEXT (Note: Doesn't scroll until after drop-down select)
class ComboBox(OwnerDrawnComboBox, InputField):
  def __init__(self, parent, win_id=wx.ID_ANY, value=wx.EmptyString, pos=wx.DefaultPosition,
      size=wx.DefaultSize, choices=[], style=0, validator=wx.DefaultValidator,
      name=wx.ComboBoxNameStr, monospace=False, defaultValue=wx.EmptyString,
      required=False, outLabel=None, auto_complete=False):

    OwnerDrawnComboBox.__init__(self, parent, win_id, value, pos, size, choices, style,
        validator, name)
    InputField.__init__(self, defaultValue, required, outLabel)

    # Redesign: incremental completion — typing letters jumps to the first
    # choice starting with the typed text
    self.auto_complete = auto_complete

    if auto_complete:
      self.__last_value = wx.EmptyString
      self.__deleting = False
      self.Bind(wx.EVT_TEXT, self.OnAutoCompleteText)
      self.Bind(wx.EVT_KEY_DOWN, self.OnAutoCompleteKey)
      self.Bind(wx.EVT_SET_FOCUS, self.OnAutoCompleteFocus)

      # Some wx versions don't forward text events to the combo itself,
      # so also bind the embedded text control directly
      txt_ctrl = self.GetTextCtrl()

      if txt_ctrl:
        txt_ctrl.Bind(wx.EVT_TEXT, self.OnAutoCompleteText)
        txt_ctrl.Bind(wx.EVT_SET_FOCUS, self.OnAutoCompleteFocus)
        txt_ctrl.Bind(wx.EVT_KEY_DOWN, self.OnAutoCompleteKey)

    if wx.MAJOR_VERSION < 3:
      self.clr_disabled = self.GetBackgroundColour()
      self.clr_enabled = self.GetTextCtrl().GetBackgroundColour()

    if monospace:
      self.GetTextCtrl().SetFont(MONOSPACED_MD)
      # FIXME: This doesn't work (use monospace in popup list)
      self.GetPopupControl().GetControl().SetFont(MONOSPACED_MD)

  ## @todo Doxygen
  def Disable(self):
    return self.Enable(False)

  ## @todo Doxygen
  def Enable(self, *args, **kwargs):
    return_value =  OwnerDrawnComboBox.Enable(self, *args, **kwargs)
    if wx.MAJOR_VERSION < 3:
      text_area = self.GetTextCtrl()
      if self.IsEnabled():
        text_area.SetBackgroundColour(self.clr_enabled)
      else:
        text_area.SetBackgroundColour(self.clr_disabled)
    return return_value

  ## Auto-completes typed text with the first matching choice.
  #
  #  The typed prefix is kept and the completed remainder is selected so
  #  typing overwrites it. Uses the guaranteed ItemContainer interface.
  def OnAutoCompleteText(self, event=None):
    try:
      self.__AutoComplete()

    except Exception:
      # Never break text input because completion failed
      pass

    if event:
      event.Skip()

  ## Selects all text when the field gains focus so that typing replaces
  #  any previous value instead of appending to it
  def OnAutoCompleteFocus(self, event=None):
    wx.CallAfter(self.__SelectAllText)

    if event:
      event.Skip()

  ## Selects the whole text (used after focus)
  def __SelectAllText(self):
    try:
      value = self.GetValue()

      if value:
        self.SetTextSelection(0, len(value))

    except Exception:
      pass

  ## Flags deletion keys so completion can be suppressed for them.
  #
  #  The flag is set per keypress and NOT consumed by the text events
  #  (a single keystroke may produce more than one text event).
  def OnAutoCompleteKey(self, event=None):
    if event:
      key = event.GetKeyCode()
      self.__deleting = key in (wx.WXK_BACK, wx.WXK_DELETE)
      event.Skip()

  ## Performs the incremental completion against the current choices
  def __AutoComplete(self):
    value = self.GetValue()

    # A deletion must not re-trigger completion, or the user could never
    # erase characters. Detected via the key that caused the change (the
    # flag is not consumed: one keystroke can fire more than one event).
    is_deletion = self.__deleting

    if is_deletion:
      self.__last_value = value

    else:
      # Deferred as a whole: the combo must finish processing the keystroke
      # before the text is replaced, or the selection is lost
      wx.CallAfter(self.__CompleteNow, value)

  ## Completes and selects the remainder directly on the text control
  def __CompleteNow(self, value):
    try:
      if not value:
        self.__last_value = value
        return

      matched = None

      for index in range(self.GetCount()):
        choice = self.GetString(index)

        if choice == value:
          break

        if choice.lower().startswith(value.lower()):
          matched = choice
          break

      if matched:
        txt_ctrl = self.GetTextCtrl()

        if txt_ctrl:
          # ChangeValue: no events, the combo machinery stays quiet
          txt_ctrl.ChangeValue(matched)
          txt_ctrl.SetSelection(len(value), len(matched))

        else:
          self.SetValue(matched)
          wx.CallAfter(self.SetTextSelection, len(value), len(matched))

        self.__last_value = matched

      else:
        self.__last_value = value

    except Exception:
      # Never break text input because completion failed
      pass

  ## Override inherited method for compatibility with older wx versions.
  #
  #  @param items
  #    \b \e String or \b \e list of string items.
  def Set(self, items):
    # Text control is cleared when options are changed
    cached_value = self.GetValue()
    if not isinstance(items, (tuple, list, dict)):
      items = (items,)
    if wx.MAJOR_VERSION > 2:
      OwnerDrawnComboBox.Set(self, items)
    else:
      self.Clear()

      for I in items:
        self.Append(I)
    if not strings.isEmpty(cached_value):
      self.SetValue(cached_value)


## ComboBox class that notifies main window to mark the project dirty.
#
#  This is a dummy class to facilitate merging to & from unstable branch.
class ComboBoxESS(ComboBox, EssentialField):
  def __init__(self, parent, win_id=wx.ID_ANY, value=wx.EmptyString, pos=wx.DefaultPosition,
      size=wx.DefaultSize, choices=[], style=0, validator=wx.DefaultValidator,
      name=wx.ComboBoxNameStr, monospace=False, defaultValue=wx.EmptyString,
      required=False, outLabel=None, auto_complete=False):

    ComboBox.__init__(self, parent, win_id, value, pos, size, choices, style, validator,
        name, monospace, defaultValue, required, outLabel, auto_complete)
    EssentialField.__init__(self)
