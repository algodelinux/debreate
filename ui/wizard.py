
# ******************************************************
# * Copyright © 2016-2023 - Jordan Irwin (AntumDeluge) *
# ******************************************************
# * This software is licensed under the MIT license.   *
# * See: LICENSE.txt for details.                      *
# ******************************************************

## The wizard interface
#
#  @module ui.wizard

import os
import traceback

import wx

import ui.app
import ui.page

import dbr.theme

from dbr.event         import ChangePageEvent
from dbr.language      import GT
from globals           import tooltips
from globals.paths     import getBitmapsDir
from globals.system    import mimport
from globals.tooltips  import TT_wiz_next
from globals.tooltips  import TT_wiz_prev
from input.markdown    import MarkdownDialog
from libdbr            import paths
from libdbr.logger     import Logger
from libdebreate.ident import btnid
from libdebreate.ident import chkid
from libdebreate.ident import inputid
from libdebreate.ident import listid
from libdebreate.ident import menuid
from libdebreate.ident import page_ids
from libdebreate.ident import pgid
from libdebreate.ident import selid
from startup           import tests
from ui.button         import CreateButton
from ui.dialog         import ShowDialog
from ui.dialog         import ShowErrorDialog
from ui.helper         import FieldEnabled
from ui.helper         import GetField
from ui.layout         import BoxSizer
from ui.panel          import ScrolledPanel


_logger = Logger(__name__)

## Papirus icons (SVG in 'bitmaps/menu/16') shown next to each page's
## navigation button.
PAGE_ICONS = {
  pgid.GREETING: "dialog-information",
  pgid.CONTROL: "document-properties",
  pgid.DEPENDS: "insert-link",
  pgid.FILES: "folder",
  pgid.SCRIPTS: "application-x-executable",
  pgid.CHANGELOG: "text-x-changelog",
  pgid.COPYRIGHT: "text-x-copying",
  pgid.MENU: "application-x-desktop",
  pgid.SUMMARY: "emblem-default",
  pgid.SOURCE_PPA: "package-x-generic",
  pgid.SOURCE_BINARY: "application-x-executable",
  pgid.SOURCE_RETARGET: "edit-copy",
  pgid.SOURCE_IMPORT: "document-import",
  pgid.SOURCE_UPLOAD: "web-browser",
  }

## Retrieves a 16x16 bitmap for a wizard page.
#
#  Tries the page's Papirus icon in several formats: SVG (rendered with
#  wx.svg), then PNG, then XPM (a plain-text format that wx supports
#  natively, used as fallback when wx.svg is not available).
#
#  @param page_id
#    ID of the page.
#  @param colour
#    \b \e wx.Colour to tint the icon to (recolors every opaque
#    pixel); \b \e None keeps the icon's own colours.
#  @return
#    \b \e wx.Bitmap or \b \e None if no icon could be loaded
#    (the button falls back to text only).
def GetPageIcon(page_id, colour=None):
  icon_name = PAGE_ICONS.get(page_id)

  if not icon_name:
    return None

  icons_dir = paths.join(getBitmapsDir(), "menu", "16")

  bmp = None

  # SVG rendered with wx.svg
  svg_path = paths.join(icons_dir, "{}.svg".format(icon_name))

  if os.path.isfile(svg_path):
    try:
      import wx.svg

      svg_file = getattr(wx.svg, "SVGFile")
      svg = svg_file.CreateFromFile(svg_path)
      svg_bmp = svg.ConvertToBitmap(16, 16)

      if svg_bmp.IsOk():
        bmp = svg_bmp

    except Exception as e:
      _logger.debug("Failed to render page icon {}: {}".format(svg_path, e))

  # PNG fallback
  if not bmp:
    png_path = paths.join(icons_dir, "{}.png".format(icon_name))

    if os.path.isfile(png_path):
      png_bmp = wx.Bitmap(png_path)

      if png_bmp.IsOk():
        img = png_bmp.ConvertToImage()

        if img.GetWidth() != 16 or img.GetHeight() != 16:
          img = img.Scale(16, 16, wx.IMAGE_QUALITY_HIGH)

        bmp = wx.Bitmap(img)

  # XPM fallback (plain text, always supported)
  if not bmp:
    xpm_path = paths.join(icons_dir, "{}.xpm".format(icon_name))

    if os.path.isfile(xpm_path):
      xpm_bmp = wx.Bitmap(xpm_path)

      if xpm_bmp.IsOk():
        bmp = xpm_bmp

  if not bmp:
    return None

  if colour:
    img = bmp.ConvertToImage()

    if not img.HasAlpha():
      img.InitAlpha()

    for y in range(img.GetHeight()):
      for x in range(img.GetWidth()):
        if img.GetAlpha(x, y):
          img.SetRGB(x, y, colour.Red(), colour.Green(), colour.Blue())

    bmp = wx.Bitmap(img)

  return bmp


