# Icon Mixer

Cherry-pick icons across multiple icon themes and build your own freedesktop
icon theme from the result.

Every icon theme on Linux is all-or-nothing: you might like one theme's folders,
another's application icons, and a third's action icons — but switching themes is
a single global choice. Icon Mixer lets you import as many themes as you like,
browse them side by side, pick your favourite rendition of each icon, and export
a real icon theme containing your choices.

Built with PySide6 (Qt Widgets). KDE Plasma is the primary target, but the output
is a plain freedesktop icon theme, so it works on GNOME, Xfce and anything else
that follows the spec.

## Running

```bash
uv run icon-mixer
```

On first launch it loads your currently active icon theme plus a handful of
others it finds installed. Use **Themes…** to add more.

## How it works

**Browse.** The centre pane lists every icon name across all loaded themes —
around 27 000 with a typical set. Search filters as you type, the category list
narrows by context (Applications, Places, Actions, …), and you can switch
between a grid and a list view at any preview size. What you see is a live
preview of the theme you are building: icons your theme would not contain are
drawn faded, so the grid doubles as a catalogue of what is available to pick.

**Pick.** The right-hand panel shows the highlighted icon as rendered by *every*
theme that provides it, alongside what your base theme currently gives you.
Click a tile to choose it; `Backspace` reverts to the base. You can also assign
an arbitrary PNG or SVG with **Use a file…**.

**Assign whole categories.** Right-click a category in the left dock, or open
**Categories…** (`Ctrl+K`), to take *all* of its icons from one theme — Kora as
your base but every Status icon from Breeze, say. This is stored as a rule, not
as thousands of picks: one line in the project file covers 1,078 icons, it keeps
up when the source theme is updated, and individual picks still override it.
Rule-supplied icons are marked with a dashed border in the grid, individual
picks with a solid one.

**Borrow across names.** Themes disagree about naming — Kora calls it
`switchuser`, Breeze only ships `system-switch-user` — so the icon you want
often exists, just under a different name. **Another icon…** opens a search
across every name in your library; pick the theme rendition you want and it is
exported under the *target* name, at every size that theme provides. Search is
separator-insensitive throughout, so typing `switchuser` finds
`system-switch-user` in the main browser too.

**Export.** Two modes:

- **Overlay** (default) writes only the icons you picked and sets
  `Inherits=<base theme>` — a few kilobytes, generated instantly, with
  everything you did not pick falling through to the base theme.
- **Self-contained** copies in every icon from the base theme and its entire
  inheritance chain. Larger (65 MB and ~2 s with Breeze as the base) but it
  keeps working if the source themes are removed, and it can be shared.

Either way the output is normalised into one canonical layout
(`<context>/<size>/<name>.<ext>` and `<context>/scalable/<name>.svg`), which is
what lets icons taken from themes with incompatible directory conventions
coexist. Icons are **copied**, never symlinked, and every size and scale a theme
provides for a picked icon comes along so it stays sharp at 16 px and 128 px
alike.

**Apply.** Themes are written to `~/.local/share/icons/<name>/`. The **Apply**
button then activates the theme — `plasma-apply-icontheme` on KDE, `gsettings`
on GNOME/Cinnamon/MATE, `xfconf-query` on Xfce. The exact command is always
shown before it runs, and nothing touches your desktop until you click it.

## Importing themes

- **Installed** — anything under `~/.icons`, `~/.local/share/icons` and
  `$XDG_DATA_DIRS/icons`.
- **Folder** — point at an unpacked theme anywhere; a wrapper directory around
  the real theme is handled.
- **Archive** — `.tar.gz`, `.tar.xz`, `.tar.bz2`, `.tar`, `.zip`, extracted into
  `~/.local/share/icon-mixer/imported/`. Path traversal, absolute paths and
  symlinks that escape the extraction directory are rejected.
- **Loose files** — individual PNG/SVG files, collected into a "Custom Icons"
  theme that behaves like any other source.

Themes are indexed with `os.scandir` and cached under
`~/.cache/icon-mixer/index/`, keyed by directory mtimes, so a theme is only
re-scanned after it changes.

## Safety

Icon Mixer only writes inside your own icon directories — never
`/usr/share/icons`, never straight into `$HOME`. Generated themes carry an
`X-IconMixer-Generated=true` marker in their `index.theme`, and it refuses to
overwrite any directory that lacks it, so a theme you installed by other means
can never be clobbered. Exports are staged in a `.building` directory and
swapped into place at the end, so a cancelled or failed export leaves nothing
half-written where the desktop could pick it up.

## Projects

A mix is saved as JSON in `~/.local/share/icon-mixer/projects/`. Only your
picks and category rules are stored — an icon you have not chosen falls through
to the base theme — so project files stay tiny regardless of how large the
themes are. A pick records the theme it came from, optionally a context, and
optionally the source icon name when the artwork was borrowed from a
differently named icon.

Where an icon comes from is decided in one place
([`core/resolver.py`](src/icon_mixer/core/resolver.py)), highest precedence
first:

1. an individual pick,
2. a category rule for a context the icon actually appears in, in that theme,
3. the base theme and whatever it inherits.

The browser preview and the exporter both go through it, so the grid always
shows what will be written.

## Development

```bash
uv sync --extra dev
uv run pytest
```

The test suite covers the core (index parsing across the three real-world
layouts, symlink aliases, archive traversal rejection, export normalisation,
write-safety refusals) plus widget-level tests that run on Qt's offscreen
platform against synthetic themes, so nothing depends on which themes happen to
be installed.

### Layout

| Path | What lives there |
| --- | --- |
| `src/icon_mixer/core/` | Theme parsing, indexing, import, export, apply — no Qt |
| `src/icon_mixer/ui/` | PySide6 widgets |
| `packaging/` | `.desktop` entry |

## Desktop entry

```bash
cp packaging/icon-mixer.desktop ~/.local/share/applications/
```
