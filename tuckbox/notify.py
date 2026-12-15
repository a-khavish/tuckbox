"""Desktop notifications.

Used for things that happen while no window is in front of the user:
install finished, uninstall started, uninstall done. Falls back from the
session bus to notify-send to plain stdout, so a headless run still says
something rather than failing.
"""

from __future__ import annotations

import shutil
import subprocess

from . import config

APP_NAME = "Tuckbox"


def _via_dbus(title: str, body: str, icon: str, urgent: bool) -> bool:
    try:
        from gi.repository import Gio, GLib
    except (ImportError, ValueError):
        return False

    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        bus.call_sync(
            "org.freedesktop.Notifications",
            "/org/freedesktop/Notifications",
            "org.freedesktop.Notifications",
            "Notify",
            GLib.Variant(
                "(susssasa{sv}i)",
                (
                    APP_NAME,
                    0,
                    icon,
                    title,
                    body,
                    [],
                    {"urgency": GLib.Variant("y", 2 if urgent else 1)},
                    -1 if urgent else 6000,
                ),
            ),
            GLib.VariantType("(u)"),
            Gio.DBusCallFlags.NONE,
            3000,
            None,
        )
        return True
    except Exception:  # noqa: BLE001 - any bus problem just means fall back
        return False


def _via_notify_send(title: str, body: str, icon: str, urgent: bool) -> bool:
    if not shutil.which("notify-send"):
        return False
    cmd = ["notify-send", "-a", APP_NAME, "-i", icon]
    if urgent:
        cmd += ["-u", "critical"]
    cmd += [title, body]
    try:
        subprocess.run(cmd, capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def send(title: str, body: str = "", urgent: bool = False) -> bool:
    """Show a desktop notification. Returns True if one was displayed."""
    icon = config.APP_ID
    try:
        from . import integration

        if not integration.ICON_FILE.is_file():
            icon = "edit-paste"
    except Exception:  # noqa: BLE001
        icon = "edit-paste"

    if _via_dbus(title, body, icon, urgent):
        return True
    if _via_notify_send(title, body, icon, urgent):
        return True
    print(f"{title}{': ' + body if body else ''}")
    return False
