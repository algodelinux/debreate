
# ******************************************************
# * Copyright © 2017-2023 - Jordan Irwin (AntumDeluge) *
# ******************************************************
# * This software is licensed under the MIT license.   *
# * See: LICENSE.txt for details.                      *
# ******************************************************

## @module ui.menu

import os

import wx

import dbr.config
import dbr.theme

from dbr.config        import ConfCode
from dbr.config        import GetDefaultConfigValue
from dbr.image         import GetBitmap
from dbr.language      import GT
from globals.bitmaps   import ICON_CLOCK
from globals.bitmaps   import ICON_GLOBE
from globals.bitmaps   import ICON_LOGO
from globals.paths     import getBitmapsDir
from libdbr            import config
from libdbr            import paths
from libdbr.logger     import Logger
from libdebreate.ident import menuid
from libdebreate.ident import refid
from startup           import tests


logger = Logger(__name__)


## Maps menu icon names to Papirus action icons (SVG) in 'bitmaps/menu/16'.
#
#  Source: https://github.com/PapirusDevelopmentTeam/papirus-icon-theme
#  License: GPLv3 (see bitmaps/menu/16/LICENSE-icons.txt)
PAPYRUS_ICONS = {
  "add": "list-add",
  "clear": "edit-clear",
  "exit": "window-close",
  "folder-home": "go-home",
  "folder-open": "folder-open",
  "help": "help",
  "refresh": "view-refresh",
  "rename": "document-save-as",
  "save": "document-save",
  "zoom": "edit-find",
  "globe": "web-browser",
  "help-browser": "help-browser",
  "theme": "preferences-desktop-color",
  "language": "preferences-desktop-locale",
  }

## Retrieves a bitmap from the app's bitmaps dir, scaled to menu icon
#  size (16x16 pixels).
#
#  Attempts to use a Papirus SVG icon (rendered via wx.svg) first,
#  falling back to the original PNG bitmaps.
#
#  @param name
#    Base filename of the image (without extension).
#  @param cat
#    Sub-directory to search for images (e.g. 'button').
#  @param size
#    Image size (denotes subfolder to search).
#  @param fallback
#    \b \e wx.Bitmap : Fallback bitmap if no SVG icon can be rendered.
#  @return
#    \b \e wx.Bitmap : 16x16 bitmap for a menu item.
def GetMenuIcon(name, cat=None, size=32, fallback=None):
  # Try a Papirus SVG icon first
  papirus = PAPYRUS_ICONS.get(name)

  if papirus:
    svg_path = paths.join(getBitmapsDir(), "menu", "16", "{}.svg".format(papirus))

    if os.path.isfile(svg_path):
      try:
        from wx.svg import SVGFile

        svg = SVGFile.CreateFromFile(svg_path)
        bmp = svg.ConvertToBitmap(16, 16)

        if bmp.IsOk():
          return bmp

      except ImportError:
        logger.debug("wx.svg not available, using PNG icon instead: {}".format(name))

      except Exception:
        logger.debug("Failed to render SVG icon: {}".format(svg_path))

    # Try a Papirus PNG icon (works without wx.svg)
    png_path = paths.join(getBitmapsDir(), "menu", "16", "{}.png".format(papirus))

    if os.path.isfile(png_path):
      bmp = GetBitmap(papirus, 16, "menu")

      if bmp.IsOk():
        img = bmp.ConvertToImage()

        if img.GetWidth() != 16 or img.GetHeight() != 16:
          img = img.Scale(16, 16, wx.IMAGE_QUALITY_HIGH)

        return wx.Bitmap(img)

    # XPM fallback (plain text, always supported)
    xpm_path = paths.join(getBitmapsDir(), "menu", "16", "{}.xpm".format(papirus))

    if os.path.isfile(xpm_path):
      xpm_bmp = wx.Bitmap(xpm_path)

      if xpm_bmp.IsOk():
        return xpm_bmp

  if fallback is not None:
    return fallback

  bmp = GetBitmap(name, size, cat)

  img = bmp.ConvertToImage()

  if img.GetWidth() != 16 or img.GetHeight() != 16:
    img = img.Scale(16, 16, wx.IMAGE_QUALITY_HIGH)

  return wx.Bitmap(img)

