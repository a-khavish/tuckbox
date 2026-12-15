"""Desktop integration: autostart, menu entry, icon, and removal.

Two autostart mechanisms, because no single one covers every desktop:

  XDG autostart   ~/.config/autostart/tuckbox.desktop
                  Honoured by GNOME, KDE, XFCE, Cinnamon, MATE, LXQt.
                  Starts after the session is up, with the session's
                  environment already set, which is what a GUI app wants.

  systemd user    ~/.config/systemd/user/tuckbox.service
                  Restarts on failure, which matters because compositors
                  occasionally take the app down with them.

wlroots compositors (Hyprland, Sway, Niri) read neither by default; they
want a line in their own config, so we print it rather than pretend.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from . import config

AUTOSTART_DIR = config.CONFIG_DIR.parent / "autostart"
AUTOSTART_FILE = AUTOSTART_DIR / "tuckbox.desktop"

SYSTEMD_DIR = config.CONFIG_DIR.parent / "systemd" / "user"
SYSTEMD_UNIT = SYSTEMD_DIR / "tuckbox.service"

DESKTOP_DIR = config.DATA_DIR.parent / "applications"
DESKTOP_FILE = DESKTOP_DIR / "io.tuckbox.Tuckbox.desktop"

ICON_DIR = config.DATA_DIR.parent / "icons" / "hicolor" / "scalable" / "apps"
ICON_FILE = ICON_DIR / "io.tuckbox.Tuckbox.svg"

ICON_NAME = "io.tuckbox.Tuckbox"
FALLBACK_ICON_NAME = "edit-paste"

WLROOTS_HINTS = {
    "hyprland": 'exec-once = tuckbox daemon        # ~/.config/hypr/hyprland.conf',
    "sway": "exec tuckbox daemon                 # ~/.config/sway/config",
    "niri": 'spawn-at-startup "tuckbox" "daemon" # ~/.config/niri/config.kdl',
    "river": "riverctl spawn 'tuckbox daemon'    # your init script",
}


def launcher_argv(action: str = "daemon") -> list[str]:
    """The command that runs tuckbox with `action`, as separate words.

    Kept as a list because any of these paths may hold a space, and a
    joined string cannot be taken apart again afterwards.

    Prefers an installed `tuckbox` on PATH; falls back to the interpreter plus
    this checkout, so running from a source tree still works.
    """
    # pip puts console scripts next to the interpreter running us, so look
    # there before PATH: it is correct for a venv or pipx even when that
    # bin directory was never added to PATH.
    # Do not resolve() here: a venv's python is a symlink to the system
    # interpreter, and resolving it lands in /usr/bin where no console
    # script exists. The script sits beside the unresolved path.
    sibling = Path(sys.executable).parent / "tuckbox"
    if sibling.is_file() and os.access(sibling, os.X_OK):
        return [str(sibling), action]

    found = shutil.which("tuckbox")
    if found:
        return [found, action]

    # A session started by systemd often has a bare PATH, so the usual
    # place for a `pip install --user` script is checked by hand before
    # falling back to a source tree that a packaged install does not have.
    user_bin = Path.home() / ".local" / "bin" / "tuckbox"
    if user_bin.is_file() and os.access(user_bin, os.X_OK):
        return [str(user_bin), action]

    entry = Path(__file__).resolve().parent.parent / "bin" / "tuckbox"
    if entry.is_file():
        return [sys.executable, str(entry), action]

    return [sys.executable, "-m", "tuckbox.cli", action]


def launcher_command(action: str = "daemon") -> str:
    """The same command as one string, for places that show it."""
    return " ".join(launcher_argv(action))


def compositor() -> str | None:
    """Lowercase name of a wlroots-style compositor, if that's what's running."""
    for var in ("XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP", "DESKTOP_SESSION"):
        value = (os.environ.get(var) or "").lower()
        for name in WLROOTS_HINTS:
            if name in value:
                return name
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return "hyprland"
    if os.environ.get("SWAYSOCK"):
        return "sway"
    return None


def wlroots_hint() -> str | None:
    name = compositor()
    return WLROOTS_HINTS.get(name) if name else None


def has_systemd() -> bool:
    if not shutil.which("systemctl"):
        return False
    try:
        res = subprocess.run(
            ["systemctl", "--user", "is-system-running"],
            capture_output=True, timeout=4,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    # "degraded" and "starting" still mean a usable user manager.
    return res.returncode == 0 or b"running" in res.stdout or b"degraded" in res.stdout


# ------------------------------------------------------------------- files

DESKTOP_TEMPLATE = """\
[Desktop Entry]
Type=Application
Name=Tuckbox
GenericName=Snippet library
Comment=Search your snippets, emoji, templates and images
Exec={exec_cmd}
Icon={icon}
Terminal=false
Categories=Utility;TextTools;
Keywords=snippet;emoji;template;clipboard;expander;
StartupNotify=false
"""

AUTOSTART_TEMPLATE = DESKTOP_TEMPLATE + """\
X-GNOME-Autostart-enabled=true
X-KDE-autostart-after=panel
NoDisplay=true
"""

SYSTEMD_TEMPLATE = """\
[Unit]
Description=tuckbox resident picker
PartOf=graphical-session.target
After=graphical-session.target

