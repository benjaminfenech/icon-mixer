# Icon Mixer

Build your own icon theme by picking your favourite icons from the themes you
already have.

Icon themes are all-or-nothing: you might like Kora's folders, Breeze's status
icons and a third theme's app icons, but you can only pick one. Icon Mixer lets
you import as many themes as you like, compare them side by side, choose what
you want, and export a real freedesktop icon theme.

KDE Plasma is the primary target; the output is a standard icon theme, so it
works on GNOME, Xfce and anything else that follows the spec.

## Install

Download `Icon_Mixer-x86_64.AppImage`, make it executable, and run it:

```bash
chmod +x Icon_Mixer-x86_64.AppImage
```

Nothing else to install — Python and all dependencies are inside the AppImage.

To add it to your application menu:

```bash
./Icon_Mixer-x86_64.AppImage --install
```

## Swap a single icon

1. Find the icon in the middle pane — type in the search box, or narrow by
   category on the left. Search ignores separators, so `switchuser` also finds
   `system-switch-user`.
2. Click it. The right panel shows that icon as drawn by every theme you have.
3. Click the version you want.

A solid border in the grid marks icons you have picked. **Clear pick** undoes
one; `Backspace` does the same.

Two extras in that panel:

- **Another icon…** — when themes disagree about naming, borrow a differently
  named icon's artwork. Kora has `switchuser`, Breeze only has
  `system-switch-user`; this takes Breeze's artwork and exports it as
  `switchuser`.
- **Use a file…** — assign any PNG or SVG of your own.

## Swap a whole category

To take every icon of one kind from one theme — Kora as your base, but all
Status icons from Breeze:

- **Right-click a category** in the left panel and choose the theme, or
- open **Categories…** (`Ctrl+K`) to set them all in one table.

The category shows as **Status → Breeze** once a rule is set. Rule-supplied
icons get a dashed border in the grid.

Individual picks always beat a category rule, so you can set a rule for the bulk
and then fix up the handful you disagree with.

## Save, export, apply

**Save** (`Ctrl+S`) stores your mix as a small project file in
`~/.local/share/icon-mixer/projects/`. It records your choices, not the icons
themselves, so it stays tiny — one category rule covering a thousand icons is a
single line. Keep it: re-exporting from it rebuilds the theme exactly.

**Export…** (`Ctrl+E`) writes the actual theme to
`~/.local/share/icons/<name>/`. Choose:

| Mode | What you get |
| --- | --- |
| **Overlay** (default) | Only your picks; everything else inherits from the base theme. A few KB, instant. |
| **Self-contained** | Every icon copied in. ~100 MB and a few seconds, but it survives the source themes being removed and can be shared. |

**Apply** (`Ctrl+Shift+A`) makes it your active icon theme. Icon Mixer shows you
the exact command first and only runs it when you confirm — it never changes
your desktop on its own. You can also tick *Make this the active icon theme*
in the export dialog.

## Importing more themes

**Themes…** (`Ctrl+T`) adds themes from:

- your installed themes (`~/.icons`, `~/.local/share/icons`, `/usr/share/icons`)
- any folder on disk
- an archive — `.tar.gz`, `.tar.xz`, `.tar.bz2`, `.zip`
- individual PNG/SVG files, collected into a "Custom Icons" theme

Order the list to set priority when several themes offer the same icon.

## Good to know

- Icons are **copied**, never symlinked, and every size a theme provides comes
  along, so your theme stays sharp at 16 px and 128 px alike.
- Icon Mixer only writes inside your own icon directories, and refuses to
  overwrite any theme it did not create.
- Symbolic icons can be invisible against the wrong backdrop — use the
  **Preview** control at the bottom to check them on light, dark or
  checkerboard.

---

---

# Development

Everything below is for working on Icon Mixer itself.

## Setup

```bash
uv sync --extra dev
```

```bash
uv run icon-mixer
```

```bash
uv run pytest
```

## Building the AppImage

```bash
./packaging/build-appimage.sh
```

Self-contained: it fetches `uv`, a standalone CPython and `appimagetool` into
`build/` as needed, so no system packages and no pre-installed toolchain are
required. Output lands in `dist/`.

## Layout

| Path | Contents |
| --- | --- |
| `src/icon_mixer/core/` | Theme parsing, indexing, import, export, apply — no Qt |
| `src/icon_mixer/ui/` | PySide6 widgets |
| `packaging/` | AppImage build script, desktop entry, app icon |
| `tests/` | pytest suite |

## Design notes

**Layout is parsed, never assumed.** Themes disagree: Breeze uses `apps/48`,
Kora uses `apps/scalable`, Adwaita uses `48x48/apps`. Directories come from
`index.theme`, with a filesystem-walk fallback for the many themes whose
`Directories=` key is incomplete. Export normalises everything into one
canonical layout (`<context>/<size>/` and `<context>/scalable/`), which is what
lets icons from incompatible themes coexist.

Whether an icon lands in a sized or scalable directory follows the *source
directory's* `Type`, not the file extension — Breeze ships hand-tuned SVGs per
size, and collapsing those into one `scalable/` would lose detail and collide on
filenames.

**One resolver.** Where an icon comes from is decided in
`core/resolver.py`, highest precedence first: an individual pick, then a
category rule for a context the icon actually appears in, then the base theme
and its inheritance chain. The browser preview and the exporter both go through
it, so the grid always shows what will be written.

**Rendering.** The browser lists ~27 000 names, so rendering happens off the GUI
thread into an LRU pixmap cache; the model returns a placeholder and repaints
when a render lands. Theme indexes are cached in `~/.cache/icon-mixer/`, keyed by
directory mtimes.

**Write safety.** Exports are confined to the user's own icon directories,
staged in a `.building` directory and swapped into place at the end, and refuse
to overwrite anything lacking the `X-IconMixer-Generated=true` marker.

## Gotchas

- PySide6 flattens `str`-subclass enums to plain `str` in widget item data, so
  `is` comparisons silently fail after a round trip. Read them back through
  `ui/qtutil.combo_enum()`.
- Connecting a worker signal to a bare closure runs the slot on the *sender's*
  thread. Cross-thread slots must be bound methods of a QObject living in the
  GUI thread — see `ui/export_dialog.py`.
