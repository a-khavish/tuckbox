"""Setting the global hotkey.

No Wayland client can grab a key for itself, so there are three routes and
the app tries them in order of how little the user has to do:

  1. GlobalShortcuts portal   GNOME 48+ and KDE Plasma 6. The app asks, the
                              desktop shows a confirmation, and the key is
                              bound. Nothing to edit.
  2. GNOME gsettings          Writes a custom media-key binding directly.
                              Works on GNOME installs without the portal.
  3. Compositor config        Hyprland, Sway, Niri and friends read only
                              their own config, so we offer to append the
                              line and show it either way.

Accelerators are held in GTK's notation ("<Alt>F1") and converted on the
way out, because every one of the three wants a different spelling.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from . import integration

PORTAL_BUS = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
PORTAL_IFACE = "org.freedesktop.portal.GlobalShortcuts"
REQUEST_IFACE = "org.freedesktop.portal.Request"

SHORTCUT_ID = "open-picker"
# Deliberately empty: nothing is bound until the user picks something.
DEFAULT_ACCEL = ""

GNOME_SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"
GNOME_CUSTOM = (
    "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding"
)
GNOME_PATH = (
    "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/tuckbox/"
)

_MOD_ORDER = ["Control", "Alt", "Shift", "Super"]
_GTK_MOD = re.compile(r"<([A-Za-z]+)>")
_FUNCTION_KEY = re.compile(r"^F([1-9]|1[0-9]|2[0-4])$")

# Keys that are safe to bind on their own, because they are not part of
# ordinary typing.
# Multi-letter key names GTK actually produces.
_KEY_WORDS = {
    "space", "tab", "return", "enter", "escape", "backspace", "delete",
    "home", "end", "page_up", "page_down", "up", "down", "left", "right",
    "insert", "menu", "print", "pause", "comma", "period", "slash",
    "semicolon", "apostrophe", "bracketleft", "bracketright", "backslash",
    "grave", "minus", "equal", "plus", "asterisk",
}

_STANDALONE = {
    "Print", "Pause", "Menu", "Scroll_Lock", "Insert",
    "XF86Tools", "XF86Launch1", "XF86HomePage", "XF86Search",
}


# ------------------------------------------------------------ accelerators


def parse_accel(accel: str) -> tuple[list[str], str] | None:
    """Split a GTK accelerator into (modifiers, key), or None if unusable."""
    if not accel:
        return None
    mods = [m.capitalize() for m in _GTK_MOD.findall(accel)]
    key = _GTK_MOD.sub("", accel).strip()
    if not key:
        return None

    normalised = []
    for mod in mods:
        if mod in ("Primary", "Ctrl", "Control"):
            normalised.append("Control")
        elif mod in ("Alt", "Mod1"):
            normalised.append("Alt")
        elif mod == "Shift":
            normalised.append("Shift")
        elif mod in ("Super", "Meta", "Mod4"):
            normalised.append("Super")
    ordered = [m for m in _MOD_ORDER if m in normalised]

    # Without a modifier the shortcut would fire while the user is simply
    # typing, so only keys that are not part of typing may stand alone.
    if not ordered and not (_FUNCTION_KEY.match(key) or key in _STANDALONE):
        return None
    # A single character with modifiers is fine. Anything longer has to be
    # a key name GTK actually produces, not an arbitrary word.
    if len(key) > 1:
        known = (
            _FUNCTION_KEY.match(key)
            or key in _STANDALONE
            or key.lower() in _KEY_WORDS
        )
        if not known:
            return None
    return ordered, key


def pretty(accel: str) -> str:
    """How the accelerator is shown to the user."""
    parsed = parse_accel(accel)
    if parsed is None:
        return "None set"
    mods, key = parsed
    names = {"Control": "Ctrl", "Alt": "Alt", "Shift": "Shift", "Super": "Super"}
    shown = key.upper() if len(key) == 1 else key.replace("_", " ").title()
    return " + ".join([names[m] for m in mods] + [shown])


def to_portal(accel: str) -> str:
    """Portal trigger syntax, e.g. CTRL+SHIFT+a."""
    parsed = parse_accel(accel)
    if parsed is None:
        return ""
    mods, key = parsed
    names = {"Control": "CTRL", "Alt": "ALT", "Shift": "SHIFT", "Super": "LOGO"}
    return "+".join([names[m] for m in mods] + [key])


def to_hyprland(accel: str) -> str:
    parsed = parse_accel(accel)
    if parsed is None:
        return ""
    mods, key = parsed
    names = {"Control": "CTRL", "Alt": "ALT", "Shift": "SHIFT", "Super": "SUPER"}
    return f"{' '.join(names[m] for m in mods) or 'NONE'}, {key}"


def to_sway(accel: str) -> str:
    parsed = parse_accel(accel)
    if parsed is None:
        return ""
    mods, key = parsed
    names = {"Control": "Ctrl", "Alt": "Alt", "Shift": "Shift", "Super": "Mod4"}
    return "+".join([names[m] for m in mods] + [key])


def compositor_line(accel: str) -> str | None:
    """The exact config line for a wlroots compositor, if that's what's running."""
    name = integration.compositor()
    command = integration.launcher_command("pick")
    if name == "hyprland":
        return f"bind = {to_hyprland(accel)}, exec, {command}"
    if name == "sway":
        return f"bindsym {to_sway(accel)} exec {command}"
    if name == "niri":
        parsed = parse_accel(accel)
        if parsed is None:
            return None
        mods, key = parsed
        combo = "+".join(mods + [key])
        args = '" "'.join(command.split())
        return f'    {combo} {{ spawn "{args}"; }}'
    if name == "river":
        parsed = parse_accel(accel)
        if parsed is None:
            return None
        mods, key = parsed
        names = {"Control": "Control", "Alt": "Alt", "Shift": "Shift",
                 "Super": "Super"}
        combo = "+".join(names[m] for m in mods) or "None"
        return f"riverctl map normal {combo} {key} spawn '{command}'"
    return None


COMPOSITOR_CONFIGS = {
    "hyprland": "~/.config/hypr/hyprland.conf",
    "sway": "~/.config/sway/config",
    "niri": "~/.config/niri/config.kdl",
    "river": "~/.config/river/init",
}


def compositor_config_path() -> Path | None:
    name = integration.compositor()
    if name is None:
        return None
    return Path(COMPOSITOR_CONFIGS[name]).expanduser()


def append_to_compositor_config(accel: str) -> tuple[bool, str]:
    """Append (or replace) our bind line in the compositor's config."""
    line = compositor_line(accel)
    path = compositor_config_path()
    if line is None or path is None:
        return False, "No supported compositor config found."
    if not path.is_file():
        return False, f"{path} does not exist."

    marker = "# tuckbox picker"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return False, str(exc)

    kept = [ln for ln in text.splitlines() if marker not in ln]
    kept.append(f"{line}    {marker}")
    try:
        backup = path.with_suffix(path.suffix + ".tuckbox-bak")
        if not backup.exists():
            backup.write_text(text, encoding="utf-8")
        path.write_text("\n".join(kept) + "\n", encoding="utf-8")
    except OSError as exc:
        return False, str(exc)
    return True, f"Added the bind to {path} (backup at {backup.name})."