## Short descriptions displayed at the top of each wizard page (redesign).
#
#  NOTE: Returned by a function so the text is translated at runtime, after
#  `dbr.language.setTranslator` has been called. A module-level dict would be
#  evaluated at import time, before the translator is ready.
def getPageDescription(page_id):
  descriptions = {
    pgid.GREETING: GT("Welcome page with information about using Debreate."),
    pgid.CONTROL: GT("General package information: name, version, maintainer, architecture and description."),
    pgid.DEPENDS: GT("Runtime dependencies and package relationships (depends, recommends, conflicts)."),
    pgid.FILES: GT("Choose the files to be installed and their target directories."),
    pgid.SCRIPTS: GT("Maintainer scripts run before or after installing and removing the package."),
    pgid.CHANGELOG: GT("The package changelog. Free text is accepted; a valid Debian changelog is generated when building a source package."),
    pgid.COPYRIGHT: GT("Copyright and license text for the package."),
    pgid.MENU: GT("Desktop menu entries and application launchers."),
    pgid.SUMMARY: GT("Summary of the package data and final build. Choose one target, a binary .deb or a source package; only the options of the selected target are shown."),
    pgid.SOURCE_PPA: GT("Build a Debian source package, from an existing binary .deb, and optionally sign and upload it to a PPA. Validated with lintian."),
    pgid.SOURCE_BINARY: GT("Select a Debian source package (.dsc), choose an output directory and build its binary .deb packages with dpkg-buildpackage."),
    pgid.SOURCE_IMPORT: GT("Import an existing Debian source package (.dsc) as a Debreate project, and optionally sign its artifacts and upload them to a PPA."),
    pgid.SOURCE_UPLOAD: GT("Upload the artifacts of an existing source package to a PPA: pick its .changes file, sign it if needed and upload with dput."),
    pgid.SOURCE_RETARGET: GT("Copy an existing source package for another distribution: the changelog heading and version suffix are rewritten (with an autoincremented rebuild revision) and the source is rebuilt into a '<package>_<version>_source' directory inside the projects directory."),
    }
  return descriptions.get(page_id)

