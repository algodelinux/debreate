# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.12.2] - 2027-01-01

### Added

- Release automation now builds source and binary packages for **noble** and **jammy**.

### Changed

- Release artifacts include `~noble` and `~jammy` suffixes instead of a single generic
  Debian binary.

### Fixed

- Generated release notes remove outer Markdown code fences while preserving internal
  code blocks.

## [2.12.1] - 2026-12-29

### Changed

- The About dialog keeps only the **GitHub Project** link; **Homepage**, **GitLab Project**, and
  **SourceForge Project** have been removed.

### Fixed

- The **File** menu now includes **Copy source** and **Upload to PPA**, with icons and working
  navigation to their existing pages.
- Generated Debian changelog trailers remain on a single line, including the complete timestamp.

## [2.12] - 2026-12-29

### Added

- **Build binary** page and quick action: build binary `.deb` packages directly from an
  existing Debian source package (`.dsc`) with `dpkg-source` and `dpkg-buildpackage`, with a
  selectable output directory and overwrite protection.
- Native Windows x64 installer with a WSL Debian backend limited to **Build binary**, including
  path conversion, a WSL configuration script, user documentation, and an installer smoke-test
  workflow. Other Debian functions are not yet migrated to WSL.
- Generic Debian build and PPA upload helpers with isolated `git archive` workspaces and a
  no-publish dry-run mode.

### Fixed

- The shared process runner now drains command output concurrently, preventing builds with
  large logs from deadlocking when the output pipe fills.
- **Build binary** closes the progress dialog before showing errors, keeps it visible during
  long builds, and disables the build button while work is running.
- **Build binary** detects expected destination collisions after extraction instead of after
  compilation, and defaults to a separate `debreate-binary` output directory.
- CI uses a shared `wx` stub for headless unit tests, skips tests that require unavailable
  `dpkg-deb` tools, and uses supported Windows and UCRT64 runners.
- Static analysis fixes correct invalid logger and Launchpad calls, a missing page ID,
  uninitialized values, and archive error handling; optional imports and wxPython stub
  limitations are handled in the pylint/mypy configuration.
- The wxPython 4.1.1 quality job uses setuptools 80.10.2 without build isolation to avoid
  the `copy_file` incompatibility introduced in setuptools 81.

## [2.11-1] - 2026-12-21

### Fixed

- Tolerate wxPython < 4.1 (no `wx.html2` module) so the app starts with
  `python3-wxgtk4.0` 4.0.x; the manual viewer falls back to
  `wx.html.HtmlWindow`.
- The update check no longer shows the raw `URLError` (which can expose
  internal IPs); a generic message is shown and the detail is logged.

## [2.11] - 2026-12-21

### Changed

- Summary page: **Binary package (.deb)** is the main build target and a
  new **Also build source package** checkbox adds the source build for the
  chosen distribution; both targets can be built in one go (no longer
  mutually exclusive).

## [2.10] - 2026-12-17

### Added

- Copy source page gains a **Sign & Upload** panel: after copying, the
  generated `.changes` can be signed with the user's GPG key
  (pre-selected) and uploaded to a PPA with `dput`, without leaving the
  page.

### Fixed

- Copy source strips binary entries from the generated `.changes`
  (Launchpad rejects mixed source/binary uploads).

## [2.9] - 2026-12-16

### Changed

- Copy source and Import source now autoincrement the rebuild revision
  when targeting another distribution: the target version is
  `base~<dist><rev>` where `rev` is the source revision plus one (1 when
  the source carries no number), e.g. `3.24~jammy` -> `3.24~trixie1` and
  `3.22~noble1` -> `3.22~trixie2`. `unstable`/`ubuntu` keep the plain
  base version.

## [2.8] - 2026-12-16

### Fixed

- Invalid escape sequence `\(` in `scripts/update-locale.py` (now uses a
  raw string), removing a `SyntaxWarning` at compile time.
