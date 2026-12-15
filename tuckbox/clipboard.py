"""Putting things on the clipboard, and optionally pasting them.

Copy is the only required path and it needs no special permissions on any
compositor. Auto-paste is opt-in because there is no Wayland protocol for
one client to send a keystroke to another: it needs wtype (wlroots) or
ydotool with /dev/uinput access (GNOME, KDE).
"""

from __future__ import annotations

import mimetypes
import os
import shutil
import subprocess
import time
from pathlib import Path

from . import config


class ClipboardError(RuntimeError):
    pass


def session_type() -> str:
    """'wayland', 'x11', or 'unknown'."""
    explicit = (os.environ.get("XDG_SESSION_TYPE") or "").lower()
    if explicit in ("wayland", "x11"):
        return explicit
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    if os.environ.get("DISPLAY"):
        return "x11"
    return "unknown"


def _spawn_holding(cmd: list[str], payload: bytes) -> None:
    """Run a clipboard tool that keeps running to serve the selection.

    wl-copy and xclip both stay resident until the clipboard changes, so we
    hand over the bytes and stop waiting rather than blocking forever.
    """
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except FileNotFoundError as exc:
        raise ClipboardError(f"{cmd[0]} is not installed") from exc

    try:
        proc.stdin.write(payload)
        proc.stdin.close()
    except (BrokenPipeError, OSError) as exc:
        raise ClipboardError(f"{cmd[0]} closed the pipe: {exc}") from exc

    # Give it a moment to fail loudly; if it is still alive it is doing its job.
    try:
        proc.wait(timeout=0.4)
    except subprocess.TimeoutExpired:
        return
    if proc.returncode not in (0, None):
        err = (proc.stderr.read() or b"").decode(errors="replace").strip()
        raise ClipboardError(err or f"{cmd[0]} exited {proc.returncode}")


def copy(payload: bytes, mime: str = "text/plain") -> str:
    """Put bytes on the clipboard under `mime`. Returns the tool used."""
    session = session_type()

    if session == "wayland" and shutil.which("wl-copy"):
        _spawn_holding(["wl-copy", "--type", mime], payload)
        return "wl-copy"

    if shutil.which("xclip"):
        _spawn_holding(
            ["xclip", "-selection", "clipboard", "-t", mime], payload
        )
        return "xclip"

    if shutil.which("xsel") and mime.startswith("text/"):
        _spawn_holding(["xsel", "--clipboard", "--input"], payload)
        return "xsel"

    # Last resort: wl-copy may exist even if the session looks like X11.
    if shutil.which("wl-copy"):
        _spawn_holding(["wl-copy", "--type", mime], payload)
        return "wl-copy"

    raise ClipboardError(
        "No clipboard tool found. Install wl-clipboard (Wayland) or xclip (X11)."
    )


def copy_text(text: str) -> str:
    return copy(text.encode("utf-8"), "text/plain;charset=utf-8")


def copy_image(blob: bytes, mime: str = "image/png") -> str:
    return copy(blob, mime)


def copy_image_as_file(blob: bytes, mime: str, stem: str) -> str:
    """Write the file to the cache and copy its URI.

    Some targets - file managers, upload widgets - want a file
    reference rather than the bytes. Anything that is not a picture is
    only ever useful this way.
    """
    config.ensure_dirs()
    ext = mimetypes.guess_extension(mime or "") or ".bin"
    if mime == "image/jpeg":
        ext = ".jpg"   # guess_extension prefers .jpe, which looks odd
    safe = "".join(c if c.isalnum() or c in "._- " else "_"
                   for c in stem).strip() or "file"
    if safe.lower().endswith(ext):
        ext = ""
    path = Path(config.CACHE_DIR) / f"{safe}{ext}"
    path.write_bytes(blob)
    uri = path.as_uri() + "\n"
    return copy(uri.encode("utf-8"), "text/uri-list")


# --------------------------------------------------------------- auto-paste