# ------------------------------------------------------------------ GNOME


def is_gnome() -> bool:
    desktop = (os.environ.get("XDG_CURRENT_DESKTOP") or "").lower()
    return "gnome" in desktop


def _gsettings(*args: str) -> tuple[bool, str]:
    if not shutil.which("gsettings"):
        return False, "gsettings is not installed"
    try:
        res = subprocess.run(["gsettings", *args], capture_output=True, timeout=8)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if res.returncode != 0:
        return False, res.stderr.decode(errors="replace").strip()
    return True, res.stdout.decode(errors="replace").strip()


def gnome_bind(accel: str) -> tuple[bool, str]:
    """Write a GNOME custom keybinding for the picker."""
    ok, current = _gsettings("get", GNOME_SCHEMA, "custom-keybindings")
    if not ok:
        return False, current

    paths = re.findall(r"'([^']+)'", current)
    if GNOME_PATH not in paths:
        paths.append(GNOME_PATH)
    joined = "[" + ", ".join(f"'{p}'" for p in paths) + "]"

    steps = [
        ("set", GNOME_SCHEMA, "custom-keybindings", joined),
        ("set", f"{GNOME_CUSTOM}:{GNOME_PATH}", "name", "Tuckbox picker"),
        ("set", f"{GNOME_CUSTOM}:{GNOME_PATH}", "command",
         integration.launcher_command("pick")),
        ("set", f"{GNOME_CUSTOM}:{GNOME_PATH}", "binding", accel),
    ]
    for step in steps:
        ok, message = _gsettings(*step)
        if not ok:
            return False, message
    return True, "Bound through GNOME keyboard settings."


def gnome_unbind() -> None:
    ok, current = _gsettings("get", GNOME_SCHEMA, "custom-keybindings")
    if not ok:
        return
    paths = [p for p in re.findall(r"'([^']+)'", current) if p != GNOME_PATH]
    joined = "[" + ", ".join(f"'{p}'" for p in paths) + "]" if paths else "[]"
    _gsettings("set", GNOME_SCHEMA, "custom-keybindings", joined)


# ----------------------------------------------------------------- portal


def portal_available() -> bool:
    """Does this session offer the GlobalShortcuts portal?"""
    try:
        from gi.repository import Gio, GLib
    except (ImportError, ValueError):
        return False
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        reply = bus.call_sync(
            PORTAL_BUS, PORTAL_PATH, "org.freedesktop.DBus.Properties", "Get",
            GLib.Variant("(ss)", (PORTAL_IFACE, "version")),
            GLib.VariantType("(v)"), Gio.DBusCallFlags.NONE, 2500, None,
        )
        return int(reply.unpack()[0]) >= 1
    except Exception:  # noqa: BLE001 - absent portal raises in several ways
        return False


