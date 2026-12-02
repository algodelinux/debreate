
# ******************************************************
# * Copyright © 2016-2023 - Jordan Irwin (AntumDeluge) *
# ******************************************************
# * This software is licensed under the MIT license.   *
# * See: LICENSE.txt for details.                      *
# ******************************************************

## @module dbr.language

import gettext
import os
import re
import struct

import libdbr.bin

from libdbr        import paths
from libdbr.logger import Logger
from libdebreate   import appinfo


__logger = Logger(__name__)

__domain = appinfo.getName().lower()
## Hidden msgid embedded in compiled `.mo` files to tag the compiler version.
#  `.mo` files lacking this marker are regenerated on the next startup.
__MO_MARKER_ID = "__debreate_mo_v1__"
__translator = None
__native_code = "en_US"
__current_code = ""

## Display names for available languages (used by the language selector).
LANGUAGE_LABELS = {
  "en": "English",
  "es": "Español",
  "fr": "Français",
  "it": "Italiano",
  "ru": "Русский",
  "ar": "العربية",
  }

## Retrieves the display label for a language code.
#
#  @param l_code
#    \b \e str : Language code (e.g. "es").
#  @return
#    \b \e str : Native language name, or the code itself if unknown.
def getLanguageLabel(l_code):
  return LANGUAGE_LABELS.get(l_code, l_code)

## Retrieves the language preference stored in the user's config file.
#
#  Reads the file directly from disk because the config is not registered
#  yet when `setTranslator` is called during startup. The parser accepts
#  both "key=value" and "key = value" formats (the app's config writer
#  uses spaces around the equals sign).
#
#  @return
#    \b \e str : Saved language code (e.g. "es"), "system", or empty
#    string if not set.
def getConfiguredLanguage():
  try:
    conf_root = paths.getUserConfigRoot()
    file_cfg = os.path.join(conf_root, "debreate.conf")
    if not os.path.isfile(file_cfg):
      return ""
    with open(file_cfg, "r", encoding="utf-8") as f:
      for line in f:
        line = line.strip()
        if "=" not in line or line.startswith("#") or line.startswith("["):
          continue
        key, value = line.split("=", 1)
        if key.strip() == "language":
          return value.strip()
  except Exception:
    pass
  return ""

## Retrieves a list of language codes that have translations available.
#
#  @param locale_dir
#    \b \e str : Root locale directory. If None, uses the app's locale dir.
#  @return
#    \b \e list : Sorted list of language codes.
def getAvailableLocales(locale_dir=None):
  if not locale_dir:
    locale_dir = appinfo.getLocaleDir()
  locales = []
  try:
    for entry in os.listdir(locale_dir):
      lang_dir = os.path.join(locale_dir, entry)
      if not os.path.isdir(lang_dir):
        continue
      po_path = os.path.join(lang_dir, "{}.po".format(__domain))
      mo_path = os.path.join(lang_dir, "LC_MESSAGES", "{}.mo".format(__domain))
      if os.path.isfile(po_path) or os.path.isfile(mo_path):
        locales.append(entry)
  except Exception:
    pass
  return sorted(locales)

## Stores locale code.
def __cacheLocale():
  global __current_code
  # set to 'None' to fallback to let gettext try to parse locale if user lookup fails
  __current_code = None
  # check for a language preference saved from the language selector
  # ("system" or empty = follow the system locale)
  l_pref = getConfiguredLanguage()
  if l_pref and l_pref != "system":
    if l_pref == "en":
      __current_code = __native_code
      return
    if l_pref in getAvailableLocales():
      __current_code = l_pref
      return
    __logger.debug("saved language '{}' has no translations, using system locale".format(l_pref))
  cmd_locale = paths.getExecutable("locale")
  if cmd_locale:
    # try to parse current user's locale
    err, msg = libdbr.bin.execute(cmd_locale)
    if err == 0:
      for li in msg.split("\n"):
        if len(li) > 5 and li.startswith("LANG="):
          __current_code = li[5:].split(".")[0]
          return
  __logger.debug("defaulting to system locale")

## Retrieves the current locale code.
def getLocale():
  if __current_code == "":
    __cacheLocale()
  return __current_code

## Formats translatable strings.
#
#  @param str_value
#    \b \e str : String to be translated.
#  @fixme
#    Use `str` function as default translator.
def GT(str_value):
  if not __translator:
    return str_value
  translated = __translator(str_value)
  # Never hand an EMPTY string to the interface: an untranslated entry
  # (empty msgstr) would otherwise blank out widget labels and crash
  # widgets that require a non-empty title (e.g. menu bar titles).
  # Fall back to the original text instead.
  if translated:
    return translated
  return str_value