- Bare `except:` clauses replaced with `except Exception:` in 10 files so
  `KeyboardInterrupt` and `SystemExit` are no longer swallowed.
- Resource leaks in tests fixed: `testSourceImport.py` and
  `testUsrLocalEntries.py` now use `with open(...)` context managers.

### Changed

- Welcome page redesigned: logo, bold title, and quick action buttons
  (New Project, Open Project, Help).
- Status bar improved: page field shows a `Page:` prefix, the version
  shows a `v` prefix, and the project field shows only the file name.

## [2.7] - 2026-12-14

### Added

- New 'Copy source' page: copies an existing source package (.dsc) to
  another distribution, rewriting the changelog heading; the version
  base is kept (only the '~distribution' suffix changes, no revision is
  added) and the artifacts land in '<package>_<version>_source' inside
  the projects directory, with a progress dialog.
- Spanish manual: 'Copy source' page walkthrough; the manual now has
  16 sections.
- Help -> Manual dialog: new 'Print' and 'Save as PDF' buttons. Printing
  uses the system print dialog (with a 'Print to a file' PDF option);
  the direct PDF export uses wkhtmltopdf or WeasyPrint when installed.

### Changed

- All five languages (Spanish, French, Italian, Russian, Arabic) are
  now 100% translated and fully synced with the template (863 entries
  per language).

### Fixed

- Tour mode resolves a relative --tour path against the launch
  directory instead of the Debreate projects directory.
- The Doxyfile project number tracks the release version again.

## [2.6] - 2026-12-14

### Added

- The 'Generate Changes File' dialog is prefilled from the source tree's
  debian/changelog (version, distribution and message).
- The version proposed by the dialog follows the selected distribution:
  it adds the '~series' suffix when missing and replaces the suffix of
  already-sealed versions pointing at another series.
- The Version field of debian/control is updated to the new version
  when it differs.

### Changed

- The fields of the 'Generate Changes File' dialog are ordered
  Distribution, Version, Changelog message.
- On the publish pages 'Upload to PPA' comes before 'New PPA...'.
- All action buttons follow the theme accent color instead of a fixed
  success green.
- Generating a .changes file no longer signs or uploads automatically:
  the 'Sign' and 'Upload to PPA' buttons stay in control of each step.
- dch is invoked with '-b' so proposing an older-looking version does
  not abort, and it is skipped when the changelog entry is already
  sealed with the target version.

### Fixed

- Tests expect the rebuild revision digit on the debrebuild version
  suffix and lock the increment chain (e.g. 1.4~noble1 -> 1.4~jammy2).

## [2.0.1] - 2026-12-12

### Added

- The 'Summary' page can build a source package as well: the binary and
  source targets are mutually exclusive and each one shows only its own
  options.
- Every source build on the 'Summary' page also writes a Debreate
  project file (.dbp) with the version sealed for the target
  distribution.
- The last PPA target is remembered in the user configuration and shared
  by the three 'Publish' pages.

### Changed

- 'Build source' always builds from an existing binary package.
- All distribution selectors offer the same distribution set.
- i18n catalogs updated (es fully translated; ar/fr/it/ru pending).

### Fixed

- The 'Summary' page no longer stays blank (wxPython 4 IsShown).
- The 'Upload to PPA' page reads the package information of signed
  .changes files.
- Rebuilding a source package from a binary auto-increments the version
  revision for the target distribution.


## [2.0] - 2026-12-11

### Added

- 'Source & PPA' page: build a source package from the current project,
  sign it and upload it to a Launchpad PPA in three guided steps
  (Build, Sign, Upload).
- 'Import Source Package': turn an existing Debian source package
  (.dsc/.changes) back into a Debreate project.
- Documentation tour mode: 'debreate --tour <file>' visits each stop of a
  JSON tour, takes a screenshot of every page and writes a manifest for the
  course documentation.
- New light and dark themes with a redesigned sidebar grouped in three
  sections: Project, Package and Publish.
