# ****************************************************
# * Copyright © 2023 - Jordan Irwin (AntumDeludge)    *
# ****************************************************
# * This software is licensed under the MIT license. *
# * See: LICENSE.txt for details.                    *
# ****************************************************

## UI theming (light/dark/accent) for wxGTK builds.
#
#  Applies the user-selected theme by injecting GTK CSS and toggling
#  the "gtk-application-prefer-dark-theme" setting. On non-GTK builds
#  or when GTK introspection is unavailable the functions are no-ops.
#
#  @module dbr.theme

import wx

from libdbr.logger import Logger


__logger = Logger(__name__)

## Available theme choices
THEMES = (
  "system",
  "light",
  "dark",
  )

## Accent color used for selected/default elements (from redesign mockup)
ACCENT_COLOR = "#4f7cff"

## Page description text color (accent-harmonized blue)
DESC_FG_LIGHT = "#3a63d8"
DESC_FG_DARK = "#8aa7ff"


## Background/text pairs used for dark mode (from redesign mockup)
DARK_BG = "#1a212b"
DARK_BG_ALT = "#171d26"
DARK_FG = "#e6ebf5"

## Background/text pairs used for light mode (from redesign mockup)
LIGHT_WINDOW_BG = "#fbfcfe"
LIGHT_CHROME_BG = "#f2f4f8"
LIGHT_TEXT = "#1c2537"

## Sidebar palette (from redesign mockup)
SIDEBAR_BG_LIGHT = "#eef1f6"
SIDEBAR_BG_DARK = "#171d26"
NAV_FG_LIGHT = "#3d4a63"
NAV_FG_DARK = "#aab4c8"
CONTENT_BG_LIGHT = "#fbfcfe"
CONTENT_BG_DARK = "#12161e"

__css_provider = None


## Checks whether GTK introspection can be used.
def __getGtk():
  if "gtk3" not in wx.PlatformInfo:
    return None
  try:
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, Gtk
    return Gtk, Gdk
  except Exception as e:
    __logger.warn("GTK introspection unavailable, theming disabled: {}".format(e))
    return None


## Builds the accent CSS shared by all themes.
def __accentCss():
  # NOTE: CSS braces would conflict with str.format(), so use direct substitution
  return """
/* Debreate accent theme */
button {
  border-radius: 8px;
  min-height: 28px;
  padding: 3px 10px;
  border: 1px solid @BTN_BORDER@;
  background-image: none;
  box-shadow: none;
  transition: all 150ms ease;
}
button:hover {
  border-color: @ACCENT@;
  background-color: @BTN_HOVER@;
  background-image: none;
  transition: all 150ms ease;
}
button.default {
  background-color: @ACCENT@;
  background-image: none;
  color: #ffffff;
  border-color: shade(@ACCENT@, 0.8);
  text-shadow: none;
}
button.default:hover {
  background-color: shade(@ACCENT@, 1.08);
}
entry {
  border-radius: 8px;
}
treeview.view:selected {
  background-color: @ACCENT@;
  color: #ffffff;
}
textview text selection:focus, textview text selection, entry selection {
  background-color: @ACCENT@;
  color: #ffffff;
}
checkbutton radio, radiobutton radio {
  padding: 2px;
}
""".replace("@ACCENT@", ACCENT_COLOR)


## Builds the dark palette CSS (explicit background/foreground pairs so
#  that text stays readable when the dark GTK variant is active).
def __darkPaletteCss():
  return """
/* Debreate dark palette */
textview, textview text, entry {
  background-color: @BG@;
  color: @FG@;
  caret-color: @FG@;
}
treeview.view {
  background-color: @BGALT@;
  color: @FG@;
}
treeview.view header button {
  background-color: @BG@;
  color: @FG@;
}
notebook header {
  background-color: @BG@;
}
notebook header tabs tab {
  color: @FG@;
}
notebook header tabs tab label {
  color: @FG@;
}
notebook header tabs tab:checked {
  background-color: @BGALT@;
}
label {
  color: @FG@;
}
menubar, menu {
  background-color: @BG@;
  color: @FG@;
}
toolbar {
  background-color: @BG@;
}
scrolledwindow undershoot, scrolledwindow overshoot {
  background: none;
}
""".replace("@BG@", DARK_BG).replace("@BGALT@", DARK_BG_ALT).replace("@FG@", DARK_FG)