_YDOTOOL_CODES = {"ctrl": 29, "shift": 42, "v": 47}


def paste_available() -> str | None:
    """Name of a backend that can actually type here, or None.

    wtype speaks the wlroots virtual-keyboard protocol, which GNOME and
    KDE do not implement — having it installed there means nothing, and
    picking it would fail on every paste. ydotool goes through
    /dev/uinput instead, below the display server, so it works
    anywhere that lets it open the device.
    """
    if session_type() == "wayland":
        from . import integration
        if integration.compositor() and shutil.which("wtype"):
            return "wtype"
        if shutil.which("ydotool"):
            return "ydotool"
        if shutil.which("wtype"):
            return "wtype"   # unknown compositor: worth a try
        return None
    if shutil.which("xdotool"):
        return "xdotool"
    if shutil.which("ydotool"):
        return "ydotool"
    return None


def paste_problem() -> str | None:
    """Why pasting would not work here, in words, or None if it would."""
    backend = paste_available()
    if backend is None:
        if session_type() == "wayland":
            from . import integration
            if integration.compositor():
                return ("no paste tool installed — wtype is the one for "
                        "your compositor")
            return ("no paste tool installed — ydotool is the one for "
                    "GNOME and KDE")
        return "no paste tool installed — xdotool is the one for X11"

    if backend == "ydotool":
        uinput = Path("/dev/uinput")
        if not uinput.exists():
            return "ydotool needs /dev/uinput, which is not there"
        if not os.access(uinput, os.W_OK):
            return ("ydotool cannot write to /dev/uinput — you are not in "
                    "the group that owns it, or need to log out and back in")
        if not _ydotoold_running():
            return "ydotool is installed but ydotoold is not running"
    return None


def _ydotoold_running() -> bool:
    """ydotool talks to a daemon; without it every call just fails."""
    try:
        out = subprocess.run(["pgrep", "-x", "ydotoold"],
                             capture_output=True, timeout=5)
        return out.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def send_paste(shift: bool = False, delay_ms: int = 80) -> str:
    """Send Ctrl+V (or Ctrl+Shift+V) to whatever has focus now."""
    backend = paste_available()
    if backend is None:
        raise ClipboardError(
            "No paste backend. Install wtype (wlroots), ydotool (GNOME/KDE, "
            "needs /dev/uinput), or xdotool (X11)."
        )

    if delay_ms > 0:
        time.sleep(delay_ms / 1000.0)

    if backend == "wtype":
        cmd = ["wtype", "-M", "ctrl"]
        if shift:
            cmd += ["-M", "shift"]
        cmd += ["-k", "v"]
        if shift:
            cmd += ["-m", "shift"]
        cmd += ["-m", "ctrl"]
    elif backend == "xdotool":
        cmd = ["xdotool", "key", "ctrl+shift+v" if shift else "ctrl+v"]
    else:  # ydotool, by keycode so it works across versions
        seq = [f"{_YDOTOOL_CODES['ctrl']}:1"]
        if shift:
            seq.append(f"{_YDOTOOL_CODES['shift']}:1")
        seq += [f"{_YDOTOOL_CODES['v']}:1", f"{_YDOTOOL_CODES['v']}:0"]
        if shift:
            seq.append(f"{_YDOTOOL_CODES['shift']}:0")
        seq.append(f"{_YDOTOOL_CODES['ctrl']}:0")
        cmd = ["ydotool", "key", *seq]

    try:
        res = subprocess.run(cmd, capture_output=True, timeout=5)
    except FileNotFoundError as exc:
        raise ClipboardError(f"{backend} vanished mid-call") from exc
    except subprocess.TimeoutExpired as exc:
        raise ClipboardError(f"{backend} timed out") from exc

    if res.returncode != 0:
        err = res.stderr.decode(errors="replace").strip()
        raise ClipboardError(err or f"{backend} exited {res.returncode}")
    return backend
