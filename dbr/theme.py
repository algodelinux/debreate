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

## Background/text pairs used for dark mode (from redesign mockup)
DARK_BG = "#1a212b"
DARK_BG_ALT = "#171d26"
DARK_FG = "#e6ebf5"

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


## Injects the theme CSS into the default screen.
def __applyCss(theme):
  global __css_provider
  gtk = __getGtk()
  if not gtk:
    return
  Gtk, Gdk = gtk

  css = __accentCss()
  if theme == "dark":
    css += __darkPaletteCss()

  try:
    if __css_provider is None:
      __css_provider = Gtk.CssProvider()
      screen = Gdk.Screen.get_default()
      if screen is None:
        __logger.warn("no default screen available for theming")
        return
      Gtk.StyleContext.add_provider_for_screen(screen, __css_provider,
          Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    __css_provider.load_from_data(css.encode("utf-8"))
  except Exception as e:
    __logger.warn("could not apply theme CSS: {}".format(e))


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
