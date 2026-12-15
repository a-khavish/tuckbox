"""Command line entry point.

Everything that does not need a window runs without importing GTK, so
`tuckbox add`, `tuckbox list`, `tuckbox copy` and `tuckbox doctor` work over SSH
and in scripts.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
import mimetypes
import shutil
import sys
from pathlib import Path

from . import __version__, config
from .db import Database, Entry, seed_examples
from .search import search

GUI_COMMANDS = {"open", "pick", "manage", "daemon", "quit"}

# Commands that must not be handed to an already-running instance,
# because their whole point is to replace it.
RESTART_COMMANDS = {"restart"}

HOTKEY_HELP = """\
tuckbox cannot register a global shortcut itself - no Wayland client can.
Bind this command in your desktop instead:

    tuckbox pick

Hyprland            ~/.config/hypr/hyprland.conf
                    bind = ALT, F1, exec, tuckbox pick

Sway / i3           ~/.config/sway/config
                    bindsym Alt+F1 exec tuckbox pick

Niri                ~/.config/niri/config.kdl
                    Alt+F1 { spawn "tuckbox" "pick"; }

GNOME               Settings -> Keyboard -> View and Customize Shortcuts
                    -> Custom Shortcuts -> +
                    Command: tuckbox pick      Shortcut: Alt+F1

KDE Plasma          System Settings -> Keyboard -> Shortcuts
                    -> Add Command: tuckbox pick, then assign Alt+F1

XFCE                Settings -> Keyboard -> Application Shortcuts -> Add

For the fastest possible first press, start the resident process at login:

    systemctl --user enable --now tuckbox.service