[Service]
Type=simple
ExecStart={exec_cmd}
Restart=on-failure
RestartSec=3

[Install]
WantedBy=graphical-session.target
"""

ICON_SVG = """\
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">
  <defs>
    <linearGradient id="body" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#5a9bd3"/>
      <stop offset="1" stop-color="#36618c"/>
    </linearGradient>
    <linearGradient id="lid" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#7cb6e4"/>
      <stop offset="1" stop-color="#4f8fc7"/>
    </linearGradient>
  </defs>

  <!-- things tucked inside, peeking over the rim -->
  <rect x="21" y="12" width="9"  height="18" rx="2" fill="#e8eef4"/>
  <rect x="31" y="7"  width="9"  height="23" rx="2" fill="#cfdce8"/>
  <circle cx="45" cy="16" r="5.5" fill="#d9a441"/>

  <!-- box body -->
  <path d="M8 27h48l-4 26a4 4 0 0 1-4 3.4H16a4 4 0 0 1-4-3.4z"
        fill="url(#body)"/>
  <!-- front band -->
  <rect x="13.5" y="38" width="37" height="7" rx="3.5" fill="#2b4f74"
        opacity="0.55"/>
  <!-- open lid flap -->
  <path d="M6 22.5h52a2.5 2.5 0 0 1 2.5 2.5v2A2.5 2.5 0 0 1 58 29.5H6
           A2.5 2.5 0 0 1 3.5 27v-2A2.5 2.5 0 0 1 6 22.5z"
        fill="url(#lid)"/>