- New application logo: a modern redesign of the classic blue disc with
  two red lobes (SVG master and generator included under bitmaps/icon).

### Changed

- Redesigned 'Welcome' and new 'Summary' pages.
- Status bar with three fields (project, page, version).
- i18n catalogs updated (es, fr, it, ru, ar).
- Project maintenance and credits updated (2.0).

## [1.7] - 2026-12-11

### Added

- New 'Welcome' page for first-time users, with quick links to the manual,
  the changelog and the first steps of packaging.
- New 'Summary' page at the end of the binary wizard: overview of the
  package data with per-section completion marks and a visible Quick
  Build button.
- Status bar with three fields: build status, staged files count and
  current distribution.
- `python3-wxgtk-webview4.0` declared in Recommends, used to render the
  manual.

### Fixed

- Latent crash in the system info page on systems without `lsb_release`
  data.

### Changed

- i18n: template and catalogs updated with the new strings.


## [1.3] - 2026-12-09

### Added

- New 'Import Source Package' wizard page: import a Debian source package
  (`.dsc` + tarball + `.changes`) into a Debreate project (`.dbp`),
  reusable from `File -> Open Project`.
- Multi-distribution binary build from the imported project: one `.deb`
  per selected distribution, versioned `~codename` (`unstable`
  unsuffixed).
- Sign & upload to a PPA from the page: per-series `.changes` copies with
  their own `~series` versions, plus per-series `.dsc` and source tarball
  copies (Launchpad refuses the same source version in more than one
  series of the same PPA).
- Missing `debian/copyright` detection on import: a selected copyright
  file is stored in the project and shipped in the rebuilt debs.

### Fixed

- Launchpad 'Mismatch in binaryfulness' rejection of source-only uploads:
  `Architecture` is set to `source` when binaries are stripped from the
  per-series copies.
- dput 'No Files field in upload control file' rejection: rewritten
  Files/Checksums entries keep their continuation space.
- Stale dput `.upload` markers are removed before uploading, so retries
  after a Launchpad rejection are never skipped.

### Changed

- i18n: template and all catalogs updated for the new page; obsolete
  'Save Project' strings removed.

## [1.2.2] - 2026-12-09

### Added

- Changelog page: the Distribution field is now editable; custom
  distribution names are remembered in `debreate.conf` (`dist_list` key)
  and included in the distributions list of Source & PPA.
- Startup: a complete default `debreate.conf` is written on the first run.
- `GetOSDistNames()` merges a static list of Debian/Ubuntu distribution
  names when the dist names cache is unavailable, instead of returning
  only the locally detected names.

### Fixed

- Config parsers no longer reject keys with empty values
  (e.g. `dist_list = `), which logged a false warning on every start.
  (`lib/libdbr/config.py`)


## [1.2.1] - 2026-12-04

### Added

- Source & PPA wizard: one source package per selected distribution
  (Ubuntu series: devel, noble, jammy, focal, bionic; Debian releases:
  unstable, trixie, bookworm, bullseye), with the version sealed per
  distribution (`1.2.1~noble`, ...). Signing signs every build; upload
  sends only Ubuntu series via dput, leaving Debian artifacts in the
  output directory.

### Fixed

- i18n: template regenerated from a fresh extraction of the code
  (664 entries); fixed double-escaped msgids that never matched;
  Spanish at 100% coverage.

## [1.2] - 2026-12-04

### Added

- Publish wizard: building a source package from a binary now also writes
  a reusable Debreate project file (`<package>.dbp`), so the package can
  be reopened and rebuilt later with File -> Open Project.
- New configurable projects directory for the generated project files,
  selectable from **Options → Set project directory** (`projectdir` key
  in `debreate.conf`, default `~/Debreate projects`, created on first
  use). (`dbr/config.py`, `ui/menu.py`, `ui/main.py`,
  `lib/libdebreate/ident.py`)

### Fixed

- i18n: fixed three catalog msgids with double-escaped newlines that
  would never have matched at runtime; completed their translations in
  all languages. Added the new strings of this release to the template
  and all catalogs (es, fr, it, ru, ar).