class PortalShortcuts:
    """A GlobalShortcuts session that stays alive for the app's lifetime."""

    def __init__(self, on_activated: Callable[[str], None]):
        self.on_activated = on_activated
        self.bus = None
        self.session: str | None = None
        self.last_error: str | None = None
        self._token = 0

    def _next_token(self) -> str:
        self._token += 1
        return f"tuckbox{os.getpid()}_{self._token}"

    def _request_path(self, token: str) -> str:
        unique = self.bus.get_unique_name().lstrip(":").replace(".", "_")
        return f"{PORTAL_PATH}/request/{unique}/{token}"

    def start(self) -> bool:
        from gi.repository import Gio, GLib

        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error as exc:
            self.last_error = exc.message
            return False

        self.bus.signal_subscribe(
            PORTAL_BUS, PORTAL_IFACE, "Activated", PORTAL_PATH, None,
            Gio.DBusSignalFlags.NONE, self._on_activated_signal,
        )

        token = self._next_token()
        session_token = f"{token}_session"
        try:
            self.bus.call_sync(
                PORTAL_BUS, PORTAL_PATH, PORTAL_IFACE, "CreateSession",
                GLib.Variant("(a{sv})", ({
                    "handle_token": GLib.Variant("s", token),
                    "session_handle_token": GLib.Variant("s", session_token),
                },)),
                GLib.VariantType("(o)"), Gio.DBusCallFlags.NONE, 5000, None,
            )
        except GLib.Error as exc:
            self.last_error = exc.message
            return False

        self._await_response(token, self._session_created)
        return True

    def _await_response(self, token: str, callback) -> None:
        from gi.repository import Gio

        path = self._request_path(token)
        holder = {}

        def handler(_conn, _sender, _path, _iface, _signal, params):
            code, results = params.unpack()
            if holder.get("id"):
                self.bus.signal_unsubscribe(holder["id"])
            callback(code, results)

        holder["id"] = self.bus.signal_subscribe(
            PORTAL_BUS, REQUEST_IFACE, "Response", path, None,
            Gio.DBusSignalFlags.NONE, handler,
        )

    def _session_created(self, code: int, results: dict) -> None:
        if code != 0:
            self.last_error = "the desktop declined the shortcut session"
            return
        self.session = results.get("session_handle")

    def bind(self, accel: str, description: str = "Open the Tuckbox picker"):
        """Ask the desktop to bind `accel`. The user may be shown a dialog."""
        from gi.repository import Gio, GLib

        if self.bus is None or self.session is None:
            self.last_error = "no portal session"
            return False

        trigger = to_portal(accel)
        token = self._next_token()
        shortcut = (
            SHORTCUT_ID,
            {
                "description": GLib.Variant("s", description),
                "preferred_trigger": GLib.Variant("s", trigger),
            },
        )
        try:
            self.bus.call_sync(
                PORTAL_BUS, PORTAL_PATH, PORTAL_IFACE, "BindShortcuts",
                GLib.Variant(
                    "(oa(sa{sv})sa{sv})",
                    (self.session, [shortcut], "",
                     {"handle_token": GLib.Variant("s", token)}),
                ),
                GLib.VariantType("(o)"), Gio.DBusCallFlags.NONE, 8000, None,
            )
        except Exception as exc:  # noqa: BLE001
            self.last_error = str(exc)
            return False
        return True

    def _on_activated_signal(self, _conn, _sender, _path, _iface, _sig, params):
        try:
            _session, shortcut_id = params.unpack()[:2]
        except Exception:  # noqa: BLE001
            return
        if shortcut_id == SHORTCUT_ID:
            self.on_activated(shortcut_id)


# ------------------------------------------------------------- orchestrator


def describe_environment() -> str:
    if portal_available():
        return ("This desktop supports the global-shortcuts portal, so the "
                "key can be bound from here.")
    if is_gnome():
        return ("GNOME without the shortcuts portal — the key is written "
                "straight into your keyboard settings.")
    name = integration.compositor()
    if name:
        return (f"{name.title()} reads only its own config, so the bind line "
                "is added there.")
    return ("This desktop can't be configured from here — bind the command "
            "yourself in its keyboard settings.")


def apply(accel: str, write_config: bool = True) -> tuple[bool, str]:
    """Bind `accel` the best way this desktop allows."""
    if parse_accel(accel) is None:
        return False, "That shortcut doesn't look valid."

    if is_gnome() and shutil.which("gsettings"):
        ok, message = gnome_bind(accel)
        if ok:
            return True, message

    if integration.compositor():
        if write_config:
            ok, message = append_to_compositor_config(accel)
            if ok:
                return True, message + "  Reload your compositor to use it."
            line = compositor_line(accel)
            return False, f"{message}  Add this line yourself:\n    {line}"
        line = compositor_line(accel)
        return False, f"Add this to your compositor config:\n    {line}"

    if portal_available():
        return True, ("Requested through the desktop portal — approve it if "
                      "your desktop asks.")

    return False, (
        "Bind this command in your desktop's keyboard settings:\n    "
        + integration.launcher_command("pick")
    )


def unbind() -> None:
    if is_gnome():
        gnome_unbind()
