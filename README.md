# Desk Kitty

A little kitten — or a Rottweiler puppy — that lives on your desktop. It walks along the bottom of
the screen, naps, stretches, chases your cursor, jumps onto windows (Windows), and reacts when you
click, pet (triple-click) or pick it up.

## Download

Grab the latest version from the **[Releases](../../releases/latest)** page:

| Platform | File | Notes |
|---|---|---|
| macOS (Apple Silicon) | `Desk-Kitty-<version>.dmg` | Open it and drag **Desk Kitty** to Applications. The first time, right-click the app → **Open** (it isn't notarized). Lives in the menu bar. |
| Windows 10/11 (64-bit) | `Desk-Kitty-Setup-<version>.exe` | Run the installer. If SmartScreen warns, click **More info → Run anyway**. Optional "start with Windows". |

## Using it

Right-click the pet (or the menu-bar / tray icon):

- **Pet ▸ Kitten / Puppy** — switch any time; your choice is remembered
- **Sounds** — off by default; real cat and dog recordings when on
- **Come here!**, **Nap time**, **Wake up**, **Size**, **Hide / show**
- **About & credits…**

Click it, triple-click to pet it, or drag it around and throw it.

## Run from source

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python desk_kitty.py            # --pet puppy, --sound, --size 120, --debug
```

## Build

- **macOS DMG:** `./build_mac.sh` → `dist/Desk-Kitty-<version>.dmg`
- **Windows installer:** on Windows run `build_windows.bat` (needs Python and [Inno Setup 6](https://jrsoftware.org/isdl.php)) → `dist\Desk-Kitty-Setup-<version>.exe`
- **In the cloud:** the *Build Desk Kitty* GitHub Actions workflow builds both; pushing a `v*` tag attaches the Windows installer to that release.

## Project layout

| Path | What |
|---|---|
| `desk_kitty.py` | the whole app (PySide6) |
| `cat_sheet.png`, `puppy_sheet.png` | sprite sheets (same 8-row layout) |
| `make_puppy_sheet.py` | draws `puppy_sheet.png` from code |
| `sounds/` | trimmed sound clips used by the app + `CREDITS.md` |
| `sounds_src/`, `make_sounds.py` | original recordings and the script that cuts them into clips |
| `desk_kitty.spec`, `packaging/` | PyInstaller spec, icons, Inno Setup script |

## Credits

Pet sounds are real recordings from Wikimedia Commons (public domain, CC0 and CC BY-SA); authors and
licences are listed in [`sounds/CREDITS.md`](sounds/CREDITS.md). Clips made from CC BY-SA recordings are
shared under the same licence. Built with Qt for Python (PySide6, LGPL) and FFmpeg (LGPL).