## Forces GTK to always show menu bar mnemonics (the underlined letter).
#
#  Desktops like GNOME hide the underlines until the Alt key is held
#  down (the 'gtk-auto-mnemonics' setting). This disables that behavior
#  so shortcuts like Alt+F (File) are visible at all times.
#
#  Does nothing on non-GTK systems or if GTK is unavailable.
def ShowMenuMnemonics(parent=None):
  # NOTE: wx.PlatformInfo entries look like ('wxGTK', 'gtk3', 'unicode'),
  #       so test case-insensitively for 'gtk' instead of '__WXGTK__'.
  if "gtk" not in "".join(wx.PlatformInfo).lower():
    return

  # Preferred method: PyGObject (python3-gi), which is normally available
  # on GTK-based desktops and handles the property types properly.
  try:
    import gi

    gi.require_version("Gtk", "3.0")

    from gi.repository import Gtk

    settings = Gtk.Settings.get_default()

    if settings:
      settings.set_property("gtk-auto-mnemonics", False)
      settings.set_property("gtk-enable-mnemonics", True)
      logger.debug("menu mnemonics: gtk-auto-mnemonics is now {}".format(
          settings.get_property("gtk-auto-mnemonics")))

      return

  except Exception as e:
    logger.debug("PyGObject not available ({}), trying ctypes".format(e))

  # Fallback method: raw ctypes calls into GTK/GLib.
  try:
    import ctypes

    gtk = None

    for lib_name in ("libgtk-3.so.0", "libgtk-3.so"):
      try:
        gtk = ctypes.CDLL(lib_name)
        break

      except OSError:
        continue

    if gtk is None:
      logger.debug("GTK library not found, cannot show mnemonics")

      return

    glib = ctypes.CDLL("libgobject-2.0.so.0")

    gtk.gtk_settings_get_default.restype = ctypes.c_void_p
    settings = gtk.gtk_settings_get_default()

    if settings:
      # GNOME hides the underlined shortcuts until Alt is pressed
      glib.g_object_set(ctypes.c_void_p(settings), b"gtk-auto-mnemonics", 0, None)
      # Make sure mnemonics are enabled at all
      glib.g_object_set(ctypes.c_void_p(settings), b"gtk-enable-mnemonics", 1, None)
      logger.debug("Menu mnemonics set to always visible (ctypes)")

  except Exception as e:
    logger.debug("Could not force menu mnemonics visibility: {}".format(e))

  # NOTE: GtkWindow caches the 'gtk-auto-mnemonics' value when the
  #       window is created (which happens before this function is
  #       called) and does not update its 'mnemonics-visible' state
  #       when the setting changes afterwards. The existing window
  #       must be forced to show the mnemonics explicitly.
  if parent is None:
    return

  try:
    import ctypes

    handle = parent.GetHandle()

    if not handle:
      logger.debug("menu mnemonics: window not realized yet")

      return

    gtk_lib = None

    for lib_name in ("libgtk-3.so.0", "libgtk-3.so"):
      try:
        gtk_lib = ctypes.CDLL(lib_name)
        break

      except OSError:
        continue

    if gtk_lib is None:
      return

    gtk_lib.gtk_window_set_mnemonics_visible(ctypes.c_void_p(handle), 1)
    logger.debug("menu mnemonics: window forced to show mnemonics")

  except Exception as e:
    logger.debug("Could not force window mnemonics: {}".format(e))