## Builds the light palette CSS (explicit background/foreground pairs
#  from the redesign mockup, so that switching back from dark mode does
#  not depend on GTK reverting its own colors).
def __lightPaletteCss():
  return """
/* Debreate light palette */
textview, textview text, entry {
  background-color: @BG@;
  color: @FG@;
  caret-color: @FG@;
}
treeview.view {
  background-color: @BG@;
  color: @FG@;
}
treeview.view header button {
  background-color: @BGALT@;
  color: @FG@;
}
notebook header {
  background-color: @BGALT@;
}
notebook header tabs tab {
  color: @FG@;
}
notebook header tabs tab label {
  color: @FG@;
}
notebook header tabs tab:checked {
  background-color: @BG@;
}
label {
  color: @FG@;
}
menubar, menu {
  background-color: @BGALT@;
  color: @FG@;
}
toolbar {
  background-color: @BGALT@;
}
""".replace("@BG@", LIGHT_WINDOW_BG).replace("@BGALT@", LIGHT_CHROME_BG).replace("@FG@", LIGHT_TEXT)


## Injects the theme CSS into the default screen.
#
#  A NEW CssProvider is created and swapped on every call: GTK3 does
#  not reliably restyle widgets when an existing provider's content is
#  reloaded, but add/remove of providers always invalidates styles.
def __applyCss(theme):
  global __css_provider
  gtk = __getGtk()
  if not gtk:
    return
  Gtk, Gdk = gtk

  css = __accentCss()
  if theme == "dark":
    css += __darkPaletteCss()
  elif theme == "light":
    css += __lightPaletteCss()

  # Per-theme button chrome colors
  if theme == "dark":
    btn_border = "alpha(#ffffff, 0.16)"
    btn_hover = "alpha(#ffffff, 0.07)"
  else:
    btn_border = "alpha(#1c2537, 0.15)"
    btn_hover = "alpha(#4f7cff, 0.10)"

  css = css.replace("@BTN_BORDER@", btn_border).replace("@BTN_HOVER@", btn_hover)

  try:
    screen = Gdk.Screen.get_default()
    if screen is None:
      __logger.warn("no default screen available for theming")
      return

    # Remove the previous provider (if any) so the style is invalidated
    if __css_provider is not None:
      try:
        Gtk.StyleContext.remove_provider_for_screen(screen, __css_provider)
      except Exception:
        pass
      __css_provider = None

    __css_provider = Gtk.CssProvider()
    __css_provider.load_from_data(css.encode("utf-8"))
    Gtk.StyleContext.add_provider_for_screen(screen, __css_provider,
        Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
  except Exception as e:
    __logger.warn("could not apply theme CSS: {}".format(e))


## Refreshes all widgets of all toplevel windows so that runtime theme
#  switches restyle texts painted before the change.
def __refreshAllWidgets():
  def refreshWidgets(widget):
    widget.Refresh()
    for child in widget.GetChildren():
      refreshWidgets(child)

  try:
    app = wx.GetApp()
    if not app:
      return
    for window in wx.GetTopLevelWindows():
      refreshWidgets(window)
  except Exception as e:
    __logger.debug("could not refresh widgets: {}".format(e))


## Applies a UI theme by name.
#
#  @param theme
#    \b \e string : One of dbr.theme.THEMES ("system", "light", "dark").
def applyTheme(theme):
  if theme not in THEMES:
    __logger.warn("unknown theme '{}', falling back to 'system'".format(theme))
    theme = "system"

  __logger.debug("applying theme: {}".format(theme))

  __applyCss(theme)

  gtk = __getGtk()
  if not gtk:
    return
  Gtk, Gdk = gtk

  # Toggle GTK dark variant (only when the user explicitly chooses)
  if theme in ("light", "dark"):
    try:
      Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme",
          theme == "dark")
    except Exception as e:
      __logger.warn("could not set dark theme preference: {}".format(e))

  __refreshAllWidgets()


## Checks whether the current settings resolve to a dark appearance.
#
#  Used by UI components (e.g. the wizard sidebar) to pick their
#  palette at construction time.
#
#  @return
#    \b \e bool
def isDarkTheme():
  theme = getThemeFromConfig()
  dark = theme == "dark"
  if theme == "system":
    # Follow the desktop theme: treat 'dark' GTK themes as dark mode
    gtk = __getGtk()
    if gtk:
      try:
        theme_name = gtk[0].Settings.get_default().get_property("gtk-theme-name") or ""
        dark = "dark" in theme_name.lower()
      except Exception:
        pass
  return dark


## Retrieves the theme to apply from user configuration.
#
#  @return
#    \b \e string : Theme name (validated).
def getThemeFromConfig():
  import libdbr.config
  import dbr.config
  theme = libdbr.config.get("user").getValue("theme", dbr.config.getDefault("theme"))
  if theme not in THEMES:
    theme = "system"
  return theme
