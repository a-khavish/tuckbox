"""The hotkey picker: a small window with a search box.

Opens on the global shortcut, filters as you type, and puts the chosen
entry on the clipboard. The window is hidden rather than destroyed so that
every subsequent press is instant.

It has no system title bar, so the top strip is a Gtk.WindowHandle - that
is what makes an undecorated window draggable - with a close button beside
it for anyone who would rather click than press Escape.
"""

from __future__ import annotations

import re
import shlex
import subprocess

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from . import __version__, clipboard, config, kinds, ui_icons  # noqa: E402
from .db import Entry  # noqa: E402
from .search import search  # noqa: E402

_PLACEHOLDER = re.compile(r"\{\{\s*\w+\s*\}\}")


class PickerWindow(Gtk.ApplicationWindow):
    def __init__(self, app, db, settings: dict):
        super().__init__(application=app, title="Tuckbox")
        self.db = db
        self.settings = settings
        self._entries: list[Entry] = []
        self._rows: list[Gtk.ListBoxRow] = []
        self._armed_exec: int | None = None
        self._status_timer: int | None = None
        self._kind_filter: str | None = None
        self._filter_buttons: dict = {}
        self._building_filters = False

        self.set_decorated(False)
        self.set_hide_on_close(True)
        self._as_overlay()
        self.set_default_size(720, 520)
        # Any smaller and the filter chips and result rows start clipping.
        self.set_size_request(620, 430)
        self.add_css_class("tb-picker")

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        root.add_css_class("picker-root")
        self.set_child(root)

        chrome = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        chrome.add_css_class("picker-chrome")
        chrome.append(self._build_titlebar())

        self.entry = Gtk.SearchEntry()
        self.entry.set_placeholder_text(
            "Search your entries — a word, or a whole phrase"
        )
        self.entry.add_css_class("picker-search")
        self.entry.connect("search-changed", self._on_query_changed)
        self.entry.connect("activate", lambda *_: self._activate_selected(False))
        chrome.append(self.entry)

        chrome.append(self._build_filter_bar())
        root.append(chrome)

        self.scroller = Gtk.ScrolledWindow()
        self.scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroller.set_vexpand(True)
        root.append(self.scroller)

        self.listbox = Gtk.ListBox()
        self.listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.listbox.add_css_class("picker-list")
        self.listbox.connect("row-activated", self._on_row_activated)
        self.scroller.set_child(self.listbox)

        self.empty = Gtk.Label(label="Nothing matches.")
        self.empty.add_css_class("picker-empty")
        self.empty.set_visible(False)
        root.append(self.empty)

        self.status = Gtk.Label(xalign=0.0)
        self.status.add_css_class("picker-status")
        self.status.set_use_markup(True)
        root.append(self.status)
        self._set_hint()

        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)

    # -------------------------------------------------------------- chrome

    def _build_titlebar(self) -> Gtk.Widget:
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bar.add_css_class("picker-titlebar")

        brand = Gtk.Label(label="Tuckbox", xalign=0.0)
        brand.add_css_class("picker-brand")
        bar.append(brand)

        version = Gtk.Label(label=__version__, xalign=0.0)
        version.add_css_class("picker-version")
        bar.append(version)

        hint = Gtk.Label(label="drag to move", xalign=0.0)
        hint.add_css_class("picker-drag-hint")
        hint.set_hexpand(True)
        bar.append(hint)

        # A WindowHandle is what lets an undecorated window be dragged.
        handle = Gtk.WindowHandle()
        handle.set_hexpand(True)
        handle.set_child(bar)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        row.append(handle)

        close = Gtk.Button(label="✕")
        close.add_css_class("picker-close")
        close.set_valign(Gtk.Align.CENTER)
        close.set_margin_end(8)
        close.set_margin_top(6)
        close.set_tooltip_text("Close (Esc)")
        close.connect("clicked", lambda *_: self.set_visible(False))
        row.append(close)
        return row

    def _build_filter_bar(self) -> Gtk.Widget:
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        column.add_css_class("filter-bars")

        # A FlowBox, not a scrolling row: past five or six types the row
        # runs off the edge, and a row that scrolls with no scrollbar hides
        # types where nobody will look for them. Wrapping costs a little
        # height and keeps every type visible.
        self.filter_box = Gtk.FlowBox()
        self.filter_box.set_selection_mode(Gtk.SelectionMode.NONE)
        self.filter_box.set_homogeneous(False)
        self.filter_box.set_max_children_per_line(30)
        self.filter_box.set_row_spacing(8)
        self.filter_box.set_column_spacing(8)
        self.filter_box.add_css_class("filter-bar")
        column.append(self.filter_box)

        scope = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        scope.add_css_class("scope-bar")
        caption = Gtk.Label(label="Look in", xalign=0.0)
        caption.add_css_class("scope-caption")
        scope.append(caption)
        self.scope_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                                 spacing=8)
        scope.append(self.scope_box)
        column.append(scope)
        self._scope_buttons = {}
        return column

    def _rebuild_filters(self) -> None:
        """One chip per type actually present, plus All."""
        child = self.filter_box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.filter_box.remove(child)
            child = nxt

        present = self.db.kind_counts()
        order = [k for k in kinds.all_kinds(self.settings, list(present))
                 if present.get(k)]

        self._filter_buttons = {}
        self._build_scope_row()
        first: Gtk.ToggleButton | None = None

        labelled = [(None, "All")] + [(k, kinds.label(k)) for k in order]
        for key, text in labelled:
            button = Gtk.ToggleButton()
            if key is None:
                button.set_label(f"📚  {text}")
            else:
                button.set_child(
                    ui_icons.chip_content(key, self.settings, text)
                )
            button.add_css_class("filter-chip")
            if first is None:
                first = button
            else:
                button.set_group(first)
            button.set_active(key == self._kind_filter)
            button.connect("toggled", self._on_filter_toggled, key)
            self.filter_box.append(button)
            self._filter_buttons[key] = button

        if self._kind_filter not in self._filter_buttons and first is not None:
            self._kind_filter = None
            first.set_active(True)

    SCOPES = (("key", "Search key"), ("tags", "Keywords"), ("kind", "Type"))

    def _build_scope_row(self) -> None:
        """Buttons for which part of an entry the search looks at."""
        if getattr(self, "_scope_buttons", None):
            return
        self._scope_buttons = {}
        chosen = set(self.settings.get("search_fields") or ())
        for field, text in self.SCOPES:
            button = Gtk.ToggleButton(label=text)
            button.add_css_class("scope-chip")
            button.set_active(not chosen or field in chosen)
            button.set_tooltip_text(f"Look in the {text.lower()}")
            button.connect("toggled", self._on_scope_toggled, field)
            self.scope_box.append(button)
            self._scope_buttons[field] = button

    def _search_fields(self) -> tuple[str, ...]:
        picked = tuple(f for f, _ in self.SCOPES
                       if self._scope_buttons[f].get_active())
        return picked or tuple(f for f, _ in self.SCOPES)

    def _on_scope_toggled(self, button, field: str) -> None:
        if not any(b.get_active() for b in self._scope_buttons.values()):
            # Searching nothing finds nothing, so the last one stays on.
            button.set_active(True)
            self._set_status("Keep at least one of these on.", level="warn")
            return
        self.settings["search_fields"] = list(self._search_fields())
        config.save_settings(self.settings)
        on = [t for f, t in self.SCOPES
              if self._scope_buttons[f].get_active()]
        self._set_status("Searching " + ", ".join(on).lower() + ".",
                         level="info")
        self._refresh(self.entry.get_text())

    def _on_filter_toggled(self, button, key) -> None:
        if self._building_filters or not button.get_active():
            return
        self._kind_filter = key
        self._refresh(self.entry.get_text())
        self.entry.grab_focus()

    # ------------------------------------------------------------ lifecycle

    def _as_overlay(self) -> None:
        """Ask the compositor to put this window above everything.

        Wayland has no "keep above" for ordinary windows — stacking is
        between you and the compositor, by design. The one protocol that
        does grant it is layer-shell, which wlroots compositors (Sway,
        Hyprland, Wayfire) implement and GNOME and KDE do not. Where it
        is there, the picker becomes an overlay surface that no window
        can cover and that takes the keyboard outright; where it is not,
        this does nothing and we fall back to presenting a fresh window
        (see TuckboxApp.show_picker).
        """
        try:
            import gi

            gi.require_version("Gtk4LayerShell", "1.0")
            from gi.repository import Gtk4LayerShell as layer
        except (ImportError, ValueError):
            return
        try:
            if not layer.is_supported():
                return
            layer.init_for_window(self)
            layer.set_layer(self, layer.Layer.OVERLAY)
            layer.set_keyboard_mode(self, layer.KeyboardMode.EXCLUSIVE)
        except Exception:
            # Not worth taking the picker down over a stacking hint.
            return

    def open(self) -> None:
        """Show the picker fresh: reloaded, cleared, focused."""
        self._entries = self.db.all_entries()
        self._armed_exec = None
        self._building_filters = True
        self._rebuild_filters()
        self._building_filters = False
        self.entry.set_text("")
        self._refresh("")
        self._set_hint()
        self.present()
        self.entry.grab_focus()

    def reload_in_place(self) -> None:
        """Pick up library changes while the window stays open."""
        query = self.entry.get_text()
        self._entries = self.db.all_entries()
        self._building_filters = True
        self._rebuild_filters()
        self._building_filters = False
        self._refresh(query)

    def _set_hint(self) -> None:
        """Key names in bold, so Escape is visibly an option."""
        bits = [
            "<b>↵</b>  copy",
            "<b>⇧ ↵</b>  alternate",
            "<b>right-click</b>  more",
            "<b>Esc</b>  close",
        ]
        if self.settings.get("auto_paste"):
            bits.insert(1, "auto-paste on")
        for css in ("status-success", "status-error", "status-warn",
                    "status-info"):
            self.status.remove_css_class(css)
        self.status.set_markup("   ·   ".join(bits))

    # -------------------------------------------------------------- results

    def _clear_list(self) -> None:
        child = self.listbox.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.listbox.remove(child)
            child = nxt
        self._rows = []

    def _refresh(self, query: str) -> None:
        limit = int(self.settings.get("max_results", 40))

        self._clear_list()

        names = {k: kinds.label(k)
                 for k in kinds.all_kinds(self.settings,
                                          list(self.db.kind_counts()))}
        hits = search(
            self._entries, query, limit=limit,
            kinds={self._kind_filter} if self._kind_filter else None,
            fields=self._search_fields(), kind_names=names,
        )
        for entry in hits:
            row = self._build_row(entry)
            self.listbox.append(row)
            self._rows.append(row)
        self.empty.set_text("Nothing matches.")

        has_hits = bool(self._rows)
        self.scroller.set_visible(has_hits)
        self.empty.set_visible(not has_hits)
        if has_hits:
            self.listbox.select_row(self._rows[0])

    def _build_row(self, entry: Entry) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row.entry = entry  # noqa: B010 - convenient handle for callbacks

        line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        line.add_css_class("picker-row")

        body = entry.body.strip()
        # Show the emoji itself, but only when it fits the column; kaomoji
        # like (≧▽≦) fall back to the type's glyph.
        inline = entry.kind == "emoji" and len(body) <= 3
        if inline:
            glyph = Gtk.Label(label=body)
            glyph.add_css_class("row-glyph")
        else:
            glyph = ui_icons.icon_widget(entry.kind, self.settings, size=22)
        glyph.add_css_class(f"glyph-{kinds.slug(entry.kind) or 'x'}")
        glyph.set_size_request(34, -1)
        line.append(glyph)

        text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text_box.set_hexpand(True)

        title = Gtk.Label(label=entry.display, xalign=0.0)
        title.add_css_class("row-title")
        title.set_ellipsize(Pango.EllipsizeMode.END)
        text_box.append(title)

        sub = Gtk.Label(label=entry.subtitle(), xalign=0.0)
        sub.add_css_class("row-sub")
        sub.set_ellipsize(Pango.EllipsizeMode.END)
        text_box.append(sub)
        line.append(text_box)

        meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        meta.set_valign(Gtk.Align.CENTER)

        chip = Gtk.Label(label=kinds.label(entry.kind))
        chip.add_css_class("row-chip")
        chip.add_css_class(f"chip-{kinds.slug(entry.kind) or 'x'}")
        chip.set_halign(Gtk.Align.END)
        meta.append(chip)

        if self.settings.get("show_dates", True) and entry.created_text():
            when = Gtk.Label(label=entry.created_text("%d %b %Y"), xalign=1.0)
            when.add_css_class("row-date")
            meta.append(when)
        line.append(meta)

        if entry.pack:
            pack_chip = Gtk.Label(label=entry.pack)
            pack_chip.add_css_class("row-chip")
            pack_chip.add_css_class("chip-pack")
            pack_chip.set_valign(Gtk.Align.CENTER)
            line.append(pack_chip)

        row.set_child(line)

        # Right-click opens the row's own menu.
        menu = Gtk.GestureClick()
        menu.set_button(3)
        menu.connect("pressed", self._on_row_menu, row)
        row.add_controller(menu)
        return row

    # ----------------------------------------------------------- row menu

    def _on_row_menu(self, gesture, _n_press, pos_x, pos_y, row) -> None:
        entry = getattr(row, "entry", None)
        if entry is None:
            return
        self.listbox.select_row(row)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.add_css_class("row-menu")

        heading = Gtk.Label(label=entry.display, xalign=0.0)
        heading.add_css_class("row-menu-title")
        heading.set_ellipsize(Pango.EllipsizeMode.END)
        box.append(heading)

        popover = Gtk.Popover()
        popover.set_child(box)
        popover.set_has_arrow(True)
        popover.set_position(Gtk.PositionType.BOTTOM)
        popover.set_parent(row)
        popover.set_pointing_to(Gdk.Rectangle(x=int(pos_x), y=int(pos_y),
                                              width=1, height=1))

        def item(label, handler):
            button = Gtk.Button(label=label)
            button.add_css_class("row-menu-item")
            button.connect("clicked", lambda *_: (popover.popdown(), handler()))
            box.append(button)

        item("Copy", lambda: self._use(entry, alternate=False))
        if entry.blob:
            item("Copy as file reference",
                 lambda: self._use(entry, alternate=True))
        item("Show more information", lambda: self._show_in_library(entry))

        popover.connect("closed", lambda pop: pop.unparent())
        popover.popup()
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)

    def _show_in_library(self, entry) -> None:
        """Open the library on this entry."""
        app = self.get_application()
        if not hasattr(app, "show_entry_in_library"):
            self._set_status("⚠  The library window is not available.")
            return
        self.set_visible(False)
        app.show_entry_in_library(entry.key)

    # --------------------------------------------------------------- events

    def _on_query_changed(self, entry) -> None:
        if self._building_filters:
            return
        self._armed_exec = None
        self._refresh(entry.get_text())

    def _on_row_activated(self, _listbox, row) -> None:
        self._use(row.entry, alternate=False)

    def _move(self, delta: int) -> None:
        if not self._rows:
            return
        current = self.listbox.get_selected_row()
        index = current.get_index() if current else -1
        index = max(0, min(len(self._rows) - 1, index + delta))
        row = self._rows[index]
        self.listbox.select_row(row)
        row.grab_focus()
        self.entry.grab_focus()

    def _activate_selected(self, alternate: bool) -> None:
        row = self.listbox.get_selected_row()
        if row is None and self._rows:
            row = self._rows[0]
        if row is None:
            return
        self._use(row.entry, alternate=alternate)

    def _on_key(self, _ctrl, keyval, _code, state) -> bool:
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)

        if keyval == Gdk.KEY_Escape:
            self.set_visible(False)
            return True
        if keyval in (Gdk.KEY_Down, Gdk.KEY_Tab):
            self._move(1)
            return True
        if keyval in (Gdk.KEY_Up, Gdk.KEY_ISO_Left_Tab):
            self._move(-1)
            return True
        if keyval == Gdk.KEY_Page_Down:
            self._move(8)
            return True
        if keyval == Gdk.KEY_Page_Up:
            self._move(-8)
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._activate_selected(alternate=shift)
            return True
        return False

    # --------------------------------------------------------------- action

    def _use(self, entry: Entry, alternate: bool) -> None:
        try:
            note = self._deliver(entry, alternate)
        except Exception as exc:  # noqa: BLE001 - surface anything in-UI
            self._set_status(f"⚠  {exc}", sticky=True)
            return

        if note is None:
            return  # armed, waiting for confirmation - not a use yet

        if entry.id is not None:
            self.db.bump_use(entry.id)

        if self.settings.get("close_on_select", True):
            self.set_visible(False)
            self._maybe_paste(entry)
        else:
            self._set_status(note)
            self._entries = self.db.all_entries()

    def _deliver(self, entry: Entry, alternate: bool) -> str | None:
        """Do the thing. Returns a status note, or None if waiting to confirm."""
        if entry.kind == "command" and alternate and entry.exec_ok:
            if self._armed_exec != entry.id:
                self._armed_exec = entry.id
                self._set_status(
                    f"⚠  press ⇧↵ again to run:  {entry.body}", sticky=True
                )
                return None
            self._armed_exec = None
            self._run_command(entry.body)
            return f"Ran {entry.display}"

        # What the entry holds decides this, not what type it is filed
        # under: any type may hold a file.
        if entry.blob:
            mime = entry.mime or "application/octet-stream"
            if alternate or not mime.startswith("image/"):
                clipboard.copy_image_as_file(entry.blob, mime, entry.key)
                return f"Copied {entry.display} as a file reference"
            clipboard.copy_image(entry.blob, mime)
            return f"Copied {entry.display}"

        clipboard.copy_text(entry.body)
        if _PLACEHOLDER.search(entry.body):
            return f"Copied {entry.display} — fill in the {{{{…}}}} fields"
        return f"Copied {entry.display}"

    def _maybe_paste(self, entry: Entry) -> None:
        if not self.settings.get("auto_paste"):
            return
        if entry.blob:
            return  # pasting file bytes by keystroke is unreliable

        def later():
            try:
                clipboard.send_paste(
                    shift=bool(self.settings.get("paste_terminal_style")),
                    delay_ms=0,
                )
            except clipboard.ClipboardError as exc:
                # The picker is hidden by now, so there is nowhere on
                # screen to say this. Staying silent would look like the
                # entry simply did not arrive.
                from . import notify
                notify.send("Tuckbox could not paste",
                            f"{exc}  It is on your clipboard — press "
                            "Ctrl+V.")
            return False

        GLib.timeout_add(int(self.settings.get("paste_delay_ms", 80)), later)

    @staticmethod
    def _run_command(command: str) -> None:
        try:
            args = shlex.split(command)
        except ValueError:
            args = None
        if args:
            subprocess.Popen(
                args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        else:
            subprocess.Popen(
                command, shell=True, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True,
            )

    # --------------------------------------------------------------- status

    def _set_status(self, text: str, sticky: bool = False,
                    level: str | None = None) -> None:
        if level is None:
            level = "error" if text.lstrip().startswith("⚠") else "success"
        clean = text.lstrip()
        for prefix in ("⚠", "✓", "✗"):
            if clean.startswith(prefix):
                clean = clean[len(prefix):].lstrip()

        mark = {"success": "✓", "error": "✗", "warn": "⚠"}.get(level, "›")
        for css in ("status-success", "status-error", "status-warn",
                    "status-info"):
            self.status.remove_css_class(css)
        self.status.add_css_class(f"status-{level}")
        self.status.set_text(f"{mark}  {clean}")
        if self._status_timer is not None:
            GLib.source_remove(self._status_timer)
            self._status_timer = None
        if sticky:
            return

        def reset():
            self._set_hint()
            self._status_timer = None
            return False

        self._status_timer = GLib.timeout_add(2500, reset)