## A menu bar that stores an ID along with a menu.
class MenuBar(wx.MenuBar):
  ## Constructor
  #
  #  @param parent
  #    <b><i>wx.Window</i></b> parent window of the menu bar. If not None, automatically sets itself
  #    as parent's menu bar.
  #  @param style
  #    Menu bar style represented by an <b><i>integer</i></b> value.
  def __init__(self, parent=None, style=0):
    wx.MenuBar.__init__(self, style)
    self.id_list = []
    if isinstance(parent, wx.Frame):
      parent.SetMenuBar(self)

  ## Append a menu to the end of menu bar
  #
  #  @param menu
  #    <b><i>wx.Menu</i></b> instance to be appended to the menu bar
  #  @param title
  #    Label to be displayed in the menu bar
  #  @param menuId
  #    Unique <b><i>integer</i></b> identifier to store for menu
  def Append(self, menu, title, menuId):
    self.id_list.append(menuId)
    return wx.MenuBar.Append(self, menu, title)

  ## Finds a wx.Menu by ID
  #
  #  @param menuId
  #    Menu <b><i>integer</i></b> identifier to search for in menu bar
  #  @return
  #    The <b><i>wx.Menu</i></b> with using identifier
  def GetMenuById(self, menuId):
    m_index = self.id_list.index(menuId)
    return self.GetMenu(m_index)

  ## Insert a menu to a specified position in the menu bar
  #
  #  @param index
  #    Position index to insert menu
  #  @param menu
  #    <b><i>wx.Menu</i></b> instance to be inserted into the menu bar
  #  @param title
  #    Label to be displayed in the menu bar
  #  @param menuId
  #    Unique <b><i>integer</i></b> identifier to store for menu
  def Insert(self, index, menu, title, menuId):
    self.id_list.insert(index, menuId)
    return wx.MenuBar.Insert(self, index, menu, title)