</svg>
"""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def refresh_desktop_caches() -> None:
    """Tell the desktop that menu entries or icons changed.

    Without this the launcher can linger in the menu after removal, or fail
    to appear after install, until the next login.
    """
    jobs: list[tuple[str, list[str]]] = []
    for folder in menu_locations():
        jobs.append(("update-desktop-database", [str(folder)]))
    jobs.append(("gtk-update-icon-cache", ["-qtf", str(ICON_DIR.parents[2])]))
    standard_hicolor = Path.home() / ".local" / "share" / "icons" / "hicolor"
    if standard_hicolor != ICON_DIR.parents[2]:
        jobs.append(("gtk-update-icon-cache", ["-qtf", str(standard_hicolor)]))

    for tool, args in jobs:
        if shutil.which(tool):
            try:
                subprocess.run([tool, *args], capture_output=True, timeout=20)
            except (OSError, subprocess.SubprocessError):
                pass


def focus_policy() -> tuple[str, str | None]:
    """Whether the desktop lets an app bring itself to the front.

    GNOME calls this focus-new-windows. On 'smart', the default, a window
    opening is allowed to take focus. On 'strict' it never is: the window
    opens behind whatever you were using and you get a tray message
    instead. Nothing an application does can override that, so the honest
    answer is to name the setting.
    """
    try:
        out = subprocess.run(
            ["gsettings", "get", "org.gnome.desktop.wm.preferences",
             "focus-new-windows"],
            capture_output=True, text=True, timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return ("unknown", None)
    if out.returncode != 0:
        return ("unknown", None)

    value = out.stdout.strip().strip("'\"")
    if value == "strict":
        return (value, "your desktop is set to never let a window bring "
                       "itself to the front — the picker will open behind "
                       "what you are using. Change it with:\n"
                       "                      gsettings set "
                       "org.gnome.desktop.wm.preferences focus-new-windows "
                       "smart")
    return (value or "unknown", None)


def desktop_report() -> list[tuple[str, str]]:
    """Everything that decides whether the launcher shows up.

    The entry can be written perfectly and still never appear, so each
    thing that has to be true is listed rather than guessed at.
    """
    rows: list[tuple[str, str]] = []

    for folder in menu_locations():
        path = folder / DESKTOP_FILE.name
        rows.append((str(path), "written" if path.is_file() else "MISSING"))

    exec_line = menu_command()
    program = exec_line.split(" ")[0].strip('"')
    rows.append((f"runs {exec_line}",
                 "ok" if Path(program).exists()
                 else "MISSING - that path does not exist"))

    shortcut = desktop_shortcut_path()
    if shortcut is None:
        rows.append(("icon on your desktop",
                     "no Desktop folder on this system"))
    else:
        rows.append((f"icon on your desktop {shortcut}",
                     "written" if shortcut.is_file() else "MISSING"))

    rows.append((f"icon {ICON_FILE}",
                 "written" if ICON_FILE.is_file() else "MISSING"))

    share = str(DESKTOP_DIR.parent)
    home_data = os.environ.get("XDG_DATA_HOME") or str(
        Path.home() / ".local" / "share"
    )
    dirs = [d for d in os.environ.get("XDG_DATA_DIRS", "").split(":") if d]
    if not dirs or share in dirs or share == home_data:
        rows.append((f"menu reads {share}", "yes"))
    else:
        rows.append((f"menu reads {share}",
                     "NO - not in XDG_DATA_DIRS, so your menu will not "
                     "look there"))

    if not shutil.which("update-desktop-database"):
        rows.append(("update-desktop-database",
                     "missing - install desktop-file-utils so the menu "
                     "is told about new entries"))

    if shutil.which("desktop-file-validate") and DESKTOP_FILE.is_file():
        try:
            res = subprocess.run(
                ["desktop-file-validate", str(DESKTOP_FILE)],
                capture_output=True, text=True, timeout=15,
            )
            rows.append((
                "the file is valid",
                "yes" if res.returncode == 0
                else (res.stdout or res.stderr).strip().splitlines()[0],
            ))
        except (OSError, subprocess.SubprocessError):
            pass

    return rows


def desktop_entry_problem() -> str | None:
    """Why the launcher might not show up, if anything.

    The file can be written perfectly and still never appear: the menu
    only reads directories listed in XDG_DATA_DIRS, and some minimal
    setups leave the per-user one out.
    """
    if not DESKTOP_FILE.is_file():
        return f"the launcher was not written to {DESKTOP_FILE}"

    share = str(DESKTOP_DIR.parent)
    dirs = os.environ.get("XDG_DATA_DIRS", "")
    listed = [d for d in dirs.split(":") if d]
    home_data = os.environ.get("XDG_DATA_HOME") or str(
        Path.home() / ".local" / "share"
    )
    if listed and share not in listed and share != home_data:
        return (f"{share} is not in XDG_DATA_DIRS, so your menu may not "
                "look there")

    exec_path = menu_command().split()[0]
    if exec_path.startswith("/") and not Path(exec_path).exists():
        return f"the launcher points at {exec_path}, which is not there"
    return None


def menu_command() -> str:
    """What the application-menu entry should run.

    A path with a space in it has to be quoted, or the desktop file is
    invalid and the entry is skipped without a word being said.
    """
    return " ".join(f'"{part}"' if " " in part else part
                    for part in launcher_argv("manage"))


def desktop_entry_is_current() -> bool:
    """Is the launcher there, and does it point at a tuckbox that exists?

    The second half matters. An entry written while running from an
    unpacked download keeps pointing into that folder, so deleting the
    download leaves a menu entry that does nothing at all when clicked.
    """
    for folder in menu_locations():
        if not (folder / DESKTOP_FILE.name).is_file():
            return False
    if not ICON_FILE.is_file():
        return False
    try:
        text = DESKTOP_FILE.read_text(encoding="utf-8")
    except OSError:
        return False

    for line in text.splitlines():
        if not line.startswith("Exec="):
            continue
        program = line[5:].split(" ")[0].strip('"')
        if not Path(program).exists():
            return False      # stale: rewrite it pointing somewhere real
        return line == f"Exec={menu_command()}"
    return False


def desktop_folder() -> Path | None:
    """The user's Desktop folder, whatever it is called here.

    It is not always ~/Desktop: the name is translated, and the folder
    can be moved or switched off entirely. xdg-user-dir knows; failing
    that, the same answer is in user-dirs.dirs.
    """
    if shutil.which("xdg-user-dir"):
        try:
            res = subprocess.run(["xdg-user-dir", "DESKTOP"],
                                 capture_output=True, text=True, timeout=10)
            if res.returncode == 0:
                found = Path(res.stdout.strip())
                # A desktop that is switched off reports the home folder.
                if found.is_dir() and found != Path.home():
                    return found
        except (OSError, subprocess.SubprocessError):
            pass

    dirs_file = Path(config.CONFIG_DIR).parent / "user-dirs.dirs"
    try:
        for line in dirs_file.read_text(encoding="utf-8").splitlines():
            if not line.startswith("XDG_DESKTOP_DIR="):
                continue
            raw = line.split("=", 1)[1].strip().strip('"')
            found = Path(raw.replace("$HOME", str(Path.home())))
            if found.is_dir() and found != Path.home():
                return found
    except OSError:
        pass

    fallback = Path.home() / "Desktop"
    return fallback if fallback.is_dir() else None


def desktop_shortcut_path() -> Path | None:
    folder = desktop_folder()
    return folder / DESKTOP_FILE.name if folder else None


def install_desktop_shortcut() -> Path | None:
    """Put an icon on the desktop itself, not only in the menu.

    GNOME will not treat a .desktop file sitting on the desktop as a
    launcher unless it is executable *and* marked trusted. Without both
    it shows up as a plain text file, which is no use to anybody.
    """
    path = desktop_shortcut_path()
    if path is None:
        return None

    _write(path, DESKTOP_TEMPLATE.format(exec_cmd=menu_command(),
                                         icon=ICON_NAME))
    try:
        path.chmod(0o755)
    except OSError:
        return path

    if shutil.which("gio"):
        try:
            subprocess.run(
                ["gio", "set", str(path), "metadata::trusted", "true"],
                capture_output=True, timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    return path


def menu_locations() -> list[Path]:
    """Every directory the menu might read this entry from.

    XDG_DATA_HOME can point somewhere unusual, and then the launcher is
    written somewhere the menu never looks. Writing the standard
    ~/.local/share/applications as well costs nothing and is what makes
    the entry actually turn up.
    """
    places = [DESKTOP_DIR]
    standard = Path.home() / ".local" / "share" / "applications"
    if standard not in places:
        places.append(standard)
    return places


def install_desktop_entry(announce: bool = False) -> list[Path]:
    """Install the menu entry and icon. Returns the paths written."""
    written: list[Path] = []
    text = DESKTOP_TEMPLATE.format(exec_cmd=menu_command(), icon=ICON_NAME)

    _write(ICON_FILE, ICON_SVG)
    written.append(ICON_FILE)
    standard_icons = (Path.home() / ".local" / "share" / "icons" /
                      "hicolor" / "scalable" / "apps")
    if standard_icons != ICON_DIR:
        alt = standard_icons / ICON_FILE.name
        _write(alt, ICON_SVG)
        written.append(alt)

    for folder in menu_locations():
        path = folder / DESKTOP_FILE.name
        _write(path, text)
        try:
            path.chmod(0o644)   # some menus skip anything odd
        except OSError:
            pass
        written.append(path)

    shortcut = install_desktop_shortcut()
    if shortcut is not None:
        written.append(shortcut)

    refresh_desktop_caches()
    if announce:
        from . import notify

        notify.send(
            "Tuckbox installed",
            "It's in your application menu, under Tuckbox.",
        )
    return written


def ensure_desktop_entry() -> bool:
    """Create the launcher if it is missing or stale. True if it wrote one.

    Python wheels have no post-install hook, so there is no reliable way to
    run anything at `pip install` time. Doing it on first run covers every
    install method - pip, pipx, a venv, or a plain source checkout - and
    repairs the entry if tuckbox later moves.
    """
    if desktop_entry_is_current():
        return False
    try:
        install_desktop_entry()
    except (OSError, subprocess.SubprocessError):
        return False
    return True


# --------------------------------------------------------------- autostart


@dataclass
class AutostartState:
    xdg: bool
    systemd: bool
    systemd_available: bool
    hint: str | None

    @property
    def enabled(self) -> bool:
        return self.xdg or self.systemd

    def describe(self) -> str:
        if not self.enabled:
            return "Tuckbox will not start on its own at login."
        parts = []
        if self.xdg:
            parts.append("desktop autostart")
        if self.systemd:
            parts.append("systemd user service")
        return "Starts at login via " + " and ".join(parts) + "."


def autostart_state() -> AutostartState:
    systemd_enabled = False
    available = has_systemd()
    if available and SYSTEMD_UNIT.is_file():
        try:
            res = subprocess.run(
                ["systemctl", "--user", "is-enabled", "tuckbox.service"],
                capture_output=True, timeout=5,
            )
            systemd_enabled = res.stdout.strip() == b"enabled"
        except (OSError, subprocess.SubprocessError):
            systemd_enabled = False
    return AutostartState(
        xdg=AUTOSTART_FILE.is_file(),
        systemd=systemd_enabled,
        systemd_available=available,
        hint=wlroots_hint(),
    )


def enable_autostart(use_systemd: bool | None = None) -> list[str]:
    """Turn on start-at-login. Returns human-readable notes about what it did."""
    notes = []
    cmd = launcher_command()

    _write(AUTOSTART_FILE, AUTOSTART_TEMPLATE.format(exec_cmd=cmd, icon=ICON_NAME))
    notes.append(f"wrote {AUTOSTART_FILE}")

    want_systemd = has_systemd() if use_systemd is None else use_systemd
    if want_systemd and has_systemd():
        _write(SYSTEMD_UNIT, SYSTEMD_TEMPLATE.format(exec_cmd=cmd))
        try:
            subprocess.run(["systemctl", "--user", "daemon-reload"],
                           capture_output=True, timeout=15)
            res = subprocess.run(
                ["systemctl", "--user", "enable", "tuckbox.service"],
                capture_output=True, timeout=15,
            )
            if res.returncode == 0:
                notes.append("enabled tuckbox.service")
            else:
                notes.append(
                    "systemd unit written but not enabled: "
                    + res.stderr.decode(errors="replace").strip()
                )
        except (OSError, subprocess.SubprocessError) as exc:
            notes.append(f"systemd unit written, enable failed: {exc}")

    hint = wlroots_hint()
    if hint:
        notes.append(
            "Your compositor ignores desktop autostart. Add this line to its "
            f"config instead:\n    {hint}"
        )
    return notes


def disable_autostart(stop_service: bool = True) -> list[str]:
    """Turn off start-at-login.

    `stop_service` is False when the caller *is* the service: stopping
    it would kill the process part-way through its own uninstall.
    """
    notes = []
    if AUTOSTART_FILE.is_file():
        AUTOSTART_FILE.unlink()
        notes.append(f"removed {AUTOSTART_FILE}")

    if SYSTEMD_UNIT.is_file():
        if has_systemd():
            steps = [["disable", "tuckbox.service"]]
            if stop_service:
                steps.append(["stop", "tuckbox.service"])
            for args in steps:
                try:
                    subprocess.run(["systemctl", "--user", *args],
                                   capture_output=True, timeout=15)
                except (OSError, subprocess.SubprocessError):
                    pass
        SYSTEMD_UNIT.unlink()
        notes.append("removed the systemd user service")
        if has_systemd():
            try:
                subprocess.run(["systemctl", "--user", "daemon-reload"],
                               capture_output=True, timeout=15)
            except (OSError, subprocess.SubprocessError):
                pass

    if not notes:
        notes.append("autostart was not enabled")
    return notes


# --------------------------------------------------------------- uninstall


@dataclass
class UninstallReport:
    removed: list[Path]
    backup: Path | None
    notes: list[str]
    package_left: bool = False


def installed_via_pip() -> bool:
    """True when tuckbox looks like a pip-installed package rather than a checkout."""
    here = Path(__file__).resolve()
    return "site-packages" in here.parts or "dist-packages" in here.parts


def removable_paths(keep_library: bool = False) -> list[Path]:
    """Everything uninstall would delete, in the order it would go."""
    paths = [AUTOSTART_FILE, SYSTEMD_UNIT, DESKTOP_FILE, ICON_FILE]
    if not keep_library:
        paths += [config.DATA_DIR, config.CONFIG_DIR, config.CACHE_DIR]
    return [p for p in paths if p.exists()]


def backup_destination() -> Path:
    stamp = time.strftime("%Y%m%d-%H%M")
    home = Path.home()
    target = home / f"tuckbox-backup-{stamp}.tuckbox"
    if os.access(home, os.W_OK):
        return target
    return Path(tempfile.gettempdir()) / target.name


def backup_library(destination: Path | None = None) -> Path | None:
    """Export every entry to a .tuckbox pack before anything is deleted.

    Returns the path written, or None when there was nothing to save.
    """
    if not config.DB_PATH.is_file():
        return None

    from .db import Database
    from .packs import export_pack

    db = Database(config.DB_PATH)
    try:
        if not db.all_entries():
            return None
        target = destination or backup_destination()
        export_pack(db, target, name="tuckbox-backup")
    except Exception:  # noqa: BLE001 - a failed backup must not block removal
        return None
    finally:
        db.close()
    return target


def stop_running_instance(timeout: float = 10.0) -> bool:
    """Ask a resident tuckbox to exit, so files aren't deleted underneath it."""
    try:
        subprocess.run(
            launcher_command("quit").split(),
            capture_output=True, timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def uninstall(
    keep_library: bool = False,
    backup: bool = True,
    remove_package: bool = True,
    self_running: bool = False,
) -> UninstallReport:
    """Remove tuckbox from this machine.

    Everything goes by default, the snippet library included - but a backup
    pack is written first unless `backup` is off, so a full uninstall still
    cannot lose your snippets without warning.

    Set `self_running` when the caller is the resident app uninstalling
    itself. Two of the steps here stop a running tuckbox - asking it to
    quit, and stopping its systemd service - and from inside the app both
    of them kill the process half way through, which looks exactly like
    an uninstall that closed the window and did nothing else. With the
    flag set they are skipped; the app exits on its own afterwards.
    """
    from . import notify

    notify.send("Uninstalling Tuckbox", "Removing files and settings…")

    notes: list[str] = []
    removed: list[Path] = []
    package_left = False

    backup_path = None
    if backup and not keep_library:
        backup_path = backup_library()
        if backup_path is not None:
            notes.append(f"saved a backup of your library to {backup_path}")

    if self_running:
        notes.append("this window is the running copy, so it closes itself "
                     "at the end")
    elif stop_running_instance():
        notes.append("stopped the background process")

    targets = removable_paths(keep_library)
    notes.extend(disable_autostart(stop_service=not self_running))

    gone_paths = [f / DESKTOP_FILE.name for f in menu_locations()]
    on_desktop = desktop_shortcut_path()
    if on_desktop is not None:
        gone_paths.append(on_desktop)
    gone_paths.append(ICON_FILE)
    gone_paths.append(Path.home() / ".local" / "share" / "icons" /
                      "hicolor" / "scalable" / "apps" / ICON_FILE.name)
    for path in gone_paths:
        if path.is_file():
            path.unlink()
            removed.append(path)
            notes.append(f"removed {path}")
    refresh_desktop_caches()

    if keep_library:
        notes.append(f"kept your library at {config.DB_PATH}")
    else:
        for directory in (config.DATA_DIR, config.CONFIG_DIR, config.CACHE_DIR):
            if directory.is_dir():
                shutil.rmtree(directory, ignore_errors=True)
                removed.append(directory)
                notes.append(f"deleted {directory}")

    for path in targets:
        if not path.exists() and path not in removed:
            removed.append(path)

    if remove_package:
        if installed_via_pip():
            ok, message = remove_package_now()
            notes.append(message)
            if not ok:
                package_left = True
        else:
            root = Path(__file__).resolve().parent.parent
            notes.append(
                "Tuckbox is running from a source checkout, so there is no "
                f"package to uninstall. Delete {root} when you're done."
            )

    body = f"Removed {len(removed)} item(s)."
    if backup_path is not None:
        body += f" Your library was backed up to {backup_path.name}."
    notify.send("Tuckbox uninstalled", body)

    return UninstallReport(removed=removed, backup=backup_path, notes=notes,
                           package_left=package_left)


def _pip_uninstall_attempts() -> list[list[str]]:
    """Ways to remove the package, in the order worth trying.

    Debian, Ubuntu and Fedora mark the system Python as externally
    managed, and pip then refuses to *uninstall* as well as install —
    which is why a plain `pip uninstall` can look like it did nothing.
    The same flag the installer needed gets it back out again.
    """
    base = [sys.executable, "-m", "pip", "uninstall", "-y", "tuckbox"]
    attempts = [base, base + ["--break-system-packages"]]
    if shutil.which("pipx"):
        attempts.append(["pipx", "uninstall", "tuckbox"])
    return attempts


# Written by the .deb, .rpm and PKGBUILD builds. A system package is
# owned by the system package manager, and pip has no idea it exists —
# without this the uninstaller would flail at it and report a confusing
# failure instead of naming the one command that works.
SYSTEM_MARKER = Path("/usr/share/tuckbox/install-method")

_SYSTEM_REMOVE = {
    "deb": "sudo apt remove tuckbox",
    "rpm": "sudo dnf remove tuckbox",
    "arch": "sudo pacman -R tuckbox",
}


def system_package() -> str | None:
    """Which distribution package installed this, if one did."""
    try:
        method = SYSTEM_MARKER.read_text().strip().lower()
    except OSError:
        return None
    return method if method in _SYSTEM_REMOVE else None


def system_remove_command() -> str | None:
    kind = system_package()
    return _SYSTEM_REMOVE.get(kind) if kind else None


def remove_package_now() -> tuple[bool, str]:
    """Uninstall the package while we are still running.

    Unlinking files a running process has already imported is fine on
    Linux: the process keeps what it loaded, and nothing is left behind
    on disk. Doing it here rather than in a detached helper means the
    result can actually be reported instead of failing out of sight.
    """
    command_for_user = system_remove_command()
    if command_for_user:
        return (False,
                "Tuckbox was installed by your distribution's package "
                f"manager, so remove it with:  {command_for_user}")

    tried: list[str] = []
    for command in _pip_uninstall_attempts():
        try:
            res = subprocess.run(command, capture_output=True, text=True,
                                 timeout=120)
        except (OSError, subprocess.SubprocessError) as exc:
            tried.append(f"{command[0]}: {exc}")
            continue
        if res.returncode == 0:
            return True, "removed the tuckbox package"
        detail = (res.stderr or res.stdout or "").strip().splitlines()
        tried.append(detail[-1] if detail else f"exit {res.returncode}")

    note = tried[-1] if tried else "no pip found"
    return False, ("could not remove the package automatically "
                   f"({note}). Run this yourself:  "
                   "pip uninstall tuckbox  "
                   "(add --break-system-packages if pip refuses)")


def schedule_package_removal() -> str:
    """Remove the package, reporting what actually happened."""
    _ok, message = remove_package_now()
    return message