## Retrieves the path of gettext locale translations.
#
#  @deprecated
#    Use `libdebreate.appinfo.getLocaleDir`.
def GetLocaleDir():
  __logger.deprecated(GetLocaleDir, alt=appinfo.getLocaleDir)

  return appinfo.getLocaleDir()


## Parses a gettext `.po` file into a dict.
#
#  @param po_path
#    \b \e str : Path to `.po` file.
#  @return
#    \b \e dict : Mapping of msgid to msgstr.
def parsePO(po_path):
  _PO_ENTRY = re.compile(r'msgid\s+((?:"(?:[^"\\]|\\.)*"\s*)+)\nmsgstr\s+((?:"(?:[^"\\]|\\.)*"\s*)*)')
  def _unescape(s):
    return re.sub(r'\\(.)', lambda c: {"n": "\n", "t": "\t"}.get(c.group(1), c.group(1)), s)
  catalog = {}
  with open(po_path, "r", encoding="utf-8") as f:
    text = f.read()
  for m in _PO_ENTRY.finditer(text):
    msgid = _unescape("".join(re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(1))))
    msgstr = _unescape("".join(re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(2))))
    catalog[msgid] = msgstr
  return catalog


## Compiles a gettext `.po` file to binary `.mo` format (pure Python, no msgfmt needed).
#
#  @param catalog
#    \b \e dict : Mapping of msgid to msgstr (as returned by `parsePO`).
#  @param mo_path
#    \b \e str : Destination `.mo` file path.
def compileMO(catalog, mo_path):
  # Like msgfmt, omit entries with an EMPTY msgstr: they are untranslated
  # and gettext must fall back to the original English text. Including
  # them would make gettext return an empty string, which crashes
  # widgets that require a non-empty label (e.g. "File" menu title).
  # The msgid "" header is always kept (it carries the charset info).
  items = sorted((k.encode("utf-8"), v.encode("utf-8")) for k, v in catalog.items()
      if k == "" or v)
  # Version marker: lets `compileLocales` detect & regenerate `.mo` files
  # built by an older compiler (e.g. one that included empty entries).
  items.append((__MO_MARKER_ID.encode("utf-8"), b"1"))
  count = len(items)
  keystart = 7 * 4 + 16 * count
  valstart = keystart + sum(len(k) + 1 for k, _ in items)
  data = struct.pack("<7I", 0x950412de, 0, count, 7 * 4, 7 * 4 + 8 * count, 0, 0)
  kbody, vbody = b"", b""
  for k, v in items:
    data += struct.pack("<2I", len(k), keystart + len(kbody))
    kbody += k + b"\0"
  for k, v in items:
    data += struct.pack("<2I", len(v), valstart + len(vbody))
    vbody += v + b"\0"
  data += kbody + vbody
  mo_dir = os.path.dirname(mo_path)
  if mo_dir and not os.path.isdir(mo_dir):
    os.makedirs(mo_dir, exist_ok=True)
  with open(mo_path, "wb") as f:
    f.write(data)


## Compiles any `debreate.po` files found under locale directory if their
#  binary `.mo` counterparts are missing or out of date.
#
#  Allows translations to work without requiring `msgfmt` on the user's
#  system. Silently skips locales that fail to compile.
#
#  @param locale_dir
#    \b \e str : Root locale directory (contains `<lang>/debreate.po`).
def compileLocales(locale_dir):
  if not locale_dir or not os.path.isdir(locale_dir):
    return
  try:
    for lang in os.listdir(locale_dir):
      po_path = os.path.join(locale_dir, lang, "{}.po".format(__domain))
      mo_path = os.path.join(locale_dir, lang, "LC_MESSAGES", "{}.mo".format(__domain))
      if not os.path.isfile(po_path):
        continue
      try:
        if os.path.isfile(mo_path) and \
            os.path.getmtime(mo_path) >= os.path.getmtime(po_path):
          # Up-to-date by date, but recompile `.mo` files built by an
          # older compiler (no version marker embedded)
          with open(mo_path, "rb") as f:
            if __MO_MARKER_ID.encode("utf-8") in f.read():
              continue
        compileMO(parsePO(po_path), mo_path)
        __logger.debug("compiled locale: {}".format(lang))
      except Exception as e:
        __logger.warn("failed to compile locale '{}': {}".format(lang, e))
  except Exception as e:
    __logger.warn("could not scan locale directory: {}".format(e))


## Sets locale translator.
#
#  @param path
#    Directory to search for gettext locale translations.
def setTranslator(path):
  global __translator
  l_code = getLocale()
  __logger.debug("locale code: {}".format(l_code))
  __logger.debug("locale directory: {}".format(path))
  compileLocales(path)
  if l_code != __native_code:
    try:
      __translator = gettext.translation(__domain, path, [l_code]).gettext
    except FileNotFoundError:
      __logger.warn("translation for locale '{}' unavailable".format(l_code))
