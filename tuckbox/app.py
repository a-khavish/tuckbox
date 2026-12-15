"""The resident GTK application.

One process serves both windows and the tray. It is single-instance, so
running `tuckbox` again tells the existing process to show itself - which
is why the second press feels instant while the first pays for Python and
GTK starting up.
"""

from __future__ import annotations

from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from . import config, kinds  # noqa: E402
from .db import Database  # noqa: E402


def _load_css_text(provider: Gtk.CssProvider, text: str) -> bool:
    data = text.encode("utf-8")
    for attempt in (
        lambda: provider.load_from_string(text),
        lambda: provider.load_from_data(data, -1),
        lambda: provider.load_from_data(data),
    ):
        try:
            attempt()
            return True
        except (AttributeError, TypeError, GLib.Error):
            continue
    return False


class TuckboxApp(Gtk.Application):
    def __init__(self, db_path: str | None = None):
        super().__init__(
            application_id=config.APP_ID,
            flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        self._db_path = db_path
        self.db: Database | None = None
        self.settings: dict = {}
        self._picker = None
        self._manager = None
        self._held = False
        self._tray = None
        self._portal = None
        self._kind_provider = None

    # ------------------------------------------------------------- startup

    def do_startup(self) -> None:
        Gtk.Application.do_startup(self)

        self.settings = config.load_settings()
        self.db = Database(self._db_path)

        self._apply_theme()
        self._load_styles()
        self.refresh_kind_styles()

        # Wheels have no post-install hook, so the launcher is created the
        # first time the app runs. Cheap, idempotent, and never fatal.
        try:
            from . import integration

            integration.ensure_desktop_entry()
        except Exception:  # noqa: BLE001 - a menu entry is never worth a crash
            pass

    def do_shutdown(self) -> None:
        self._stop_tray()
        if self.db is not None:
            self.db.close()
        Gtk.Application.do_shutdown(self)

    # --------------------------------------------------------------- theme

    # Above GTK_STYLE_PROVIDER_PRIORITY_USER (800). A user stylesheet at
    # ~/.config/gtk-4.0/gtk.css loads at 800 and would otherwise repaint our
    # focus rings and selections in the distribution's accent colour -
    # Ubuntu's Yaru is orange.
    CSS_PRIORITY = Gtk.STYLE_PROVIDER_PRIORITY_USER + 10

    @staticmethod
    def _apply_theme() -> None:
        """Tuckbox looks the same everywhere, whatever the desktop uses."""
        gtk_settings = Gtk.Settings.get_default()
        if gtk_settings is None:
            return
        gtk_settings.set_property("gtk-application-prefer-dark-theme", True)
        # Stock Adwaita is the predictable base our stylesheet is written
        # against; a distribution theme would bring its own accent along.
        try:
            gtk_settings.set_property("gtk-theme-name", "Adwaita")
        except (TypeError, ValueError):
            pass

    def _load_styles(self) -> None:
        display = Gdk.Display.get_default()
        if display is None:
            return
        try:
            text = Path(__file__).with_name("style.css").read_text("utf-8")
        except OSError:
            return
        provider = Gtk.CssProvider()
        if _load_css_text(provider, text):
            Gtk.StyleContext.add_provider_for_display(
                display, provider, self.CSS_PRIORITY
            )

    def refresh_pickers(self) -> None:
        """Drop cached icon textures so a changed icon shows immediately."""
        try:
            from . import ui_icons

            ui_icons.forget()
        except Exception:  # noqa: BLE001 - never let a repaint break a save
            pass
        self.library_changed()

    def library_changed(self) -> None:
        """Entries or types changed: make every open window agree.

        Called after any edit in the library, so the picker never shows a
        snippet that was renamed or deleted a moment ago.
        """
        if self._picker is not None and self._picker.get_visible():
            self._picker.reload_in_place()

    def show_entry_in_library(self, key: str) -> None:
        """Open the library focused on one entry, from the picker."""
        window = self.manager()
        window.reload()
        window.present()
        window.reveal_entry(key)

    def refresh_kind_styles(self) -> None:
        """Re-emit the per-type chip colours, including any new custom type."""
        display = Gdk.Display.get_default()
        if display is None or self.db is None:
            return
        known = kinds.all_kinds(self.settings, list(self.db.kind_counts()))
        provider = Gtk.CssProvider()
        if not _load_css_text(provider, kinds.css_for_kinds(known)):
            return
        if self._kind_provider is not None:
            Gtk.StyleContext.remove_provider_for_display(
                display, self._kind_provider
            )
        Gtk.StyleContext.add_provider_for_display(
            display, provider, self.CSS_PRIORITY + 1
        )
        self._kind_provider = provider

    # -------------------------------------------------------------- windows

    def _stay_resident(self) -> None:
        if not self._held:
            self.hold()
            self._held = True
        self._start_tray()
        self._start_portal_shortcut()

    def picker(self):
        """A picker window that has never been mapped before.

        Re-showing a window Wayland has already seen is the one case a
        compositor will not raise. GTK asks for focus through the
        xdg-activation protocol, and for a surface that was mapped and
        then hidden that request fails: GNOME puts "Tuckbox is ready" in
        the message tray instead of bringing the window forward, which
        is exactly no use for something summoned by a hotkey.

        A window being mapped for the first time is treated differently —
        that is an app opening, and compositors focus it under their
        default policy. So each summoning builds a new window and the old
        one is thrown away. It costs a few milliseconds and nothing else;
        open() reloaded and cleared everything anyway.
        """
        from .ui_picker import PickerWindow

        old, self._picker = self._picker, None
        if old is not None:
            old.destroy()
        self._picker = PickerWindow(self, self.db, self.settings)
        return self._picker

    def manager(self):
        if self._manager is None:
            from .ui_manager import ManagerWindow

            self._manager = ManagerWindow(self, self.db, self.settings)
            self._manager.connect("close-request", self._on_manager_close)
        return self._manager

    def _on_manager_close(self, window) -> bool:
        """Close means hide, unless the user asked for it to mean quit."""
        if self.settings.get("close_to_tray", True):
            window.set_visible(False)
            return True  # handled: do not destroy
        self.quit_everything()
        return True

    def show_picker(self) -> None:
        self._stay_resident()
        self.picker().open()

    def show_manager(self) -> None:
        self._stay_resident()
        window = self.manager()
        window.reload()
        window.present()

    # ----------------------------------------------------------------- tray

    def _start_tray(self) -> None:
        if self._tray is not None or not self.settings.get("show_tray", True):
            return
        from .tray import TrayIcon

        tray = TrayIcon(
            on_activate=self.show_picker,
            on_manage=self.show_manager,
            on_quit=self.quit_everything,
        )
        if tray.start():
            self._tray = tray

    def _stop_tray(self) -> None:
        if self._tray is not None:
            self._tray.stop()
            self._tray = None

    def apply_tray_setting(self) -> None:
        if self.settings.get("show_tray", True):
            if self._held:
                self._start_tray()
        else:
            self._stop_tray()

    def tray_status(self) -> str:
        from .tray import host_hint

        if not self.settings.get("show_tray", True):
            return "Tray icon turned off."
        if self._tray is None:
            return "Tray icon starts with the background process. " + host_hint()
        if self._tray.registered:
            return "Tray icon is showing."
        return f"Tray icon not shown — {self._tray.last_error or host_hint()}"

    # ------------------------------------------------------------- shortcut

    def _start_portal_shortcut(self) -> None:
        """Bind the hotkey through the desktop portal, where there is one."""
        if self._portal is not None:
            return
        from . import shortcuts

        if not shortcuts.portal_available():
            return
        portal = shortcuts.PortalShortcuts(lambda _id: self.show_picker())
        if not portal.start():
            return
        self._portal = portal

        def bind_when_ready():
            if portal.session is None:
                return True  # session handshake still in flight
            accel = (self.settings.get("shortcut") or "").strip()
            if accel:
                portal.bind(accel)
            return False

        GLib.timeout_add(400, bind_when_ready)

    def rebind_shortcut(self) -> None:
        accel = (self.settings.get("shortcut") or "").strip()
        if accel and self._portal is not None \
                and self._portal.session is not None:
            self._portal.bind(accel)

    # ------------------------------------------------------------ lifecycle

    def quit_everything(self) -> None:
        self._stop_tray()
        if self._held:
            self.release()
            self._held = False
        self.quit()

    # ------------------------------------------------------------ dispatch

    def do_activate(self) -> None:
        self.show_manager()

    def do_command_line(self, command_line) -> int:
        argv = list(command_line.get_arguments())[1:]
        command = argv[0] if argv else "open"

        if command == "daemon":
            self._stay_resident()
            return 0
        if command == "pick":
            self.show_picker()
            return 0
        if command == "quit":
            self.quit_everything()
            return 0

        # Bare `tuckbox`, or `tuckbox manage`: the library window.
        self.show_manager()
        return 0