## Wizard class for Debreate.
class Wizard(wx.Panel):
  ## Constructor
  #
  #  @param parent
  #    Parent <b><i>wx.Window</i></b> instance
  #  @param pageList
  #    <b><i>List</i></b> of `ui.page.Page` instances to initialize wizard with.
  #  @todo
  #    FIXME: `pageList` param unused?
  def __init__(self, parent, pageList=None):
    # ~ wx.Panel.__init__(self, parent, wx.ID_ANY, pageList)
    wx.Panel.__init__(self, parent, wx.ID_ANY)

    testing = tests.isActive("alpha")

    # List of pages available in the wizard
    self.Pages = []

    self.PagesIds = {}

    # IDs for first & last pages
    self.ID_FIRST = None
    self.ID_LAST = None

    # Wizard title label (kept for API compatibility, not part of the
    # redesigned layout)
    self.txt_title = wx.StaticText(self, label=GT("Title"))
    self.txt_title.Hide()

    # *** Sidebar palette (from the redesign mockup) *** #

    import dbr.theme

    # Apply the palette from the user configuration before reading any
    # colors: at import time of 'dbr.theme' the config may not be ready
    # yet, so the palette is re-applied here, when it is guaranteed
    try:
      dbr.theme.applyPalette(dbr.theme.getPaletteFromConfig())

    except Exception as e:
      _logger.warn("could not apply startup palette: {}".format(e))

    dark = dbr.theme.isDarkTheme()
    self.theme_dark = dark
    self.sidebar_bg = wx.Colour(
      dbr.theme.SIDEBAR_BG_DARK if dark else dbr.theme.SIDEBAR_BG_LIGHT)
    self.nav_fg = wx.Colour(
      dbr.theme.NAV_FG_DARK if dark else dbr.theme.NAV_FG_LIGHT)
    self.nav_accent = wx.Colour(dbr.theme.ACCENT_COLOR)
    self.desc_fg = wx.Colour(
      dbr.theme.DESC_FG_DARK if dark else dbr.theme.DESC_FG_LIGHT)
    self.content_bg = wx.Colour(
      dbr.theme.CONTENT_BG_DARK if dark else dbr.theme.CONTENT_BG_LIGHT)

    # Navigation buttons, keyed by page ID (populated in AddPage)
    self.nav_buttons = {}
    # Group header labels in the sidebar (replaced the separator lines)
    self.nav_headers = []

    # Left navigation sidebar (fixed width from the mockup)
    self.sidebar = wx.Panel(self)
    self.sidebar.SetMinSize(wx.Size(170, -1))
    self.sidebar.SetBackgroundColour(self.sidebar_bg)

    lyt_nav = BoxSizer(wx.VERTICAL)
    self.sidebar.SetSizer(lyt_nav)

    # Redesign: Previous/Next arrows at the top of the sidebar
    self.btn_prev = CreateButton(self.sidebar, btnid.PREV)
    tooltips.register(self.btn_prev, TT_wiz_prev)
    self.btn_next = CreateButton(self.sidebar, btnid.NEXT)
    tooltips.register(self.btn_next, TT_wiz_next)

    lyt_arrows = BoxSizer(wx.HORIZONTAL)
    lyt_arrows.Add(self.btn_prev, 1, wx.EXPAND)
    lyt_arrows.AddSpacer(4)
    lyt_arrows.Add(self.btn_next, 1, wx.EXPAND)

    lyt_nav.Add(lyt_arrows, 0, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP, 6)
    lyt_nav.AddSpacer(8)

    if testing:
      # Help button (kept in the sidebar)
      btn_help = CreateButton(self.sidebar, btnid.HELP)
      tooltips.register(btn_help, GT("Page help"))

    # These widgets are put into a list so that they are not automatically hidden
    self.permanent_children = [
      self.sidebar,
      self.btn_prev,
      self.btn_next,
      self.txt_title,
      ]

    if testing:
      self.permanent_children.insert(0, btn_help)

    # *** Event Handling *** #

    if testing:
      btn_help.Bind(wx.EVT_BUTTON, self.OnHelpButton)

    self.btn_prev.Bind(wx.EVT_BUTTON, self.ChangePage)
    self.btn_next.Bind(wx.EVT_BUTTON, self.ChangePage)

    # *** Layout *** #

    if testing:
      # Help button goes at the bottom of the sidebar
      lyt_nav.Add(btn_help, 0, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP, 6)

    # Horizontal layout: sidebar on the left, pages fill the rest
    lyt_main = BoxSizer(wx.HORIZONTAL)
    lyt_main.Add(self.sidebar, 0, wx.EXPAND)

    self.SetSizer(lyt_main)
    self.SetAutoLayout(True)
    self.Layout()

  ## Adds a group header label to the sidebar navigation.
  #
  #  The header names the pages that follow it, replacing the old
  #  1-pixel separator lines: the grouping is stated, not implied.
  #  The header sits inside a borderless rounded rectangle (a
  #  "chip") painted in a light tint of the theme color over the
  #  sidebar background, so the group carries the palette hue with
  #  clear contrast. Inside the chip, small & bold uppercase text
  #  in the theme's descriptor color with a thin accent bar to its
  #  left. The ACTIVE page pill still keeps the strongest accent.
  def __addNavHeader(self, lyt_nav, label):
    # Breathing room before a new group: extra spacing above each
    # section header makes the groups read as separate blocks. The
    # first group sits right below the arrows, so it gets none.
    if self.nav_headers:
      lyt_nav.AddSpacer(16)

    bg = self.sidebar_bg
    fg = self.nav_fg

    # Chip background: a light tint of the THEME color (accent)
    # over the sidebar background, so the group header carries the
    # palette hue (blue, indigo, mint, vibrant) instead of a gray
    # wash, and keeps clear contrast against the sidebar.
    chip_bg = wx.Colour(
        (bg.Red()*17 + self.nav_accent.Red()*3) // 20,
        (bg.Green()*17 + self.nav_accent.Green()*3) // 20,
        (bg.Blue()*17 + self.nav_accent.Blue()*3) // 20,
        )

    # The chip is a borderless panel that paints its own rounded
    # rectangle: no native border is used, so the look is identical
    # on every platform. The panel background matches the sidebar
    # so the corners outside the rounded rect blend away.
    chip = wx.Panel(self.sidebar, style=wx.BORDER_NONE)
    chip.SetBackgroundColour(bg)
    self.nav_headers.append(chip)

    def paint_chip(event):
      dc = wx.PaintDC(chip)
      w, h = chip.GetClientSize()
      dc.SetPen(wx.TRANSPARENT_PEN)
      dc.SetBrush(wx.Brush(chip_bg))
      dc.DrawRoundedRectangle(0, 0, w, h, 6)

    chip.Bind(wx.EVT_PAINT, paint_chip)

    # Accent bar + uppercase text live INSIDE the chip; destroying
    # the chip destroys them, so only the chip is tracked.
    bar = wx.Panel(chip, size=wx.Size(3, 12))
    bar.SetBackgroundColour(self.nav_accent)

    txt = wx.StaticText(chip, label=label.upper())
    fnt = txt.GetFont()
    fnt.SetPointSize(max(fnt.GetPointSize() - 2, 8))
    fnt.SetWeight(wx.FONTWEIGHT_BOLD)
    txt.SetFont(fnt)
    # Header text in the theme's own descriptor color: strong
    # contrast over the tinted chip, colored (not gray).
    txt.SetForegroundColour(self.desc_fg)

    # Bar and text share one row with inner padding; the chip is
    # indented at the same left margin (16px) as the page buttons
    # below, so everything aligns.
    lyt_header = BoxSizer(wx.HORIZONTAL)
    lyt_header.Add(bar, 0, wx.ALIGN_CENTER_VERTICAL|wx.LEFT, 8)
    lyt_header.AddSpacer(6)
    lyt_header.Add(txt, 0, wx.ALIGN_CENTER_VERTICAL|wx.RIGHT, 8)

    lyt_chip = BoxSizer(wx.VERTICAL)
    lyt_chip.AddSpacer(3)
    lyt_chip.Add(lyt_header, 0, wx.EXPAND)
    lyt_chip.AddSpacer(3)
    chip.SetSizer(lyt_chip)

    lyt_nav.Add(chip, 0, wx.LEFT, 16)
    lyt_nav.AddSpacer(8)

  ## Add a new page to the wizard
  #
  #  @param page
  #    Must either be a `ui.page.Page` instance or the string suffix of the page's module
  def AddPage(self, page):
    err_msg = None
    err_det = None

    if not isinstance(page, ui.page.Page):
      try:
        pagemod = "wizbin.{}".format(page)
        page = mimport(pagemod).Page(self)
      except ImportError:
        err_msg = "module does not exist"
        err_det = traceback.format_exc()

    lyt_main = self.GetSizer()

    # Must already be child
    if not isinstance(page, ui.page.Page):
      err_msg = "not 'ui.page.Page' instance"
    elif page not in self.GetChildren():
      err_msg = "not child of wizard"
    elif page in lyt_main.GetChildWindows():
      err_msg = "page is already added to wizard"

    if err_msg:
      err_msg = "Cannot add page, {}".format(err_msg)
      if err_det:
        ShowErrorDialog(err_msg, err_det)
      else:
        ShowErrorDialog(err_msg)
      return

    main_window = ui.app.getMainWindow()

    lyt_main.Add(page, 1, wx.EXPAND)
    self.Pages.append(page)

    # Add to page menu
    page_menu = main_window.getMenu(menuid.PAGE)

    # The source pages ('Build' & 'Import source') are separated by a
    # single line, with one more below 'Import source'
    # NOTE: normal items, not radio: GTK ignores item bitmaps on
    # radio items, so the icons would not be displayed
    itm_page = wx.MenuItem(page_menu, page.GetId(), page.GetLabel())

    page_icon = GetPageIcon(page.GetId())

    if page_icon:
      itm_page.SetBitmap(page_icon)

    page_menu.Append(itm_page)

    if page.Id in (pgid.SOURCE_BINARY, pgid.SOURCE_IMPORT):
      page_menu.AppendSeparator()

    # Bind menu event to ID
    main_window.Bind(wx.EVT_MENU, main_window.OnMenuChangePage, id=page.Id)

    # Redesign: content canvas color and sidebar navigation button
    page.SetBackgroundColour(self.content_bg)
    self.AddNavButton(page)

    # Redesign: short description shown at the top of the page
    desc_label = getPageDescription(page.GetId())
    if desc_label:
      txt_desc = wx.StaticText(page, label=desc_label)
      txt_desc.Wrap(660)
      # Fallback to nav colors if the theme module is an older version
      desc_fg_dark = getattr(dbr.theme, "DESC_FG_DARK", dbr.theme.NAV_FG_DARK)
      desc_fg_light = getattr(dbr.theme, "DESC_FG_LIGHT", dbr.theme.NAV_FG_LIGHT)
      txt_desc.SetForegroundColour(wx.Colour(
          desc_fg_dark if self.theme_dark else desc_fg_light))
      txt_desc.SetFont(txt_desc.GetFont().MakeBold())

      lyt_desc = BoxSizer(wx.VERTICAL)
      lyt_desc.Add(txt_desc, 0, wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP|wx.BOTTOM, 16)

      page_sizer = page.GetSizer()
      if page_sizer:
        lyt_desc.Add(page_sizer, 1, wx.EXPAND)
        page.SetSizer(lyt_desc, deleteOld=False)

      else:
        page.SetSizer(lyt_desc)

      page.Layout()

    # Panel surfaces: white cards over the content canvas (Option A palette)
    self.ApplyPanelTheme(page)

  ## Applies the panel surface colours to a page
  #
  #  Light mode: every panel becomes a white surface over the content
  #  canvas. Only panels & static text are tinted; native controls keep
  #  the platform look and AccentButtons keep their success colour
  def ApplyPanelTheme(self, page):
    dark_surfaces = dbr.theme.isDarkSurfaces()

    if dark_surfaces:
      panel_bg = wx.Colour(dbr.theme.PANEL_BG_DARK)
      canvas_bg = wx.Colour(dbr.theme.CONTENT_BG_DARK)
      text_fg = wx.Colour("#ffffff")

    else:
      panel_bg = wx.Colour(dbr.theme.PANEL_BG_LIGHT)
      canvas_bg = self.content_bg
      text_fg = None

    def tint(widget, colour):
      if isinstance(widget, (wx.Panel, wx.StaticText)):
        widget.SetBackgroundColour(colour)

        # Native text stays dark on dark surfaces unless forced light
        if dark_surfaces and isinstance(widget, wx.StaticText):
          widget.SetForegroundColour(text_fg)

      elif dark_surfaces and isinstance(widget, (wx.TextCtrl, wx.Choice,
          wx.ComboBox, wx.RadioButton, wx.CheckBox, wx.ListBox)):
        # Input widgets would stay glaring white on dark surfaces
        widget.SetBackgroundColour(colour)
        widget.SetForegroundColour(text_fg)

      for child in widget.GetChildren():
        tint(child, colour)

    # Panels become colored surfaces; other page children keep the canvas
    for child in page.GetChildren():
      tint(child, panel_bg if isinstance(child, wx.Panel) else canvas_bg)

  ## Adds a navigation button for a page to the sidebar
  #
  #  @param page
  #    `ui.page.Page` instance
  def AddNavButton(self, page):
    btn = wx.Button(self.sidebar, label=page.GetLabel(), style=wx.BORDER_NONE|wx.BU_EXACTFIT)

    # Papirus page icon (16x16), tinted to the nav text colour
    page_icon = GetPageIcon(page.GetId(), self.nav_fg)

    if page_icon:
      btn.SetBitmap(page_icon)

    btn.Bind(wx.EVT_BUTTON, lambda event, p=page: self.OnNavButton(p))
    self.nav_buttons[page.GetId()] = btn

    lyt_nav = self.sidebar.GetSizer()

    # Group headers: added before the first button of each group so
    # the vertical order matches the order the pages are added in
    if page.GetId() == pgid.GREETING:
      self.__addNavHeader(lyt_nav, GT("Project"))
    elif page.GetId() == pgid.CONTROL:
      self.__addNavHeader(lyt_nav, GT("Package"))
    elif page.GetId() == pgid.SOURCE_PPA:
      self.__addNavHeader(lyt_nav, GT("Source packages"))

    # Not expanded: the button hugs its label & icon and stays left
    # aligned instead of centering the content over the sidebar width.
    # Same left/right padding (16px) for every nav button; a small
    # spacer below keeps the vertical gap between buttons.
    lyt_nav.Add(btn, 0, wx.ALIGN_LEFT|wx.LEFT|wx.RIGHT, 16)
    lyt_nav.AddSpacer(4)

    # Shrink the sidebar to the widest nav button or group header plus
    # 16px padding on each side, so no label is clipped
    nav_width = 0
    for nav_btn in self.nav_buttons.values():
      nav_width = max(nav_width, nav_btn.GetBestSize().GetWidth())
    for nav_hdr in self.nav_headers:
      nav_width = max(nav_width, nav_hdr.GetBestSize().GetWidth())

    self.sidebar.SetMinSize(wx.Size(nav_width + 32, -1))

    self.StyleNavButtons()
    self.sidebar.Layout()
    # Recalculate the wizard layout so the sidebar width is applied
    self.Layout()

  ## Handles a click on a sidebar navigation button
  def OnNavButton(self, page):
    self.ShowPage(page.GetId())

  ## Restyles the navigation buttons: accent pill for the active page
  def StyleNavButtons(self):
    active_id = None
    for p in self.Pages:
      if p.IsShown():
        active_id = p.GetId()
        break

    for pid, btn in self.nav_buttons.items():
      if pid == active_id:
        btn.SetBackgroundColour(self.nav_accent)
        btn.SetForegroundColour(wx.WHITE)
      else:
        btn.SetBackgroundColour(self.sidebar_bg)
        btn.SetForegroundColour(self.nav_fg)
      btn.Refresh()

  ## Handles displaying a new page when commanded
  def ChangePage(self, event=None):
    event_id = event.GetEventObject().GetId()
    # Get index of currently shown page
    for page in self.Pages:
      if page.IsShown():
        index = self.Pages.index(page)
        break
    if event_id == btnid.PREV:
      if index != 0:
        index -= 1
    elif event_id == btnid.NEXT:
      if index != len(self.Pages) - 1:
        index += 1
    page_id = self.Pages[index].GetId()
    # Show the indexed page
    self.ShowPage(page_id)

  ## Deletes all pages from the wizard
  def ClearPages(self):
    for page in self.Pages:
      self.GetSizer().Remove(page)

    self.Pages = []

    for btn in self.nav_buttons.values():
      btn.Destroy()
    self.nav_buttons = {}

    for hdr in self.nav_headers:
      hdr.Destroy()
    self.nav_headers = []
    self.sidebar.Layout()

    # Re-enable the buttons if they have been disabled
    self.EnableNext()
    self.EnablePrev()

  ## Disables the 'next' page button when displaying the last page
  def DisableNext(self):
    self.EnableNext(False)

  ## Disables 'previous' page button when displaying the first page.
  def DisablePrev(self):
    self.EnablePrev(False)

  ## Enables/Disables 'next' page button dependent on if the last page is displayed.
  #
  #  @param value
  #    Button is enabled <b><i>True</i></b>, disabled otherwise
  def EnableNext(self, value=True):
    if isinstance(value, (bool, int)):
      if value:
        self.btn_next.Enable()
      else:
        self.btn_next.Disable()
    else:
      # FIXME: Should not raise error here???
      raise TypeError("Must be bool or int value")

  ## Enables/Disables 'previous' page button dependent on if the last page is displayed.
  #
  #  @param value
  #    Button is enabled <b><i>True</i></b>, disabled otherwise
  def EnablePrev(self, value=True):
    if isinstance(value, (bool, int)):
      if value:
        self.btn_prev.Enable()
      else:
        self.btn_prev.Disable()
    else:
      # FIXME: Should not raise error here???
      raise TypeError("Must be bool or int value")

  ## Exports pages individually by calling `ui.page.Page.Export`.
  #
  #  Filename output is handled by classes inheriting `ui.page.Page`.
  #
  #  @param pageList
  #    List of `ui.page.Page` instances, or page IDs, to be exported.
  #  @param outDir
  #    Path to target directory.
  def ExportPages(self, pageList, outDir):
    for P in pageList:
      # Support using list of IDs instead of `ui.page.Page` instances
      if not isinstance(P, ui.page.Page):
        P = self.getPage(P)
      P.Export(outDir)

  ## Retrieves all current `ui.page.Page` instances.
  #
  #  @return
  #    <b><i>Tuple</i></b> list of currently available wizard pages.
  def GetAllPages(self):
    return tuple(self.Pages)

  ## Retrieves currently displayed page.
  #
  #  @return
  #    `ui.page.Page` instance.
  def GetCurrentPage(self):
    for page in self.Pages:
      if page.IsShown():
        return page

  ## Retrieve currently displayed page's ID.
  #
  #  @return
  #    <b><i>Integer</i></b> ID of page.
  def GetCurrentPageId(self):
    current_page = self.GetCurrentPage()
    if current_page:
      return current_page.GetId()

  ## Retrieves a page by ID.
  #
  #  @param pageId
  #    <b><i>Integer</i></b> ID of desired page.
  #  @return
  #    `ui.page.Page` instance or <b><i>None</i></b> if ID not found.
  def getPage(self, pageId):
    for P in self.Pages:
      if P.GetId() == pageId:
        return P
    _logger.warn("Page with ID {} has not been constructed".format(pageId))

  ## Alias of `ui.wizard.Wizard.getPage` for backward compatibility.
  #
  #  @deprecated
  #    Use `ui.wizard.Wizard.getPage`.
  def GetPage(self, pageId):
    _logger.deprecated(self.GetPage, alt=self.getPage)

    return self.getPage(pageId)

  ## Retrieves the full list of page IDs.
  #
  #  @return
  #    <b><i>Tuple</i></b> list of all current pages IDs.
  def getPagesIdList(self):
    page_ids = []
    for P in self.Pages:
      page_ids.append(P.GetId())
    return tuple(page_ids)

  ## Alias of `ui.wizard.Wizard.getPagesIdList` for backword compatibility.
  #
  #  @deprecated
  #    Use `ui.wizard.Wizard.getPagesIdList`.
  def GetPagesIdList(self):
    _logger.deprecated(self.GetPagesIdList, alt=self.getPagesIdList)

    return self.getPagesIdList()

  ## Initializes wizard by displaying an initial page.
  #
  #  @param showPage
  #    <b><i>Integer</i></b> index of page to be shown.
  def Initialize(self, showPage=0):
    if self.Pages:
      self.ID_FIRST = self.Pages[0].Id
      self.ID_LAST = self.Pages[-1].Id
    if not showPage:
      self.ShowPage(self.ID_FIRST)
    else:
      self.ShowPage(self.Pages[showPage].Id)
    for PAGE in self.Pages:
      PAGE.InitPage()
    self.Layout()

  ## Uses children `ui.page.Page` instances to set pages.
  #
  #  @return
  #    Value of `ui.wizard.Wizard.SetPages`.
  def InitPages(self):
    pages = []
    for C in self.GetChildren():
      if isinstance(C, ui.page.Page):
        pages.append(C)
    return self.SetPages(pages)

  ## Shows a help dialog for currently displayed page.
  def OnHelpButton(self, event=None):
    label = self.GetCurrentPage().GetLabel()
    page_help = MarkdownDialog(self, title=GT("Help"), readonly=True)
    page_help.SetText(GT("Help information for page \"{}\"".format(label)))
    ShowDialog(page_help)

  ## Removes a page from the wizard & memory.
  #
  #  @param pageId
  #    <b><i>Integer</i></b> ID of the page to be removed.
  def RemovePage(self, pageId):
    page = self.getPage(pageId)
    if page in self.Pages:
      self.Pages.pop(self.Pages.index(page))

    lyt_main = self.GetSizer()
    if page in lyt_main.GetChildWindows():
      lyt_main.Remove(page)
    self.Layout()

    # Remove from page menu
    ui.app.getMainWindow().getMenu(menuid.PAGE).Remove(pageId).Destroy()

  ## Resets the wizard, removing all pages.
  #
  #  @return
  #    Value of `ui.wizard.Wizard.Initialize`.
  def Reset(self):
    for PAGE in reversed(self.Pages):
      self.RemovePage(PAGE.Id)

    return self.Initialize()

  ## Resets each page's fields to default settings.
  #
  #  Calls `ui.page.Page.reset`.
  def ResetPagesInfo(self):
    for page in self.Pages:
      page.reset()

  ## Sets up the wizard for 'binary' mode.
  #
  #  @param startPage
  #    <b><i>Integer</i></b> index of page to be initially displayed.
  def SetModeBin(self, startPage=1):
    self.Reset()

    mods = [
      "greeting",
      "control",
      "depends",
      "files",
      "scripts",
      "changelog",
      "copyright",
      "launchers",
      "summary",
      "source_ppa",
      "source_binary",
      "source_retarget",
      "source_import",
      "source_upload",
      ]

    for M in mods:
      self.AddPage(M)

    self.Initialize(startPage)

  ## Sets up the wizard for 'source' mode
  #
  #  @todo
  #    FIXME: WIP
  def SetModeSrc(self):
    # NOTE: Source package data is collected from the same pages as the
    # binary build, plus the 'Source & PPA' page
    self.SetModeBin()

  ## Organizes `ui.page.Page` instances for displaying as pages in wizard.
  #
  #  @param pages
  #    List of pages owned by wizard to be used.
  #  @deprecated
  def SetPages(self, pages):
    self.ID_FIRST = pages[0].GetId()
    self.ID_LAST = pages[-1].GetId()

    main_window = ui.app.getMainWindow()

    # Make sure all pages are hidden
    children = self.GetChildren()
    for child in children:
      if child not in self.permanent_children:
        child.Hide()

    # Remove any current pages from the wizard
    self.ClearPages()

    if not isinstance(pages, (list, tuple)):
      # FIXME: Should not raise error here???
      raise TypeError("Argument 2 of Wizard.SetPages() must be List or Tuple")

    for PAGE in pages:
      self.Pages.append(PAGE)
      self.PagesIds[PAGE.GetId()] = PAGE.GetName().upper()
      self.GetSizer().Insert(1, PAGE, 1, wx.EXPAND)

      pg_id = PAGE.GetId()

      # Add pages to main menu
      main_window.menu_page.AppendItem(
        wx.MenuItem(main_window.menu_page, pg_id, PAGE.GetLabel(),
        kind=wx.ITEM_RADIO))

      # Bind menu event to ID
      wx.EVT_MENU(main_window, pg_id, main_window.OnMenuChangePage)

    # Initialize functions that can only be called after all pages are constructed
    for PAGE in pages:
      PAGE.InitPage()

    self.ShowPage(self.ID_FIRST)

    self.Layout()

  ## Sets the text displayed in the wizard title bar.
  #
  #  @param title
  #    Text to be displayed.
  def SetTitle(self, title):
    self.txt_title.SetLabel(title)
    self.Layout()

  ## Sets or changes the displayed page.
  #
  #  Posts a 'change page' event to notify the main window.
  #
  #  @param pageId
  #    `libdebreate.ident.pgid` of the page to be displayed.
  def ShowPage(self, pageId):
    for p in self.Pages:
      if p.GetId() != pageId:
        p.Hide()
      else:
        p.Show()
        self.txt_title.SetLabel(p.GetLabel())

    if pageId == self.ID_FIRST:
      self.btn_prev.Enable(False)
    elif not FieldEnabled(self.btn_prev):
      self.btn_prev.Enable(True)
    if pageId == self.ID_LAST:
      self.btn_next.Enable(False)
    elif not FieldEnabled(self.btn_next):
      self.btn_next.Enable(True)

    self.StyleNavButtons()
    self.Layout()
    wx.PostEvent(ui.app.getMainWindow(), ChangePageEvent(0))