(see tuckbox.service in the source tree), or add `tuckbox daemon` to your
compositor's autostart.
"""


def _die(message: str) -> int:
    print(f"tuckbox: {message}", file=sys.stderr)
    return 1


# ------------------------------------------------------------------ headless


def cmd_add(args) -> int:
    db = Database()
    kind = args.kind

    blob = None
    mime = None
    body = args.body or ""

    if args.file:
        path = Path(args.file)
        if not path.is_file():
            return _die(f"no such file: {path}")
        guessed = mimetypes.guess_type(str(path))[0] or ""
        if kind == "image" or guessed.startswith("image/"):
            kind = "image"
            blob = path.read_bytes()
            mime = guessed or "image/png"
        else:
            body = path.read_text(encoding="utf-8")

    from . import kinds as kind_registry

    kind = kind_registry.slug(kind) or "text"
    if not kind_registry.is_binary(kind) and not body.strip():
        return _die("give --body, or --file, for a non-image entry")

    key = args.key
    if db.key_exists(key):
        if not args.force:
            return _die(f"key already exists: {key} (use --force to replace)")
        existing = db.get_by_key(key)
        if existing is not None and existing.id is not None:
            db.delete(existing.id)

    entry = Entry(
        key=key,
        kind=kind,
        body=body,
        blob=blob,
        mime=mime,
        note=getattr(args, "note", "") or "",
        tags=args.tags or "",
        exec_ok=bool(args.executable) and kind == "command",
    )
    db.save(entry)
    print(f"added {entry.key}  [{entry.kind}]")
    return 0


def cmd_list(args) -> int:
    db = Database()
    entries = db.by_kind(args.kind) if args.kind else db.all_entries()

    if args.json:
        print(json.dumps(
            [
                {
                    "key": e.key, "kind": e.kind, "note": e.note,
                    "tags": e.tag_list, "pack": e.pack, "uses": e.uses,
                    "bytes": len(e.blob or b"") or None,
                }
                for e in entries
            ],
            indent=2, ensure_ascii=False,
        ))
        return 0

    if not entries:
        print("No entries yet. Try: tuckbox add --key text=hello --body 'Hello'")
        return 0

    width = max(len(e.key) for e in entries)
    for e in entries:
        tag = f"[{e.kind}]"
        print(f"{e.key:<{width}}  {tag:<11} {e.preview(60)}")
    return 0


def cmd_search(args) -> int:
    db = Database()
    hits = search(db.all_entries(), args.query, limit=args.limit)
    if not hits:
        print("no matches")
        return 1
    width = max(len(h.key) for h in hits)
    for h in hits:
        print(f"{h.key:<{width}}  [{h.kind}]  {h.preview(60)}")
    return 0


def cmd_copy(args) -> int:
    """Copy one entry straight to the clipboard, no window.

    Handy for binding a single frequently used snippet to its own hotkey.
    """
    from . import clipboard

    db = Database()
    entry = db.get_by_key(args.key)
    if entry is None:
        hits = search(db.all_entries(), args.key, limit=1)
        if not hits:
            return _die(f"no entry matching: {args.key}")
        entry = hits[0]

    try:
        if entry.kind == "image" and entry.blob:
            clipboard.copy_image(entry.blob, entry.mime or "image/png")
        else:
            clipboard.copy_text(entry.body)
    except clipboard.ClipboardError as exc:
        return _die(str(exc))

    if entry.id is not None:
        db.bump_use(entry.id)
    print(f"copied {entry.key}")

    if args.paste:
        try:
            clipboard.send_paste(
                shift=args.terminal,
                delay_ms=int(config.load_settings().get("paste_delay_ms", 80)),
            )
        except clipboard.ClipboardError as exc:
            return _die(str(exc))
    return 0


def cmd_rm(args) -> int:
    db = Database()
    entry = db.get_by_key(args.key)
    if entry is None or entry.id is None:
        return _die(f"no such key: {args.key}")
    db.delete(entry.id)
    print(f"removed {args.key}")
    return 0


def cmd_export(args) -> int:
    from . import packs

    db = Database()
    count = packs.export_pack(
        db, args.path, name=args.name or Path(args.path).stem
    )
    print(f"exported {count} entries to {args.path}")
    return 0


def cmd_import(args) -> int:
    from . import packs

    db = Database()
    try:
        pack, imported, skipped = packs.import_pack(
            db, args.path, args.name, namespace=not args.restore
        )
    except Exception as exc:  # noqa: BLE001 - any malformed pack
        return _die(f"could not import: {exc}")
    extra = f", {skipped} skipped" if skipped else ""
    if args.restore:
        print(f"restored {imported} entries under their original keys{extra}")
    else:
        print(f"imported {imported} entries as '{pack}'{extra}")
    print("Commands from packs are inert until you allow them in the manager.")
    return 0


def cmd_autostart(args) -> int:
    from . import integration

    if args.action == "status":
        state = integration.autostart_state()
        print(state.describe())
        print(f"  desktop autostart   {'yes' if state.xdg else 'no'}"
              f"  ({integration.AUTOSTART_FILE})")
        print(f"  systemd service     {'enabled' if state.systemd else 'no'}"
              + ("" if state.systemd_available else "  (no systemd user manager)"))
        if state.hint:
            print("\n  Your compositor ignores desktop autostart. Add this to "
                  "its config:")
            print(f"    {state.hint}")
        return 0

    if args.action == "enable":
        for note in integration.enable_autostart():
            print(f"  {note}")
        print("\ntuckbox will start in the background at your next login.")
        return 0

    for note in integration.disable_autostart():
        print(f"  {note}")
    return 0


def cmd_install_desktop(_args) -> int:
    from . import integration

    for path in integration.install_desktop_entry(announce=True):
        print(f"  wrote {path}")
    print("\ntuckbox now appears in your application menu.")
    return 0


def cmd_uninstall(args) -> int:
    from . import integration

    keep = args.keep_library
    targets = integration.removable_paths(keep_library=keep)

    print("This will remove:")
    for path in targets:
        print(f"  {path}")
    if not targets:
        print("  (nothing — tuckbox is not installed for this user)")

    if keep:
        print(f"\nYour library at {config.DB_PATH} will be kept.")
    else:
        print("\nYour snippet library will be deleted.")
        if args.no_backup:
            print("No backup will be made (--no-backup).")
        else:
            print(f"A backup will be written to {integration.backup_destination()}")

    if not args.yes:
        try:
            answer = input("\nGo ahead? [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return 1
        if answer not in ("y", "yes"):
            print("cancelled")
            return 1

    report = integration.uninstall(
        keep_library=keep,
        backup=not args.no_backup,
        remove_package=not args.keep_package,
    )
    print()
    for note in report.notes:
        print(f"  {note}")
    if report.backup:
        print(f"\nRestore later with:  tuckbox import --restore {report.backup}")
    return 0


def cmd_shortcut(args) -> int:
    from . import shortcuts

    settings = config.load_settings()
    if args.accel:
        accel = args.accel
        if shortcuts.parse_accel(accel) is None:
            return _die(f"'{accel}' is not a valid accelerator, e.g. '<Super>space'")
        settings["shortcut"] = accel
        config.save_settings(settings)
    else:
        accel = (settings.get("shortcut") or "").strip()

    if not accel:
        print("shortcut: none set")
        print(shortcuts.describe_environment())
        print()
        print("Choose one that is free on your desktop, for example:")
        print("    tuckbox shortcut '<Ctrl><Alt>space' --apply")
        return 0

    print(f"shortcut: {shortcuts.pretty(accel)}  ({accel})")
    print(shortcuts.describe_environment())

    if args.apply:
        ok, message = shortcuts.apply(accel)
        print(f"\n{message}")
        return 0 if ok else 1
    return 0


def cmd_restart(_args) -> int:
    """Stop a running Tuckbox and start the new one.

    The app is single-instance and stays resident, so after an upgrade the
    old process is still serving every window until it is told to go.
    """
    from . import integration

    print(f"Tuckbox {__version__}")
    if integration.stop_running_instance():
        print("  stopped the previous instance")
    time.sleep(1.5)

    try:
        subprocess.Popen(
            integration.launcher_command("daemon").split(),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        return _die(f"could not start it again: {exc}")
    print("  started the new one in the background")
    return 0


def cmd_setup(args) -> int:
    """Do every post-install step in one go."""
    from . import integration, notify, shortcuts

    print("Setting up Tuckbox\n")

    # An older copy may still be resident from before the upgrade; it would
    # keep serving its own windows and none of the new code would show.
    if integration.stop_running_instance():
        print("  stopped the previously running copy")

    for path in integration.install_desktop_entry():
        print(f"  menu entry   {path}")
    trouble = integration.desktop_entry_problem()
    if trouble:
        print(f"  menu entry   note: {trouble}")
    else:
        print("  menu entry   showing in your application menu as “Tuckbox”")
    if integration.desktop_shortcut_path() is None:
        print("  desktop      no Desktop folder here, so no icon was put on "
              "it")
    else:
        print("  desktop      an icon is on your desktop too — delete it if "
              "you would rather not have one")

    if not args.no_autostart:
        for note in integration.enable_autostart():
            print(f"  autostart    {note}")

    settings = config.load_settings()
    accel = (args.shortcut or settings.get("shortcut") or "").strip()
    if accel and shortcuts.parse_accel(accel) is None:
        print(f"  shortcut     '{accel}' is not valid, so none was set")
        accel = ""
    settings["shortcut"] = accel
    config.save_settings(settings)

    ok = True
    if accel:
        ok, message = shortcuts.apply(accel)
        for line in message.splitlines():
            print(f"  shortcut     {line}")
    else:
        print("  shortcut     none yet — you pick it")

    print("  library      empty — yours to fill. "
          "'tuckbox seed' adds examples if you want a look.")

    from . import shell
    guess = os.environ.get("SHELL", "")
    name = Path(guess).name if guess else ""
    if name in shell.SNIPPETS:
        print(f"  terminal     for  tuckbox ?your search key  add this to "
              f"your {name} startup file:")
        print(f"               {shell.rc_line(name)}")
        if name == "fish":
            print("  terminal     and run this once, so a question mark is "
                  "an ordinary character:")
            print("               set -U fish_features qmark-noglob")
        print("  terminal     ./setup.py offers to do both for you.")

    print()
    if accel:
        print(f"  The shortcut is {shortcuts.pretty(accel)}.")
        print("  If nothing opens, that combination is already taken by")
        print("  your desktop. Pick another:")
    else:
        print("  No keyboard shortcut is set yet.")
        print("  Nothing is free on every desktop, so rather than picking")
        print("  one that quietly does nothing on your machine, Tuckbox")
        print("  leaves the choice to you:")
    print()
    print("      tuckbox shortcut '<Ctrl><Alt>space' --apply")
    print()
    print("  or open Preferences and press the keys you want.")

    notify.send(
        "Tuckbox is ready",
        f"Press {shortcuts.pretty(accel)} to open the picker." if accel
        else "Open Preferences to choose a keyboard shortcut.",
    )
    print()
    if accel:
        print(f"Done. Try {shortcuts.pretty(accel)} now. "
              "'tuckbox' opens the library either way.")
    else:
        print("Done. Run 'tuckbox' for the library, and set a shortcut "
              "when you want the picker on a key.")
    if not ok:
        print("One step needs you — see the shortcut note above.")
    return 0


def cmd_import_sheet(args) -> int:
    from . import sheets

    settings = config.load_settings()
    db = Database()

    try:
        mapping, sample = sheets.preview(args.path)
    except sheets.SheetError as exc:
        return _die(str(exc))

    print(f"Columns found: {', '.join(sorted(mapping))}")
    if sample:
        print("First rows:")
        for row in sample:
            print(f"  {row.get('key', ''):<28} "
                  f"{row.get('kind', 'text')}")
    print()
    print(f"Note: {sheets.IMAGE_WARNING}")
    print()

    if not args.yes:
        try:
            answer = input("Import these? [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return 1
        if answer not in ("y", "yes"):
            print("cancelled")
            return 1

    try:
        report = sheets.import_sheet(
            db, args.path, settings, overwrite=args.overwrite
        )
    except sheets.SheetError as exc:
        return _die(str(exc))

    print(report.summary())
    if report.new_kinds:
        print("New types created: " + ", ".join(report.new_kinds))
    for problem in report.problems[:10]:
        print(f"  {problem}")
    if report.skipped_duplicate and not args.overwrite:
        print("Pass --overwrite to replace the entries that already exist.")
    return 0


def cmd_sheet_template(args) -> int:
    from . import sheets

    try:
        written = sheets.write_template(args.path)
    except sheets.SheetError as exc:
        return _die(str(exc))
    print(f"wrote {written}")
    print(f"Fill it in, then:  tuckbox import-sheet {written}")
    print()
    print(sheets.IMAGE_WARNING)
    return 0


def cmd_hotkey(_args) -> int:
    print(HOTKEY_HELP)
    return 0


def cmd_resolve(args) -> int:
    """Print one entry for a shell function to put on the next prompt.

    Two lines out: what to do with it, then the text itself. Anything
    the user should read goes to stderr, so the shell can take stdout
    verbatim.
    """
    from . import shell

    settings = config.load_settings()
    db = Database()
    try:
        wanted = " ".join(args.query)
        entry = shell.resolve(db, wanted, settings)
    except shell.Ambiguous as exc:
        print(f"tuckbox: “{wanted}” matches several entries:",
              file=sys.stderr)
        for match in exc.matches[:8]:
            print(f"    {match.key}", file=sys.stderr)
        print("Type more of the key.", file=sys.stderr)
        return 2
    except shell.NotFound as exc:
        print(f"tuckbox: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()

    print(shell.mode_of(settings))
    sys.stdout.write(entry.body if entry.body.endswith("\n")
                     else entry.body + "\n")
    return 0


def cmd_shell_init(args) -> int:
    from . import shell

    try:
        sys.stdout.write(shell.snippet(args.shell))
    except ValueError as exc:
        print(f"tuckbox: {exc}", file=sys.stderr)
        return 1

    # On stderr, so it is read when run by hand and ignored when the
    # output is being sourced by the shell.
    # Only when run by hand. Sourced, stdout is a pipe while stderr is
    # still the terminal, and the note would print on every new shell.
    note = shell.NOTES.get(args.shell)
    if note and sys.stdout.isatty():
        print(f"\n{note}", file=sys.stderr)
    return 0


def cmd_doctor(_args) -> int:
    from . import clipboard, shortcuts

    print(f"Tuckbox {__version__} — environment check\n")

    session = clipboard.session_type()
    print(f"  session type        {session}")

    clip_tool = next(
        (t for t in ("wl-copy", "xclip", "xsel") if shutil.which(t)), None
    )
    print(f"  clipboard tool      {clip_tool or 'MISSING'}")

    paste = clipboard.paste_available()
    print(f"  paste backend       {paste or 'none (copy-only, which is fine)'}")
    trouble = clipboard.paste_problem()
    if trouble:
        print(f"                      {trouble}")

    try:
        import gi

        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk

        gtk_version = f"{Gtk.get_major_version()}.{Gtk.get_minor_version()}"
        print(f"  GTK4                {gtk_version}")
    except Exception as exc:  # noqa: BLE001
        print(f"  GTK4                MISSING ({exc})")

    from . import integration

    policy, focus_trouble = integration.focus_policy()
    if policy != "unknown":
        print(f"  picker focus        {policy}")
        if focus_trouble:
            print(f"                      {focus_trouble}")

    # The tray needs GTK. If that is what is broken, the rest of this
    # report is exactly what the user needs to see, so a failure here
    # must not take the whole thing down.
    try:
        from . import tray
    except Exception:  # noqa: BLE001
        tray = None

    state = integration.autostart_state()
    accel = (config.load_settings().get("shortcut") or "").strip()
    print(f"  shortcut            {shortcuts.pretty(accel) if accel else 'none set'}")
    from . import shell as _shell
    live = os.environ.get(_shell.MARKER) == "1"
    guess = Path(os.environ.get("SHELL", "")).name
    print("  terminal ?key       "
          + ("ready in this shell" if live
             else "NOT loaded in this shell"))
    if not live:
        if guess in _shell.SNIPPETS:
            print(f"                      open a new terminal, or run: "
                  f"{_shell.rc_line(guess)}")
        else:
            print("                      add the line from "
                  "'tuckbox shell-init <shell>' to your startup file")

    print()
    print("  application menu entry")
    for what, verdict in integration.desktop_report():
        print(f"    {verdict:<10} {what}")
    print("    (GNOME and KDE may need a log out and back in before a new")
    print("     entry shows up; 'tuckbox install-desktop' rewrites it.)")
    print()
    print(f"  starts at login     {'yes' if state.enabled else 'no'}")
    print(f"  tray host           "
          f"{'present' if tray and tray.watcher_present() else 'none found'}")

    db = Database()
    counts = db.kind_counts()
    total = sum(counts.values())
    print(f"  library             {config.DB_PATH} ({total} entries)")
    for kind, n in sorted(counts.items()):
        print(f"      {kind:<12} {n}")

    print()
    if not clip_tool:
        print("  -> Install wl-clipboard (Wayland) or xclip (X11). Required.")
    if not paste:
        print("  -> Optional: install wtype (wlroots) or ydotool (GNOME/KDE)")
        print("     only if you want auto-paste instead of pressing Ctrl+V.")
    if not state.enabled:
        print("  -> Run 'tuckbox autostart enable' to start it at login.")
    if tray is not None and not tray.watcher_present():
        print(f"  -> {tray.host_hint()}")
    if state.hint:
        print(f"  -> Compositor autostart line:  {state.hint}")
    return 0 if clip_tool else 1


def cmd_seed(_args) -> int:
    db = Database()
    n = seed_examples(db)
    print(f"added {n} example entries" if n else "library already has entries")
    return 0


# ----------------------------------------------------------------- parsing


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tuckbox",
        description="A searchable library of snippets, emoji, templates and "
                    "images, one hotkey away.",
    )
    parser.add_argument("--version", action="version",
                        version=f"Tuckbox {__version__}")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("open", help="open the library window (default)")
    sub.add_parser("pick", help="open the search picker")
    sub.add_parser("manage", help="alias for open")
    sub.add_parser("daemon", help="stay resident so the picker opens instantly")
    sub.add_parser("quit", help="stop the resident process")
    sub.add_parser(
        "restart", help="stop the running copy and start the installed one"
    ).set_defaults(func=cmd_restart)

    p_add = sub.add_parser("add", help="add an entry")
    p_add.add_argument("--key", required=True, help="e.g. emoji=laugh")
    p_add.add_argument("--kind", default="text",
                   help="text, emoji, image, command, template, or one "
                        "of your own")
    p_add.add_argument("--body", default="")
    p_add.add_argument("--file", help="read the body from a file, or load an image")
    p_add.add_argument("--note", default="",
                       help="what it is for, in your own words")
    p_add.add_argument("--tags", default="", help="comma separated")
    p_add.add_argument("--executable", action="store_true",
                       help="allow running it (commands only)")
    p_add.add_argument("--force", action="store_true", help="replace an existing key")
    p_add.set_defaults(func=cmd_add)

    p_list = sub.add_parser("list", help="list entries")
    p_list.add_argument("--kind")
    p_list.add_argument("--json", action="store_true")
    p_list.set_defaults(func=cmd_list)

    p_search = sub.add_parser("search", help="search entries")
    p_search.add_argument("query")
    p_search.add_argument("--limit", type=int, default=20)
    p_search.set_defaults(func=cmd_search)

    p_copy = sub.add_parser("copy", help="copy one entry to the clipboard")
    p_copy.add_argument("key")
    p_copy.add_argument("--paste", action="store_true", help="also send Ctrl+V")
    p_copy.add_argument("--terminal", action="store_true",
                        help="with --paste, send Ctrl+Shift+V")
    p_copy.set_defaults(func=cmd_copy)

    p_rm = sub.add_parser("rm", help="delete an entry by key")
    p_rm.add_argument("key")
    p_rm.set_defaults(func=cmd_rm)

    p_export = sub.add_parser("export", help="write your entries to a .tuckbox pack")
    p_export.add_argument("path")
    p_export.add_argument("--name")
    p_export.set_defaults(func=cmd_export)

    p_import = sub.add_parser("import", help="install a .tuckbox pack")
    p_import.add_argument("path")
    p_import.add_argument("--name", help="override the pack name")
    p_sheet = sub.add_parser(
        "import-sheet", help="load entries from a .csv or .xlsx spreadsheet"
    )
    p_sheet.add_argument("path")
    p_sheet.add_argument("--overwrite", action="store_true",
                         help="replace entries whose key already exists")
    p_sheet.add_argument("--yes", "-y", action="store_true",
                         help="skip the confirmation")
    p_sheet.set_defaults(func=cmd_import_sheet)

    p_tmpl = sub.add_parser(
        "sheet-template", help="write an example spreadsheet to fill in"
    )
    p_tmpl.add_argument("path", nargs="?", default="tuckbox-template.csv")
    p_tmpl.set_defaults(func=cmd_sheet_template)

    p_import.add_argument("--restore", action="store_true",
                          help="your own backup: keep the original keys "
                               "instead of namespacing them")
    p_import.set_defaults(func=cmd_import)

    p_auto = sub.add_parser("autostart", help="start tuckbox at login")
    p_auto.add_argument("action", choices=["enable", "disable", "status"],
                        nargs="?", default="status")
    p_auto.set_defaults(func=cmd_autostart)

    sub.add_parser(
        "install-desktop", help="add tuckbox to the application menu"
    ).set_defaults(func=cmd_install_desktop)

    p_un = sub.add_parser(
        "uninstall",
        help="remove tuckbox from this machine (everything, library included)",
    )
    p_un.add_argument("--keep-library", action="store_true",
                      help="keep your snippets instead of deleting them")
    p_un.add_argument("--no-backup", action="store_true",
                      help="skip the backup pack written before deleting")
    p_un.add_argument("--keep-package", action="store_true",
                      help="leave the installed package in place")
    p_un.add_argument("--yes", "-y", action="store_true", help="skip the prompt")
    p_un.set_defaults(func=cmd_uninstall)

    p_sc = sub.add_parser("shortcut", help="show or set the global shortcut")
    p_sc.add_argument("accel", nargs="?",
                      help="GTK accelerator, e.g. '<Super>space'")
    p_sc.add_argument("--apply", action="store_true",
                      help="bind it with the desktop straight away")
    p_sc.set_defaults(func=cmd_shortcut)

    p_setup = sub.add_parser(
        "setup", help="menu entry, autostart and shortcut, all at once"
    )
    p_setup.add_argument("--shortcut", help="GTK accelerator to bind")
    p_setup.add_argument("--no-autostart", action="store_true")
    p_setup.set_defaults(func=cmd_setup)

    sub.add_parser("hotkey", help="how to bind the picker").set_defaults(
        func=cmd_hotkey
    )
    p_resolve = sub.add_parser(
        "resolve", help="print one entry for the shell function"
    )
    p_resolve.add_argument("query", nargs="+",
                           help="the key, which may be a whole phrase")
    p_resolve.set_defaults(func=cmd_resolve)

    p_shell = sub.add_parser(
        "shell-init", help="print the shell function for ?key lookups"
    )
    p_shell.add_argument("shell", choices=["bash", "fish", "zsh"])
    p_shell.set_defaults(func=cmd_shell_init)

    sub.add_parser("doctor", help="check the environment").set_defaults(
        func=cmd_doctor
    )
    sub.add_parser("seed", help="add the example entries").set_defaults(
        func=cmd_seed
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    command = argv[0] if argv else "open"

    if command in RESTART_COMMANDS:
        return cmd_restart(None)

    if command in GUI_COMMANDS or not argv:
        try:
            from .app import TuckboxApp
        except (ImportError, ValueError) as exc:
            return _die(
                f"GTK4 is not available ({exc}).\n"
                "  Debian/Ubuntu: sudo apt install python3-gi gir1.2-gtk-4.0\n"
                "  Fedora:        sudo dnf install python3-gobject gtk4\n"
                "  Arch:          sudo pacman -S python-gobject gtk4\n"
                "Headless commands (add, list, copy, doctor) work without it."
            )
        app = TuckboxApp()
        return app.run([sys.argv[0] if sys.argv else "tuckbox", *argv])

    try:
        from . import integration

        integration.ensure_desktop_entry()
    except Exception:  # noqa: BLE001 - never block a command over a menu entry
        pass

    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 1

    try:
        return args.func(args)
    except BrokenPipeError:
        # Something downstream closed early - `tuckbox list | head`. Exit
        # quietly instead of spewing a traceback, and redirect stdout to
        # devnull so the interpreter's own flush at exit stays silent too.
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
        except OSError:
            pass
        return 0
    except KeyboardInterrupt:
        print()
        return 130


if __name__ == "__main__":
    sys.exit(main())