## [1.1] - 2026-12-03

### Added


- Publish wizard (**Build → Source & PPA**): the Sign step can now create a
  new GPG key (ed25519 by default) when none is found, upload it to
  keyserver.ubuntu.com automatically, and open the Launchpad key confirmation
  page so the user can register the fingerprint in their account.
  (`wizbin/source_ppa.py`)
- Publish wizard: the Upload step can now create a new PPA on Launchpad
  (name, display name, description) through the Launchpad REST API via
  launchpadlib, with the OAuth token cached locally for later runs.
  (`wizbin/source_ppa.py`, `lib/libdebreate/launchpad.py`)
- i18n: regenerated the translation template and all catalogs
  (es, fr, it, ru, ar); obsolete and duplicate entries removed.

### Changed

- debian/control: added `Recommends: gnupg, dput, devscripts,
  python3-launchpadlib` so the publish workflow is fully functional
  out of the box on a standard desktop install.

## [1.0] - 2026-12-03

### Fixed

- Files page: elements now resize when the page is narrowed. Both columns of
  the page's `wx.FlexGridSizer` are growable (1:2 ratio) and the directory
  tree and file list have explicit minimum sizes so they can shrink. Removes
  the obsolete wx 2.8 workaround. (`wizbin/files.py`)
- Progress dialogs no longer resize outside of display boundaries: the target
  width computed in `UpdateSize` is capped to the display client area
  (using `wx.Display`, works on Wayland and multi-monitor setups).
  (`ui/progress.py`)
- Detailed progress dialog now sizes correctly on construction: cached best
  size is invalidated before calling `Fit()`, and the task counter label is
  appended to the sizer as a fallback when the message widget cannot be
  found. (`ui/progress.py`)
- Fixed a startup crash (`IndexError`) when the user configuration file
  contains a malformed `size` or `position` value (fewer than two integers).
  Values are now validated and fall back to the defaults (`800,640` and
  `0,0`). (`dbr/config.py`)
- Removed obsolete bug entries from BUGS.txt: gray highlighting of
  "Other" text area in Menu/Launcher (wx 3.0 only) and Gtk-CRITICAL
  on changelog entries (GTK 2 era). Both verified as not reproducible
  with wx 4.2.1 / GTK 3.

### Added

- UI theming with light/dark modes and a blue accent color injected via
  GTK CSS (rounded buttons, accented default buttons and selections,
  explicit dark and light palettes for text areas, tree, notebook tabs,
  menus and labels). Selectable at runtime from the new
  **Options → Theme** menu ("Follow system", "Light", "Dark") and
  persisted in the user configuration. Applied at startup; runtime
  changes show a restart notice since GTK 3 cannot fully restyle open
  windows. (`dbr/theme.py`, `ui/menu.py`, `ui/main.py`, `dbr/config.py`,
  `init.py`, `lib/libdebreate/ident.py`)
- Directory tree now highlights executable files (red) and symbolic links
  (link color), based on the executable bit, when tree branches are
  populated. This replaces the obsolete MIME-based classification of the
  legacy custom tree and resolves the `application/x-sharedlib` reporting
  issue at its root. (`ui/tree.py`)
- Redesigned wizard layout with a left navigation sidebar: one flat
  button per page, the active page highlighted as an accent pill, the
  Previous/Next arrows moved to the top of the sidebar, and
  theme-aware sidebar/content backgrounds. (`ui/wizard.py`,
  `dbr/theme.py`)

### Changed

- Scripts page: the script selectors (checkbox + radio button per
  script) are now laid out in a 2×2 grid instead of a single wide row,
  keeping the Auto-Link Executables panel visible next to the script
  text area, and fixing the overlap of the dynamically shown
  "Make this script" checkbox with the selected script's radio button.
  (`wizbin/scripts.py`)
- BUGS.txt updated to remove fixed entries.