## Inherited class for wizard pages
# ~ class WizardPage(ScrolledPanel):
  # ~ ## Constructor
  # ~ #
  # ~ #  @param parent
  # ~ #    Parent <b><i>wx.Window</i></b> instance
  # ~ #  @param pageId
  # ~ #    Identifier to use for page
  # ~ def __init__(self, parent, pageId):
    # ~ ScrolledPanel.__init__(self, parent, pageId)

    # ~ _logger.deprecated(WizardPage, alt=ui.page.Page)

    # ~ # Pages should not be shown until wizard is initialized
    # ~ self.Hide()

    # ~ self.SetName(page_ids[self.GetId()])

    # ~ ## Label to show in title & menu
    # ~ # NOTE: Cannot use 'self.Label' in wx.Python 2.8
    # ~ self.PLabel = wx.EmptyString

    # ~ if not self.PLabel and self.Id in pgid.Labels:
      # ~ self.PLabel = pgid.Labels[self.Id]

    # ~ ## List of IDs that should not be reset
    # ~ self.IgnoreResetIds = []

    # ~ # Is added to prebuild check list
    # ~ self.prebuild_check = True

  # ~ ## Retrieves the page's field's data
  # ~ def Get(self):
    # ~ _logger.warn(GT("Page {} does not override inherited method Get").format(self.GetName()))

  # ~ ## Retrieves the page's label
  # ~ #
  # ~ #  if ui.wizard.WizardPage.Label is not set, returns the ui.wizard.WizardPage.Name attribute
  # ~ def GetLabel(self):
    # ~ if self.PLabel == None:
      # ~ return self.GetName()
    # ~ return self.PLabel

  # ~ ## Sets page's label
  # ~ def SetLabel(self, label):
    # ~ self.PLabel = label

  # ~ ## Retrieves all fields that cannot be left blank for build
  # ~ #
  # ~ #  @param children
  # ~ #    <b><i>List/Tuple</i></b> of the fields to be checked
  # ~ #  @return
  # ~ #    <b><i>Tuple</i></b> list of fields marked as required
  # ~ #  @todo
  # ~ #    FIXME: Should only require page ID
  # ~ def GetRequiredFields(self, children=None):
    # ~ required_fields = []
    # ~ if children == None:
      # ~ children = self.GetChildren()
    # ~ for C in children:
      # ~ for RF in self.GetRequiredFields(C.GetChildren()):
        # ~ required_fields.append(RF)
      # ~ # FIXME: Better way to mark fields as required???
      # ~ try:
        # ~ if C.req:
          # ~ required_fields.append(C)
      # ~ except AttributeError:
        # ~ pass
    # ~ return tuple(required_fields)

  # ~ ## Reads & parses page data from a formatted text file
  # ~ #
  # ~ #  @param filename
  # ~ #    File path to open
  # ~ def ImportFromFile(self, filename):
    # ~ _logger.warn(GT("Page {} does not override inherited method ImportFromFile").format(self.GetName()))

  # ~ ## This method can be used to access page members that are only available
  # ~ #  after the wizard has been completely initialized
  # ~ #
  # ~ #  @todo
  # ~ #    FIXME: Rename to 'OnWizardInit'???
  # ~ def InitPage(self):
    # ~ _logger.debug(GT("Page {} does not override inherited method InitPage").format(self.GetName()))
    # ~ return False

  # ~ ## Checks the page's fields for exporting
  # ~ #
  # ~ #  @return
  # ~ #    <b><i>False</i></b> if page cannot be exported
  # ~ def IsOkay(self):
    # ~ _logger.warn(GT("Page {} does not override inherited method IsOkay").format(self.GetName()))
    # ~ return False

  # ~ ## Resets page's fields to default settings
  # ~ #
  # ~ #  Set the ui.wizard.WizardPage.IgnoreResetIds attribute for any field
  # ~ #  that should not be reset
  # ~ def Reset(self):
    # ~ field_ids = (
      # ~ chkid,
      # ~ inputid,
      # ~ listid,
      # ~ selid,
      # ~ )

    # ~ for IDTYPE in field_ids:
      # ~ idlist = IDTYPE.IdList
      # ~ for ID in idlist:
        # ~ if ID not in self.IgnoreResetIds:
          # ~ field = GetField(self, ID)
          # ~ if isinstance(field, wx.Window):
            # ~ field.Reset()