## Creates the main menu bar.
#
#  @param parent
#    Main wx.Frame window
#  @return
#    New MenuBar instance
def createMenuBar(parent):
  # Show the underlined menu shortcuts without holding Alt (GNOME)
  ShowMenuMnemonics(parent)

  testing = tests.isActive("alpha") or logger.debugging()

  menubar = MenuBar(parent)

  menu_file = wx.Menu()

  menubar.Append(menu_file, "&{}".format(GT("File")), menuid.FILE)
  # This menu is filled from ui.wizard.Wizard.SetPages
  menubar.Append(wx.Menu(), "&{}".format(GT("Page")), menuid.PAGE)

  # *** File Menu *** #

  mitems_file = [
    (menuid.NEW, "{}\tCtrl+N".format(GT("New project")), GT("Start a new project"), GetMenuIcon("add", "button"),),
    (menuid.OPEN, "{}\tCtrl+O".format(GT("Open")), GT("Open a previously saved project"), GetMenuIcon("folder-open"),),
    (menuid.SAVE, "{}\tCtrl+S".format(GT("Save")), GT("Save current project"), GetMenuIcon("save", "button"),),
    (menuid.SAVEAS, "{}\tCtrl+Shift+S".format(GT("Save as")), GT("Save current project with a new filename"), GetMenuIcon("rename", "button"),),
    None,
    (menuid.QBUILD, "{}\tF9".format(GT("Quick Build")), GT("Build a package from an existing build tree"), ICON_CLOCK,),
    None,
    (menuid.DEBBUILD, "{}\tCtrl+B".format(GT("Build")),
        GT("Build a Debian source package from an existing binary package"), GetMenuIcon("save", "button"),),
    None,
    (menuid.SRCIMPORT, "{}\tCtrl+I".format(GT("Import source")),
        GT("Import a Debian source package as a Debreate project"), GetMenuIcon("folder-open"),),
    None,
    (menuid.EXIT, "{}\tCtrl+Q".format(GT("Quit")), GT("Exit Debreate"), GetMenuIcon("exit", "button"),),
    ]

  if testing:
    mitems_file.append((menuid.ALIEN, GT("Convert packages"),
        GT("Convert between package types"), GetMenuIcon("refresh", "button")))

  # Adding all menus to menu bar

  mitems = (
    mitems_file,
    )

  for menu_list in mitems:
    for mitem in menu_list:
      if not mitem:
        menu_file.AppendSeparator()

      else:
        itm = wx.MenuItem(menu_file, mitem[0], mitem[1], mitem[2])
        if len(mitem) > 3:
          itm.SetBitmap(mitem[3])

        menu_file.Append(itm)

  # ----- Options Menu
  parent.menu_opt = wx.Menu()

  # Show/Hide tooltips
  parent.opt_tooltips = wx.MenuItem(parent.menu_opt, menuid.TOOLTIPS, GT("Show tooltips"),
      GT("Show or hide tooltips"), kind=wx.ITEM_CHECK)

  # A bug with wx 2.8 does not allow tooltips to be toggled off
  if wx.MAJOR_VERSION > 2:
    parent.menu_opt.Append(parent.opt_tooltips)

  if parent.menu_opt.FindItemById(menuid.TOOLTIPS):
    show_tooltips = config.get("user").getBool("tooltips", dbr.config.getDefault("tooltips"))
    if show_tooltips != ConfCode.KEY_NO_EXIST:
      parent.opt_tooltips.Check(show_tooltips)

    else:
      parent.opt_tooltips.Check(GetDefaultConfigValue("tooltips"))

  # Project directory (.dbp files)
  parent.opt_projectdir = wx.MenuItem(parent.menu_opt, menuid.PROJECTDIR,
      GT("Set project directory"), GT("Choose where project files are stored"))
  parent.opt_projectdir.SetBitmap(GetMenuIcon("folder-home"))

  parent.menu_opt.Append(parent.opt_projectdir)

  # *** Color palette *** #

  menu_palette = wx.Menu()
  current_palette = dbr.theme.getPaletteFromConfig()
  parent.palette_items = []

  for palette_name, palette_def in dbr.theme.PALETTES.items():
    palette_item = menu_palette.AppendRadioItem(wx.ID_ANY, GT(palette_def["label"]))
    parent.palette_items.append((palette_name, palette_item))
    palette_item.Check(palette_name == current_palette)
    parent.Bind(wx.EVT_MENU, parent.OnChangePalette, id=palette_item.GetId())

  itm_theme = parent.menu_opt.AppendSubMenu(menu_palette, GT("Theme"))
  itm_theme.SetBitmap(GetMenuIcon("theme"))

  # *** Language selector *** #

  from dbr.language import getAvailableLocales
  from dbr.language import getConfiguredLanguage
  from dbr.language import getLanguageLabel

  menu_language = wx.Menu()
  current_language = getConfiguredLanguage()  # "system" or empty = system default

  parent.language_items = []

  # First item: follow the system locale
  item_system = menu_language.AppendRadioItem(wx.ID_ANY, GT("System default"))
  parent.language_items.append(("system", item_system))
  item_system.Check(current_language in ("", "system"))
  parent.Bind(wx.EVT_MENU, parent.OnChangeLanguage, id=item_system.GetId())

  # Second item: force English (the native language, no translation files)
  item_en = menu_language.AppendRadioItem(wx.ID_ANY, getLanguageLabel("en"))
  parent.language_items.append(("en", item_en))
  item_en.Check(current_language == "en")
  parent.Bind(wx.EVT_MENU, parent.OnChangeLanguage, id=item_en.GetId())

  for l_code in getAvailableLocales():
    item_lang = menu_language.AppendRadioItem(wx.ID_ANY, getLanguageLabel(l_code))
    parent.language_items.append((l_code, item_lang))
    item_lang.Check(current_language == l_code)
    parent.Bind(wx.EVT_MENU, parent.OnChangeLanguage, id=item_lang.GetId())

  itm_language = parent.menu_opt.AppendSubMenu(menu_language, GT("Language"))
  itm_language.SetBitmap(GetMenuIcon("language"))

  # *** Option Menu: open logs directory *** #

  if paths.getExecutable("xdg-open"):
    mitm_logs_open = wx.MenuItem(parent.menu_opt, menuid.OPENLOGS, GT("Open logs directory"))
    mitm_logs_open.SetBitmap(GetMenuIcon("folder"))
    parent.menu_opt.Append(mitm_logs_open)

    parent.Bind(wx.EVT_MENU, parent.OnLogDirOpen, id=menuid.OPENLOGS)

  # *** app cache *** #

  menu_cache = wx.Menu()

  mitm_ccache = wx.MenuItem(menu_cache, menuid.CCACHE, GT("Clear local cache"))
  mitm_ccache.SetBitmap(GetMenuIcon("clear", "button"))
  opt_distname_cache = wx.MenuItem(menu_cache, menuid.DIST, GT("Update dist names cache"),
      GT("Creates/Updates list of distribution names for changelog page"))
  opt_distname_cache.SetBitmap(GetMenuIcon("refresh", "button"))
  if testing:
    cache_lint_tags = wx.MenuItem(menu_cache, menuid.LINTTAGS, GT("Cache lintian tags"),
        GT("Downloads list of available tags recognized by lintian"))
    cache_lint_tags.SetBitmap(GetMenuIcon("zoom", "button"))

  menu_cache.Append(mitm_ccache)
  menu_cache.AppendSeparator()
  menu_cache.Append(opt_distname_cache)
  if testing:
    menu_cache.Append(cache_lint_tags)
  itm_cache = parent.menu_opt.AppendSubMenu(menu_cache, GT("Cache"))
  itm_cache.SetBitmap(GetMenuIcon("clear"))

  # ----- Help Menu
  menu_help = wx.Menu()

  # ----- Version update
  mitm_update = wx.MenuItem(menu_help, menuid.UPDATE, GT("Check for update"),
      GT("Check if a new version is available for download"))
  mitm_update.SetBitmap(GetMenuIcon("globe", fallback=ICON_GLOBE))

  menu_help.Append(mitm_update)
  menu_help.AppendSeparator()

  # Menu with links to the Debian Policy Manual webpages
  parent.menu_policy = wx.Menu()

  policy_links = (
    (refid.DPM, GT("Debian Policy Manual"),
        "https://www.debian.org/doc/debian-policy",),
    (refid.DPMCtrl, GT("Control files"),
        "https://www.debian.org/doc/debian-policy/ch-controlfields.html",),
    (refid.DPMLog, GT("Changelog"),
        "https://www.debian.org/doc/debian-policy/ch-source.html#s-dpkgchangelog",),
    (refid.LINT_TAGS, GT("Lintian Tags Explanation"),
        "https://lintian.debian.org/tags-all.html",),
    (refid.LINT_OVERRIDE, GT("Overriding Lintian Tags"),
        "https://lintian.debian.org/manual/section-2.4.html",),
    (refid.LAUNCHERS, GT("Launchers / Desktop entries"),
        "https://www.freedesktop.org/wiki/Specifications/desktop-entry-spec/",),
    # Unofficial links
    None,
    (refid.DEBSRC, GT("Building debs from Source"),
        "http://www.quietearth.us/articles/2006/08/16/Building-deb-package-from-source",), # This is here only temporarily for reference
    (refid.MAN, GT("Writing manual pages"),
        "https://liw.fi/manpages/",),
    )

  for LINK in policy_links:
    if not LINK:
      parent.menu_policy.AppendSeparator()

    elif len(LINK) > 2:
      link_id = LINK[0]
      label = LINK[1]
      url = LINK[2]

      if len(LINK) > 3:
        icon = LINK[3]

      else:
        icon = ICON_GLOBE

      mitm = wx.MenuItem(parent.menu_policy, link_id, label, url)
      mitm.SetBitmap(icon)
      parent.menu_policy.Append(mitm)

      parent.Bind(wx.EVT_MENU, parent.OpenPolicyManual, id=link_id)

  mitm_manual = wx.MenuItem(menu_help, wx.ID_HELP, "{}\tF1".format(GT("Manual")), GT("Open a usage document"))
  mitm_manual.SetBitmap(GetMenuIcon("help-browser", fallback=GetMenuIcon("help", "button")))
  mitm_about = wx.MenuItem(menu_help, wx.ID_ABOUT, GT("About"), GT("About Debreate"))
  mitm_about.SetBitmap(ICON_LOGO)

  menu_help.Append(-1, GT("Reference"), parent.menu_policy)
  menu_help.AppendSeparator()
  menu_help.Append(mitm_manual)
  menu_help.Append(mitm_about)

  if parent.menu_opt.GetMenuItemCount():
    menubar.Append(parent.menu_opt, "&{}".format(GT("Options")), menuid.OPTIONS)
  menubar.Append(menu_help, "&{}".format(GT("Help")), menuid.HELP)

  # catching menu events

  parent.Bind(wx.EVT_MENU, parent.OnClearCache, id=menuid.CCACHE)
  return menubar
