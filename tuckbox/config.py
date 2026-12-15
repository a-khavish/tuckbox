"""Paths and user settings."""

from __future__ import annotations

import json
import os
from pathlib import Path

APP_ID = "io.tuckbox.Tuckbox"

# Built-in types live in kinds.py now; these stay as a convenience for
# code that only needs the stock list.
KINDS = ["text", "emoji", "image", "command", "template"]


def _xdg(var: str, default: str) -> Path:
    return Path(os.environ.get(var) or Path.home() / default)


DATA_DIR = _xdg("XDG_DATA_HOME", ".local/share") / "tuckbox"
CONFIG_DIR = _xdg("XDG_CONFIG_HOME", ".config") / "tuckbox"
CACHE_DIR = _xdg("XDG_CACHE_HOME", ".cache") / "tuckbox"

DB_PATH = DATA_DIR / "snips.db"
SETTINGS_PATH = CONFIG_DIR / "settings.json"

DEFAULTS = {
    # Auto-paste after copying. Off by default: it needs wtype (wlroots
    # compositors) or ydotool (GNOME/KDE, plus /dev/uinput access).
    "auto_paste": False,
    # Delay in ms between hiding the picker and sending the paste keystroke,
    # so focus has returned to the previous window first.
    "paste_delay_ms": 80,
    # Send Ctrl+Shift+V instead of Ctrl+V. Terminals need this.
    "paste_terminal_style": False,
    # Max rows shown in the picker.
    "max_results": 40,
    # Close the picker as soon as something is copied.
    "close_on_select": True,
    # Show a tray icon while the resident process is running, so it is
    # visible that tuckbox is alive. Needs a tray host on the session.
    "show_tray": True,
    # Closing a window hides it to the tray instead of quitting.
    "close_to_tray": True,
    # The global shortcut that opens the picker, in GTK notation.
    # No shortcut by default. Key combinations that are free on one
    # desktop are taken on the next, so the app does not pick one and
    # hope; the user chooses one they know is free on their machine.
    "shortcut": "",
    # What `tuckbox ?key` does in a terminal: "insert" puts the command
    # on the next prompt and waits, "run" executes it straight away.
    "terminal_action": "insert",
    # Extra entry types the user has created.
    "custom_kinds": [],
    # Per-type text icons the user has chosen, keyed by type.
    "kind_icons": {},
    # Per-type uploaded image icons: type -> file name inside type-icons/.
    "kind_icon_files": {},
    # How the library list is ordered: key, created, created_asc, uses, used.
    "sort_order": "key",
    # Show the created date in lists.
    "show_dates": True,
}


def ensure_dirs() -> None:
    for d in (DATA_DIR, CONFIG_DIR, CACHE_DIR):
        d.mkdir(parents=True, exist_ok=True)


def load_settings() -> dict:
    settings = dict(DEFAULTS)
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as fh:
            settings.update(json.load(fh))
    except (OSError, ValueError):
        pass
    return settings


def save_settings(settings: dict) -> None:
    ensure_dirs()
    clean = {k: v for k, v in settings.items() if k in DEFAULTS}
    tmp = SETTINGS_PATH.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(clean, fh, indent=2)
    tmp.replace(SETTINGS_PATH)
