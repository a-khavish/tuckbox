"""The library window: where entries are defined.

Three panes. Left is sections (everything, each type, each installed pack,
preferences). Middle is the list with its own sort order. Right is either
the entry editor or the preferences page - which one is showing is tracked
explicitly, so clicking a type after visiting preferences always lands you
back on the editor.
"""

from __future__ import annotations

import mimetypes
import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from . import (  # noqa: E402
    clipboard, config, integration, kinds, packs, shortcuts, ui_files,
    ui_icons,
)
from . import __version__  # noqa: E402
from .db import Database, Entry, format_size  # noqa: E402
from .search import search  # noqa: E402

CONTENT_HINTS = {
    "text": "The text that gets copied.",
    "emoji": "The emoji or kaomoji itself, e.g.  😂  or  ¯\\_(ツ)_/¯",
    "image": "Pick an image file. The bytes are stored in the library.",
    "command": "The command line. Copied by default; run only if you allow it.",
    "template": "Use {{name}} for fields you fill in after pasting.",
}
MAX_FILE_BYTES = 20 * 1024 * 1024

DEFAULT_HINT = "What gets copied when you pick this entry."


class ManagerWindow(Gtk.ApplicationWindow):
    def __init__(self, app, db, settings: dict):
        super().__init__(application=app, title="Tuckbox — library")
        self.db = db
        self.settings = settings

        self.current: Entry | None = None
        self.section: tuple[str, str | None] = ("all", None)
        self.view = "editor"
        self._rows: list[Gtk.ListBoxRow] = []
        self._kind_choices: list[str] = []
        self._pending_blob: bytes | None = None
        self._pending_mime: str | None = None
        self._delete_armed = False
        self._uninstall_armed = False
        self._capturing_shortcut = False
        self._overwrite_armed: str | None = None
        self._sheet_armed: str | None = None
        self._sheet_path: str | None = None
        self._pending_action = None
        self._pending_revert = None
        self._bulk_armed = False
        self._delete_mode = None
        self._pending_delete = None
        self._pending_accel = (settings.get("shortcut") or "").strip()
        self._loading = False

        self.set_default_size(1400, 860)
        # Below this the toolbars start eating their own labels — the
        # selection counts and the delete buttons need room to be read.
        self.set_size_request(1180, 720)
        self.set_hide_on_close(True)

        self._build_header()

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.set_child(outer)

        body = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        body.set_vexpand(True)
        body.set_position(250)
        outer.append(body)
        body.set_start_child(self._build_sidebar())
        body.set_resize_start_child(False)
        body.set_shrink_start_child(False)
        body.set_shrink_end_child(False)

        inner = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        inner.set_position(540)
        inner.set_shrink_start_child(False)
        inner.set_shrink_end_child(False)
        inner.set_start_child(self._build_list_pane())
        inner.set_end_child(self._build_right_pane())
        body.set_end_child(inner)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        footer.add_css_class("manager-status")

        self.status_mark = Gtk.Label(label="")
        self.status_mark.add_css_class("status-mark")
        footer.append(self.status_mark)

        self.status = Gtk.Label(xalign=0.0)
        self.status.add_css_class("status-text")
        self.status.set_hexpand(True)
        self.status.set_ellipsize(Pango.EllipsizeMode.END)
        footer.append(self.status)

        version = Gtk.Label(label=f"Tuckbox {__version__}")
        version.add_css_class("version-badge")
        version.set_tooltip_text("Tuckbox version")
        footer.append(version)
        outer.append(footer)

        self.reload()
        # Land focus on the list rather than the first control, so the
        # window does not open with a focus ring sitting on the sort menu.
        GLib.idle_add(self._focus_list)

    def _focus_list(self) -> bool:
        if self._rows:
            self.entry_list.grab_focus()
        else:
            self.filter_entry.grab_focus()
        return False

    # --------------------------------------------------------------- header

    def _build_header(self) -> None:
        header = Gtk.HeaderBar()
        self.set_titlebar(header)

        new_btn = Gtk.Button(label="New entry")
        new_btn.add_css_class("suggested-action")
        new_btn.connect("clicked", lambda *_: self.new_entry())
        header.pack_start(new_btn)

        self.filter_entry = Gtk.SearchEntry()
        self.filter_entry.set_placeholder_text("Search keys, keywords, types…")
        self.filter_entry.set_size_request(230, -1)
        self.filter_entry.connect("search-changed", self._on_filter_changed)
        header.pack_start(self.filter_entry)

        import_btn = Gtk.Button(label="Import")
        import_btn.set_tooltip_text("Install a .tuckbox pack")
        import_btn.connect("clicked", lambda *_: self._choose_pack_to_import())
        header.pack_end(import_btn)

        sheet_btn = Gtk.Button(label="From sheet")
        sheet_btn.set_tooltip_text(
            "Load entries from a .csv or .xlsx spreadsheet (text only)"
        )
        sheet_btn.connect("clicked", lambda *_: self._choose_sheet())
        header.pack_end(sheet_btn)

        export_btn = Gtk.Button(label="Export")
        export_btn.set_tooltip_text("Save your entries as a pack")
        export_btn.connect("clicked", lambda *_: self._choose_pack_to_export())
        header.pack_end(export_btn)

    # -------------------------------------------------------------- sidebar

    def _build_sidebar(self) -> Gtk.Widget:
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        column.add_css_class("tb-sidebar")

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        head.add_css_class("sidebar-head")
        title = Gtk.Label(label="Types", xalign=0.0)
        title.add_css_class("sidebar-head-title")
        title.set_hexpand(True)
        head.append(title)

        new_type = Gtk.Button(label="＋ New type")
        new_type.add_css_class("sidebar-action")
        new_type.set_tooltip_text("Make a new type to file entries under")
        new_type.connect("clicked", lambda *_: self._start_new_type())
        head.append(new_type)
        column.append(head)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        # Without these the box grows to fit its contents and the window
        # just gets taller instead of the list scrolling.
        scroller.set_propagate_natural_height(False)
        scroller.set_vexpand(True)
        scroller.set_min_content_height(120)

        self.sidebar = Gtk.ListBox()
        self.sidebar.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.sidebar.add_css_class("tb-list")
        self.sidebar.connect("row-selected", self._on_section_selected)
        self.sidebar.connect(
            "selected-rows-changed", lambda *_: self._on_selection_changed()
        )
        self._toggle_clicks(self.sidebar)
        scroller.set_child(self.sidebar)
        column.append(scroller)

        foot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        foot.add_css_class("sidebar-foot")
        self.sidebar_delete = Gtk.Button(label="Delete types…")
        self.sidebar_delete.add_css_class("sidebar-action")
        self.sidebar_delete.set_tooltip_text(
            "Tick one or more types, then delete them"
        )
        self.sidebar_delete.set_hexpand(True)
        self.sidebar_delete.connect(
            "clicked", lambda *_: self._start_type_picking()
        )
        foot.append(self.sidebar_delete)
        column.append(foot)
        return column

    def _start_new_type(self) -> None:
        """The ＋ in the sidebar: straight into naming a new type.

        A new type gets picked for whatever the editor is showing, so
        the editor is cleared first rather than quietly editing the
        entry that happened to be open.
        """
        def go():
            if self.section[0] in ("settings", "manual", "pack"):
                self._goto_section(("all", None))
            if self._picking():
                self._end_picking()
            self.current = None
            self._show_view("editor")
            self._clear_editor()
            self._show_new_kind(True)
            self._note("Name the new type, then press Add.", "info")

        self._guard(go)

    def _toggle_clicks(self, listbox: Gtk.ListBox) -> None:
        """Make a plain click add or remove one row while selecting.

        GTK's own multi-select wants Ctrl held down; here a second click
        on a row simply takes it back out of the selection.
        """
        gesture = Gtk.GestureClick()
        gesture.set_button(1)
        gesture.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)

        def pressed(ctrl, _n, _x, y):
            if not self._picking():
                return
            mine = "types" if listbox is self.sidebar else "entries"
            if self._delete_mode != mine:
                row = listbox.get_row_at_y(int(y))
                if row is not None and getattr(row, "section", 1) != 0:
                    self._refuse_other_list(mine)
                    ctrl.set_state(Gtk.EventSequenceState.CLAIMED)
                return
            row = listbox.get_row_at_y(int(y))
            if row is None or not row.get_selectable():
                return
            if row.is_selected():
                listbox.unselect_row(row)
            else:
                listbox.select_row(row)
            self._on_selection_changed()
            ctrl.set_state(Gtk.EventSequenceState.CLAIMED)

        gesture.connect("pressed", pressed)
        listbox.add_controller(gesture)

    def _fill_sidebar(self) -> None:
        wanted = self.section
        child = self.sidebar.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.sidebar.remove(child)
            child = nxt

        counts = self.db.kind_counts()
        known = kinds.all_kinds(self.settings, list(counts))

        rows: list[tuple[str, tuple[str, str | None], int | None]] = [
            ("All entries", ("all", None), sum(counts.values()))
        ]
        for kind in known:
            rows.append((kinds.label(kind), ("kind", kind), counts.get(kind, 0)))

        installed = self.db.packs()
        if installed:
            rows.append(("Packs", ("header", None), None))
            for pack in installed:
                rows.append((pack, ("pack", pack), None))

        rows.append(("App", ("header", None), None))
        rows.append(("Preferences", ("settings", None), None))
        rows.append(("Manual", ("manual", None), None))

        target = None
        self._loading = True
        for title, section, count in rows:
            row = Gtk.ListBoxRow()
            row.section = section  # noqa: B010

            if section[0] == "header":
                row.set_selectable(False)
                row.set_activatable(False)
                row.set_focusable(False)
                # A caption is not a control, so it must not light up.
                row.add_css_class("header-row")
                label = Gtk.Label(label=title, xalign=0.0)
                label.add_css_class("sidebar-header")
                row.set_child(label)
            else:
                line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=9)
                line.add_css_class("sidebar-row")

                if section[0] == "kind":
                    line.append(ui_icons.icon_widget(
                        section[1], self.settings, size=18,
                        css_class="sidebar-icon",
                    ))
                elif section[0] == "settings":
                    row.add_css_class("settings-row")
                    mark = Gtk.Label(label="⚙️")
                    mark.add_css_class("sidebar-icon")
                    line.append(mark)
                elif section[0] == "manual":
                    row.add_css_class("settings-row")
                    mark = Gtk.Label(label="📖")
                    mark.add_css_class("sidebar-icon")
                    line.append(mark)
                elif section[0] == "all":
                    mark = Gtk.Label(label="📚")
                    mark.add_css_class("sidebar-icon")
                    line.append(mark)
                elif section[0] == "pack":
                    mark = Gtk.Label(label="📦")
                    mark.add_css_class("sidebar-icon")
                    line.append(mark)

                label = Gtk.Label(label=title, xalign=0.0)
                label.set_hexpand(True)
                label.set_ellipsize(Pango.EllipsizeMode.END)
                line.append(label)
                if count is not None:
                    badge = Gtk.Label(label=str(count))
                    badge.add_css_class("sidebar-badge")
                    line.append(badge)
                row.set_child(line)

            self.sidebar.append(row)
            if section == wanted and target is None:
                target = row

        if target is None:
            target = self.sidebar.get_row_at_index(0)
        self._loading = False
        self.sidebar.select_row(target)

    def _on_section_selected(self, _box, row) -> None:
        if self._picking():
            return
        if row is None or self._loading:
            return
        if row.section == self.section:
            return
        # _goto_section, not _select_section: the guard may have put the
        # sidebar highlight back, so the deferred move has to carry it.
        target = row.section
        self._guard(
            lambda: self._goto_section(target),
            revert=self._reselect_section,
        )

    def _select_section(self, section, clear_filter: bool = True) -> None:
        """Switch sections and make the right pane match, always."""
        self.section = section

        # A filter left over from another section is confusing: the sidebar
        # counts would no longer match what the list shows.
        if clear_filter and self.filter_entry.get_text():
            was_loading = self._loading
            self._loading = True
            self.filter_entry.set_text("")
            self._loading = was_loading

        if section[0] == "settings":
            self._show_view("settings")
            self._refresh_settings()
            self.list_pane.set_visible(False)
            self._note("Preferences — changes here save as you make them.")
            return

        if section[0] == "manual":
            self._show_view("manual")
            self.list_pane.set_visible(False)
            self._note("Manual — what everything in Tuckbox does.")
            return

        self.list_pane.set_visible(True)
        self._show_view("editor")
        if hasattr(self, "type_delete_bar"):
            self.type_delete_bar.set_visible(False)
            self._pending_delete = None
        self._fill_list()

    def _goto_section(self, section, clear_filter: bool = True) -> None:
        """Move the sidebar selection too, so the two never disagree."""
        self._select_section(section, clear_filter=clear_filter)
        self._select_sidebar_row(section)

    def _reselect_section(self) -> None:
        """Put the sidebar back where it was, after a cancelled move."""
        self._select_sidebar_row(self.section)

    def _select_sidebar_row(self, section) -> None:
        index = 0
        while True:
            row = self.sidebar.get_row_at_index(index)
            if row is None:
                return
            if getattr(row, "section", None) == section:
                was_loading = self._loading
                self._loading = True
                self.sidebar.select_row(row)
                self._loading = was_loading
                return
            index += 1

    def _show_view(self, name: str) -> None:
        self.view = name
        self.stack.set_visible_child_name(name)

    # ------------------------------------------------------------ list pane

    def _build_list_pane(self) -> Gtk.Widget:
        self.list_pane = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.list_pane.set_size_request(400, -1)

        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        toolbar.add_css_class("list-toolbar")

        sort_label = Gtk.Label(label="Sort by")
        sort_label.add_css_class("field-hint")
        toolbar.append(sort_label)

        self._sort_keys = list(Database.ORDERS)
        self.sort_drop = Gtk.DropDown.new_from_strings(
            [Database.ORDERS[k][0] for k in self._sort_keys]
        )
        current = self.settings.get("sort_order", "key")
        if current in self._sort_keys:
            self.sort_drop.set_selected(self._sort_keys.index(current))
        self.sort_drop.set_size_request(150, -1)
        self.sort_drop.set_hexpand(False)
        self.sort_drop.connect("notify::selected", self._on_sort_changed)
        toolbar.append(self.sort_drop)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        toolbar.append(spacer)

        self.count_label = Gtk.Label(xalign=1.0)
        self.count_label.add_css_class("field-hint")
        self.count_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.count_label.set_max_width_chars(14)
        toolbar.append(self.count_label)

        self.select_btn = self._bar_button("Delete entries",
                                           destructive=True)
        self.select_btn.set_hexpand(False)
        self.select_btn.set_tooltip_text("Pick entries here and delete them")
        self.select_btn.connect("clicked",
                                lambda *_: self._start_entry_picking())
        toolbar.append(self.select_btn)

        self.list_pane.append(toolbar)
        self.list_pane.append(self._build_selection_bar())
        self.list_pane.append(self._build_type_delete_bar())

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_vexpand(True)

        self.entry_list = Gtk.ListBox()
        self.entry_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.entry_list.add_css_class("tb-list")
        self.entry_list.add_css_class("entry-list")
        self.entry_list.connect("row-selected", self._on_entry_selected)
        self.entry_list.connect(
            "selected-rows-changed", lambda *_: self._on_selection_changed()
        )
        self._toggle_clicks(self.entry_list)
        scroller.set_child(self.entry_list)
        self.list_pane.append(scroller)

        self.sheet_note = Gtk.Label(xalign=0.0)
        self.sheet_note.add_css_class("feedback")
        self.sheet_note.add_css_class("feedback-warn")
        self.sheet_note.set_wrap(True)
        self.sheet_note.set_margin_start(12)
        self.sheet_note.set_margin_end(12)
        self.sheet_note.set_margin_bottom(8)
        self.sheet_note.set_visible(False)
        self.list_pane.append(self.sheet_note)

        self.list_empty = Gtk.Label(label="No entries here yet.")
        self.list_empty.add_css_class("picker-empty")
        self.list_pane.append(self.list_empty)
        return self.list_pane

    def _on_filter_changed(self, *_args) -> None:
        """Searching always means 'show me results', wherever we were."""
        if self._loading:
            return
        text = self.filter_entry.get_text().strip()

        if text and self.section[0] == "settings":
            # Typing in the filter box is a request for entries, so leave
            # preferences behind rather than filtering a page that has none.
            self._goto_section(("all", None), clear_filter=False)
            self._note(f"Searching all entries for “{text}”.")
            return

        self._fill_list()

    # ------------------------------------------------- bulk selection

    @staticmethod
    def _bar_button(text: str, destructive: bool = False) -> Gtk.Button:
        """A button that can be squeezed.

        A plain Gtk.Button demands room for its whole label, and four of
        them in a row would set the minimum width of the whole column —
        which pushes the list sideways instead of wrapping.
        """
        label = Gtk.Label(label=text)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        label.set_max_width_chars(22)
        button = Gtk.Button()
        button.set_child(label)
        button.set_hexpand(True)
        if destructive:
            button.add_css_class("destructive-action")
        return button

    @staticmethod
    def _bar_label() -> Gtk.Label:
        label = Gtk.Label(xalign=0.0)
        label.set_wrap(True)
        label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        label.set_max_width_chars(34)
        label.set_width_chars(10)
        label.set_hexpand(True)
        return label

    def _build_selection_bar(self) -> Gtk.Widget:
        self.selection_bar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                                     spacing=10)
        self.selection_bar.add_css_class("selection-bar")

        self.selection_label = self._bar_label()
        self.selection_bar.append(self.selection_label)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        all_btn = self._bar_button("Select all")
        all_btn.set_tooltip_text("Every entry here, and every type")
        all_btn.connect("clicked", lambda *_: self._select_all())
        buttons.append(all_btn)

        none_btn = self._bar_button("Clear")
        none_btn.connect("clicked", lambda *_: self._select_none())
        buttons.append(none_btn)

        self.bulk_delete_btn = self._bar_button("Delete", destructive=True)
        self.bulk_delete_btn.connect("clicked", lambda *_: self._bulk_delete())
        buttons.append(self.bulk_delete_btn)

        cancel = self._bar_button("Cancel")
        cancel.connect("clicked",
                       lambda *_: self._end_picking("Nothing was deleted."))
        buttons.append(cancel)

        self.selection_bar.append(buttons)
        self.selection_bar.set_visible(False)
        return self.selection_bar

    # --------------------------------------------------- picking to delete
    #
    # Two separate jobs that must never run together: deleting entries,
    # and deleting the types they are filed under. Whichever one is
    # running, the other list is locked and says so when clicked.

    def _start_entry_picking(self) -> None:
        if self._delete_mode == "entries":
            self._end_picking("Nothing was deleted.")
            return
        self._enter_picking("entries")

    def _start_type_picking(self) -> None:
        if self._delete_mode == "types":
            self._end_picking("Nothing was deleted.")
            return
        self._enter_picking("types")

    def _enter_picking(self, mode: str) -> None:
        self._delete_mode = mode
        self._bulk_armed = False
        self._pending_delete = None
        self.bulk_delete_btn.get_child().set_text("Delete")
        self.selection_bar.set_visible(True)
        self.type_delete_bar.set_visible(False)
        self.count_label.set_visible(False)
        # While one deletion is being set up, neither starting button is
        # offered: the bar below carries Cancel, and the other job must
        # not be startable halfway through this one.
        self.select_btn.set_visible(False)
        self.sidebar_delete.set_visible(False)

        self._loading = True
        self.entry_list.set_selection_mode(
            Gtk.SelectionMode.MULTIPLE if mode == "entries"
            else Gtk.SelectionMode.NONE
        )
        self.sidebar.set_selection_mode(
            Gtk.SelectionMode.MULTIPLE if mode == "types"
            else Gtk.SelectionMode.NONE
        )
        self._set_sidebar_selectable(mode == "types")
        self._loading = False

        if mode == "types" and self.section[0] == "kind":
            # Whatever type is open is almost always the one meant.
            self._loading = True
            self._select_sidebar_row(self.section)
            self._loading = False
        self._update_selection_count()
        if mode == "entries":
            self._note("Pick entries on the right. Click one again to "
                       "take it back off the list.", "info")
        else:
            self._note("Pick types on the left. Click one again to take "
                       "it back off the list.", "info")

    def _set_sidebar_selectable(self, types_only: bool) -> None:
        row = self.sidebar.get_first_child()
        while row is not None:
            section = getattr(row, "section", None)
            if section is not None and section[0] != "header":
                row.set_selectable(
                    section[0] == "kind" if types_only else True
                )
            row = row.get_next_sibling()

    def _end_picking(self, said: str | None = None,
                     level: str | None = "info") -> None:
        self._delete_mode = None
        self._bulk_armed = False
        self._pending_delete = None
        self.bulk_delete_btn.get_child().set_text("Delete")
        self.selection_bar.set_visible(False)
        self.type_delete_bar.set_visible(False)
        self.count_label.set_visible(True)
        self.select_btn.set_visible(True)
        self.sidebar_delete.set_visible(True)

        self._loading = True
        self.entry_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.sidebar.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._set_sidebar_selectable(False)
        self._loading = False

        self._select_sidebar_row(self.section)
        self._fill_list()
        if said:
            self._note(said, level)

    def _picking(self) -> bool:
        return self._delete_mode is not None

    def _refuse_other_list(self, wanted: str) -> None:
        """Explain why a click in the locked list did nothing."""
        if wanted == "entries":
            self._note("⚠  You are deleting types. Finish or cancel that "
                       "first, then entries can be picked.")
        else:
            self._note("⚠  You are deleting entries. Finish or cancel that "
                       "first, then types can be picked.")

    def _selected_entries(self) -> list:
        if self._delete_mode == "types":
            return []
        return [row.entry for row in self.entry_list.get_selected_rows()
                if getattr(row, "entry", None) is not None]

    def _selected_kinds(self) -> list[str]:
        if self._delete_mode != "types":
            return []
        out = []
        for row in self.sidebar.get_selected_rows():
            section = getattr(row, "section", None)
            if section is not None and section[0] == "kind":
                out.append(section[1])
        return out

    def _selection_summary(self) -> str:
        if self._delete_mode == "types":
            return self._type_summary()
        entries = len(self._selected_entries())
        return (f"{entries} entr{'y' if entries == 1 else 'ies'} picked"
                if entries else "")

    def _type_summary(self) -> str:
        types = len(self._selected_kinds())
        if types:
            counts = self.db.kind_counts()
            inside = sum(counts.get(k, 0) for k in self._selected_kinds())
            said = f"{types} type{'' if types == 1 else 's'} picked"
            if inside:
                said += (f", holding {inside} "
                         f"entr{'y' if inside == 1 else 'ies'}")
            return said
        return ""

    def _update_selection_count(self) -> None:
        summary = self._selection_summary()
        if not summary:
            summary = ("No types picked yet" if self._delete_mode == "types"
                       else "No entries picked yet")
        self.selection_label.set_text(summary)
        self.bulk_delete_btn.set_sensitive(bool(summary))
        if self._bulk_armed and not summary:
            self._bulk_armed = False
            self.bulk_delete_btn.get_child().set_text("Delete")

    def _on_selection_changed(self) -> None:
        if self._loading or not self._picking():
            return
        self._update_selection_count()

    def _select_all(self) -> None:
        """Take everything in the list this deletion is about."""
        self._loading = True
        if self._delete_mode == "types":
            self.sidebar.select_all()
        else:
            self.entry_list.select_all()
        self._loading = False
        self._update_selection_count()
        summary = self._selection_summary()
        self._note(summary.capitalize() + "." if summary
                   else "There is nothing to select.", "info")

    def _select_none(self) -> None:
        self._loading = True
        if self._delete_mode == "types":
            self.sidebar.unselect_all()
        else:
            self.entry_list.unselect_all()
        self._loading = False
        self._update_selection_count()

    def _bulk_delete(self) -> None:
        if not self._picking():
            return
        doomed = self._selected_kinds()
        if doomed:
            self._ask_delete([], doomed)
            return

        entries = self._selected_entries()
        if not entries:
            self._note("⚠  Pick at least one entry first.")
            return

        count = len(entries)
        word = "entry" if count == 1 else "entries"
        if not self._bulk_armed:
            self._bulk_armed = True
            self.bulk_delete_btn.get_child().set_text(f"Confirm — {count}")
            names = ", ".join(e.display for e in entries[:3])
            if count > 3:
                names += f" and {count - 3} more"
            self._note(
                f"⚠  About to delete {count} {word}: {names}. Press Confirm, "
                "or Cancel to keep them."
            )
            return

        removed = self.db.delete_many([e.id for e in entries if e.id])
        self._finish_delete(f"Deleted {removed} {word}.")

    # ------------------------------------------------------- type deletion

    def _build_type_delete_bar(self) -> Gtk.Widget:
        self.type_delete_bar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                                       spacing=10)
        self.type_delete_bar.add_css_class("selection-bar")
        self.type_delete_bar.add_css_class("danger-strip")

        self.type_delete_label = self._bar_label()
        self.type_delete_label.set_use_markup(True)
        self.type_delete_bar.append(self.type_delete_label)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        self.keep_entries_btn = self._bar_button("Keep entries")
        self.keep_entries_btn.connect(
            "clicked", lambda *_: self._run_delete(with_entries=False)
        )
        row.append(self.keep_entries_btn)

        self.purge_type_btn = self._bar_button("Delete everything",
                                               destructive=True)
        self.purge_type_btn.connect(
            "clicked", lambda *_: self._run_delete(with_entries=True)
        )
        row.append(self.purge_type_btn)

        cancel = self._bar_button("Cancel")
        cancel.connect("clicked", lambda *_: self._hide_type_delete())
        row.append(cancel)

        self.type_delete_bar.append(row)
        self.type_delete_bar.set_visible(False)
        return self.type_delete_bar

    def _hide_type_delete(self) -> None:
        self.type_delete_bar.set_visible(False)
        self._pending_delete = None
        self._note("Nothing was deleted.", "info")

    def _ask_delete(self, entries: list, doomed: list[str]) -> None:
        """Spell out exactly what is about to go, then wait."""
        counts = self.db.kind_counts()
        held = sum(counts.get(k, 0) for k in doomed)
        self._pending_delete = (entries, doomed)

        plural = "" if len(doomed) == 1 else "s"
        lines = [f"<b>Delete {len(doomed)} type{plural}?</b>"]
        for kind in doomed:
            inside = counts.get(kind, 0)
            name = GLib.markup_escape_text(kinds.label(kind))
            lines.append(
                f"  • {name} — "
                + (f"{inside} entr{'y' if inside == 1 else 'ies'}"
                   if inside else "no entries")
            )

        if held:
            home = self._rehome_target(doomed)
            where = GLib.markup_escape_text(kinds.label(home))
            if home in doomed:
                where += ", which comes back to hold them"
            lines.append(
                f"{held} entr{'y' if held == 1 else 'ies'} in total. Keep "
                f"them and they move to {where}, or delete them along with "
                f"the type{plural}."
            )
        else:
            lines.append(f"The type{plural} hold nothing, so nothing else "
                         "is affected.")

        self.type_delete_label.set_markup("\n".join(lines))
        self.keep_entries_btn.set_visible(bool(held))
        self.keep_entries_btn.get_child().set_text(
            f"Keep {held} entr{'y' if held == 1 else 'ies'}"
        )
        self.purge_type_btn.get_child().set_text(
            f"Delete {'all' if held else f'the type{plural}'}"
            + (f" ({held})" if held else "")
        )
        self.type_delete_bar.set_visible(True)
        self._note("⚠  Confirm what should happen to the entries inside.")

    def _rehome_target(self, doomed: list[str]) -> str:
        """Where orphaned entries land when a type goes but they stay."""
        known = kinds.all_kinds(self.settings, list(self.db.kind_counts()))
        for candidate in ["text"] + known:
            if candidate not in doomed:
                return candidate
        return "text"   # every type is going, so Text comes back for them

    def _run_delete(self, with_entries: bool) -> None:
        if self._pending_delete is None:
            return
        entries, doomed = self._pending_delete
        self._pending_delete = None

        target = self._rehome_target(doomed)
        gone = self.db.delete_many([e.id for e in entries if e.id])
        moved = 0
        for kind in doomed:
            if with_entries:
                gone += self.db.delete_by_kind(kind)
            else:
                moved += self.db.reassign_kind(kind, target)
            kinds.remove(self.settings, kind)
            kinds.clear_icon_image(self.settings, kind)

        if not with_entries and moved:
            # The entries landed somewhere, so that type has to exist.
            kinds.restore(self.settings, target)

        names = ", ".join(f"“{kinds.label(k)}”" for k in doomed[:2])
        if len(doomed) > 2:
            names += f" and {len(doomed) - 2} more"
        said = (f"Deleted {len(doomed)} "
                f"type{'' if len(doomed) == 1 else 's'} ({names})")
        if moved:
            said += (f"; {moved} entr{'y' if moved == 1 else 'ies'} moved to "
                     f"{kinds.label(target)}")
        if gone:
            said += f" and {gone} entr{'y' if gone == 1 else 'ies'}"
        self.type_delete_bar.set_visible(False)

        app = self.get_application()
        if hasattr(app, "refresh_kind_styles"):
            app.refresh_kind_styles()
        if self.section[0] == "kind" and self.section[1] in doomed:
            self._goto_section(("all", None))
        self._finish_delete(said + ".")

    def _finish_delete(self, said: str) -> None:
        """Common tail: drop out of select mode and put everything back."""
        self.current = None
        self._clear_editor()
        self._end_picking()
        self.reload()
        self._note(said)

    def _on_sort_changed(self, *_args) -> None:
        if self._loading:
            return
        self.settings["sort_order"] = self._sort_keys[self.sort_drop.get_selected()]
        config.save_settings(self.settings)
        self._fill_list()

    def _fill_list(self) -> None:
        order = self.settings.get("sort_order", "key")
        kind_or_pack, value = self.section

        if kind_or_pack == "kind":
            entries = self.db.by_kind(value, order=order)
        elif kind_or_pack == "pack":
            entries = [
                e for e in self.db.all_entries(order=order) if e.pack == value
            ]
        else:
            entries = self.db.all_entries(order=order)

        query = self.filter_entry.get_text().strip()
        if query:
            names = {k: kinds.label(k)
                     for k in kinds.all_kinds(self.settings,
                                              list(self.db.kind_counts()))}
            entries = search(entries, query, limit=500, kind_names=names)

        self._loading = True
        child = self.entry_list.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.entry_list.remove(child)
            child = nxt
        self._rows = []

        for entry in entries:
            self.entry_list.append(self._build_list_row(entry))
            self._rows.append(self.entry_list.get_row_at_index(len(self._rows)))
        self._loading = False

        self.count_label.set_text(
            f"{len(self._rows)} entr{'y' if len(self._rows) == 1 else 'ies'}"
        )
        self.list_empty.set_visible(not self._rows)
        if self._rows:
            self.entry_list.select_row(self._rows[0])
        else:
            self.current = None
            self._clear_editor()

    def _build_list_row(self, entry: Entry) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row.entry = entry  # noqa: B010

        line = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        line.add_css_class("manager-row")

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        top.append(ui_icons.icon_widget(entry.kind, self.settings, size=20))

        title = Gtk.Label(label=entry.display, xalign=0.0)
        title.add_css_class("row-title")
        title.set_hexpand(True)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        top.append(title)

        chip = Gtk.Label(label=kinds.label(entry.kind))
        chip.add_css_class("row-chip")
        chip.add_css_class(f"chip-{kinds.slug(entry.kind) or 'x'}")
        top.append(chip)
        line.append(top)

        bottom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bottom.set_margin_start(30)
        sub = Gtk.Label(label=entry.subtitle(), xalign=0.0)
        sub.add_css_class("row-sub")
        sub.set_hexpand(True)
        sub.set_ellipsize(Pango.EllipsizeMode.END)
        bottom.append(sub)

        if self.settings.get("show_dates", True) and entry.created_text():
            when = Gtk.Label(label=entry.created_text("%d %b %Y, %H:%M"))
            when.add_css_class("row-date")
            bottom.append(when)
        line.append(bottom)

        row.set_child(line)
        return row

    def _on_entry_selected(self, _box, row) -> None:
        if row is None or self._loading:
            return
        if self._picking():
            return   # picking things to delete, not to edit
        if self.current is not None and row.entry.id == self.current.id:
            return

        def go():
            # Selecting an entry always means "show me the editor", even if
            # the user was last looking at preferences.
            self._show_view("editor")
            self.load_entry(row.entry)

        self._guard(go, revert=self._reselect_entry)

    def _reselect_entry(self) -> None:
        """Put the list selection back on the entry still being edited."""
        if self.current is None:
            return
        for candidate in self._rows:
            if candidate.entry.id == self.current.id:
                was_loading = self._loading
                self._loading = True
                self.entry_list.select_row(candidate)
                self._loading = was_loading
                return

    # ----------------------------------------------------------- right pane

    def _build_right_pane(self) -> Gtk.Widget:
        self.stack = Gtk.Stack()
        self.stack.add_named(self._build_entry_editor(), "editor")
        self.stack.add_named(self._build_settings_page(), "settings")
        self.stack.add_named(self._build_manual_page(), "manual")
        self.stack.set_visible_child_name("editor")
        self.stack.add_css_class("tb-pane")
        return self.stack

    def _build_entry_editor(self) -> Gtk.Widget:
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        form.add_css_class("editor")
        scroller.set_child(form)

        form.append(self._build_unsaved_bar())

        self.f_key = Gtk.Entry()
        self.f_key.set_placeholder_text("your search key")
        self.f_key.connect("changed", lambda *_: self._validate())
        self.fb_key = self._feedback()
        form.append(self._field(
            "Search key", self.f_key,
            "What you type to find it — a word or a whole phrase. "
            "Entries that start alike group together as you type.",
            feedback=self.fb_key,
        ))

        # ---- type, with a way to add new ones --------------------------
        self.f_kind = Gtk.DropDown.new_from_strings(["Text"])
        self.f_kind.set_hexpand(True)
        self.f_kind.connect("notify::selected", self._on_kind_changed)

        kind_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        kind_row.append(self.f_kind)

        self.icon_btn = Gtk.Button()
        self.icon_btn.add_css_class("icon-square")
        self.icon_btn.set_tooltip_text("Change this type's icon")
        self.icon_btn.connect("clicked", lambda *_: self._show_icon_editor(True))
        kind_row.append(self.icon_btn)

        self.add_kind_btn = Gtk.Button(label="＋")
        self.add_kind_btn.add_css_class("icon-square")
        self.add_kind_btn.set_tooltip_text("Create a new type")
        self.add_kind_btn.connect("clicked", lambda *_: self._show_new_kind(True))
        kind_row.append(self.add_kind_btn)

        self.new_kind_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                                    spacing=6)
        self.new_kind_entry = Gtk.Entry()
        self.new_kind_entry.set_placeholder_text("New type name, e.g. Recipes")
        self.new_kind_entry.set_hexpand(True)
        self.new_kind_entry.connect("activate", lambda *_: self._add_kind())
        self.new_kind_entry.connect("changed", lambda *_: self._check_new_kind())
        self.new_kind_row.append(self.new_kind_entry)
        self.confirm_kind_btn = Gtk.Button(label="Add")
        self.confirm_kind_btn.add_css_class("suggested-action")
        self.confirm_kind_btn.connect("clicked", lambda *_: self._add_kind())
        self.new_kind_row.append(self.confirm_kind_btn)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: self._show_new_kind(False))
        self.new_kind_row.append(cancel)
        self.new_kind_row.set_visible(False)

        # --- change this type's icon ---
        self.icon_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                                spacing=6)
        self.icon_entry = Gtk.Entry()
        self.icon_entry.set_placeholder_text("Paste an emoji, e.g. 🗓")
        self.icon_entry.set_max_length(4)
        self.icon_entry.set_hexpand(True)
        self.icon_entry.connect("activate", lambda *_: self._save_icon())
        self.icon_row.append(self.icon_entry)
        set_icon_btn = Gtk.Button(label="Set icon")
        set_icon_btn.add_css_class("suggested-action")
        set_icon_btn.connect("clicked", lambda *_: self._save_icon())
        self.icon_row.append(set_icon_btn)
        upload_icon_btn = Gtk.Button(label="Upload image…")
        upload_icon_btn.set_tooltip_text(
            "Use a .ico, .png or .svg file as this type's icon"
        )
        upload_icon_btn.connect("clicked", lambda *_: self._upload_icon())
        self.icon_row.append(upload_icon_btn)

        reset_icon_btn = Gtk.Button(label="Use default")
        reset_icon_btn.connect("clicked", lambda *_: self._save_icon(reset=True))
        self.icon_row.append(reset_icon_btn)
        cancel_icon_btn = Gtk.Button(label="Cancel")
        cancel_icon_btn.connect(
            "clicked", lambda *_: self._show_icon_editor(False)
        )
        self.icon_row.append(cancel_icon_btn)
        self.icon_row.set_visible(False)

        self.fb_kind = self._feedback()

        kind_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        kind_box.append(kind_row)
        kind_box.append(self.new_kind_row)
        kind_box.append(self.icon_row)
        kind_box.append(self.fb_kind)
        form.append(self._field(
            "Type", kind_box,
            "Also the tag shown beside the result in the picker. ＋ adds a "
            "type; the icon button changes how it is marked.",
        ))

        # ---- content ----------------------------------------------------
        self.mode_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                                spacing=0)
        # "linked" is GTK's own way of joining buttons into one control;
        # hand-rolled corner radii leave a seam wherever the theme adds
        # its own margin.
        self.mode_row.add_css_class("linked")
        self.mode_row.add_css_class("mode-switch")
        self.mode_row.set_halign(Gtk.Align.START)
        self.mode_text_btn = Gtk.ToggleButton(label="Text")
        self.mode_text_btn.set_active(True)
        self.mode_image_btn = Gtk.ToggleButton(label="File")
        self.mode_text_btn.connect(
            "toggled", lambda b: self._on_mode_toggled(b, "text")
        )
        self.mode_image_btn.connect(
            "toggled", lambda b: self._on_mode_toggled(b, "image")
        )
        self.mode_row.append(self.mode_text_btn)
        self.mode_row.append(self.mode_image_btn)

        self.content_stack = Gtk.Stack()

        text_scroller = Gtk.ScrolledWindow()
        text_scroller.set_size_request(-1, 170)
        text_scroller.add_css_class("body-frame")
        text_scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self.f_body = Gtk.TextView()
        self.f_body.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.f_body.set_monospace(True)
        self.f_body.add_css_class("body-view")
        text_scroller.set_child(self.f_body)
        self.content_stack.add_named(text_scroller, "text")

        image_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.picture_frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.picture_frame.add_css_class("picture-frame")
        self.picture_frame.set_size_request(-1, 180)
        self.f_picture = Gtk.Picture()
        self.f_picture.set_can_shrink(True)
        self.f_picture.set_vexpand(True)
        self.picture_frame.append(self.f_picture)
        self.picture_empty = Gtk.Label(
            label="No file yet — press “Choose file…” below"
        )
        self.picture_empty.add_css_class("picture-empty")
        self.picture_empty.set_vexpand(True)
        self.picture_frame.append(self.picture_empty)
        image_box.append(self.picture_frame)
        pick_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        pick_btn = Gtk.Button(label="Choose file…")
        pick_btn.connect("clicked", lambda *_: self._choose_image())
        pick_row.append(pick_btn)
        self.f_image_note = Gtk.Label(label="No file chosen", xalign=0.0)
        self.f_image_note.add_css_class("row-sub")
        pick_row.append(self.f_image_note)
        image_box.append(pick_row)
        self.content_stack.add_named(image_box, "image")

        self.content_hint = Gtk.Label(xalign=0.0)
        self.content_hint.add_css_class("field-hint")
        self.content_hint.set_wrap(True)

        self.f_body.get_buffer().connect("changed", lambda *_: self._validate())

        self.fb_body = self._feedback()
        content_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        content_wrap.append(self.mode_row)
        content_wrap.append(self.content_stack)
        content_wrap.append(self.content_hint)
        content_wrap.append(self.fb_body)
        form.append(self._field("Content", content_wrap, None))

        note_scroller = Gtk.ScrolledWindow()
        note_scroller.set_size_request(-1, 110)
        note_scroller.add_css_class("body-frame")
        note_scroller.set_policy(Gtk.PolicyType.AUTOMATIC,
                                 Gtk.PolicyType.AUTOMATIC)
        self.f_note = Gtk.TextView()
        self.f_note.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.f_note.add_css_class("body-view")
        self.f_note.get_buffer().connect(
            "changed", lambda *_: self._validate()
        )
        note_scroller.set_child(self.f_note)
        form.append(self._field(
            "Description", note_scroller,
            "A note to yourself about what this is for and why you keep "
            "it. Shown in the lists and in the picker, and never searched.",
        ))

        self.f_tags = Gtk.Entry()
        self.f_tags.set_placeholder_text("cd, projects, terminal")
        form.append(self._field("Keywords", self.f_tags,
                                "Comma separated. Searched alongside the key."))

        self.exec_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.f_exec = Gtk.Switch()
        self.f_exec.set_valign(Gtk.Align.CENTER)
        self.exec_row.append(self.f_exec)
        exec_label = Gtk.Label(
            label="Allow running this command from the picker (Shift+Enter, twice)",
            xalign=0.0,
        )
        exec_label.set_wrap(True)
        self.exec_row.append(exec_label)
        form.append(self.exec_row)

        self.meta_note = Gtk.Label(xalign=0.0)
        self.meta_note.add_css_class("field-hint")
        self.meta_note.set_wrap(True)
        form.append(self.meta_note)

        self.overwrite_banner = Gtk.Label(xalign=0.0)
        self.overwrite_banner.add_css_class("overwrite-banner")
        self.overwrite_banner.set_wrap(True)
        self.overwrite_banner.set_use_markup(True)
        self.overwrite_banner.set_visible(False)
        form.append(self.overwrite_banner)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        buttons.set_margin_top(6)

        self.save_btn = Gtk.Button(label="Save")
        self.save_btn.add_css_class("suggested-action")
        self.save_btn.connect("clicked", lambda *_: self.save_current())
        buttons.append(self.save_btn)

        dup_btn = Gtk.Button(label="Duplicate")
        dup_btn.connect("clicked", lambda *_: self.duplicate_current())
        buttons.append(dup_btn)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        buttons.append(spacer)

        self.delete_btn = Gtk.Button(label="Delete")
        self.delete_btn.add_css_class("destructive-action")
        self.delete_btn.connect("clicked", lambda *_: self.delete_current())
        buttons.append(self.delete_btn)

        form.append(buttons)
        return scroller

    def _build_unsaved_bar(self) -> Gtk.Widget:
        self.unsaved_bar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                                   spacing=10)
        self.unsaved_bar.add_css_class("unsaved-bar")

        self.unsaved_label = Gtk.Label(xalign=0.0)
        self.unsaved_label.set_wrap(True)
        self.unsaved_label.set_use_markup(True)
        self.unsaved_bar.append(self.unsaved_label)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        save = Gtk.Button(label="Save changes")
        save.add_css_class("suggested-action")
        save.connect("clicked", lambda *_: self._resolve_unsaved("save"))
        row.append(save)

        discard = Gtk.Button(label="Discard")
        discard.add_css_class("destructive-action")
        discard.connect("clicked", lambda *_: self._resolve_unsaved("discard"))
        row.append(discard)

        stay = Gtk.Button(label="Keep editing")
        stay.connect("clicked", lambda *_: self._resolve_unsaved("stay"))
        row.append(stay)

        self.unsaved_bar.append(row)
        self.unsaved_bar.set_visible(False)
        return self.unsaved_bar

    # --------------------------------------------------- unsaved changes

    def _form_state(self) -> dict:
        buf = self.f_body.get_buffer()
        return {
            "key": self.f_key.get_text().strip(),
            "note": self._note_text().strip(),
            "tags": self.f_tags.get_text().strip(),
            "body": buf.get_text(buf.get_start_iter(), buf.get_end_iter(),
                                 False),
            "kind": self._selected_kind(),
            "exec_ok": bool(self.f_exec.get_active()),
            "blob": self._pending_blob,
        }

    def _is_dirty(self) -> bool:
        """Has the editor been changed since it was loaded?"""
        if self._loading or not hasattr(self, "f_key"):
            return False
        if self.view != "editor":
            # Preferences save as they are changed, so there is nothing
            # pending to lose there.
            return False

        state = self._form_state()
        if self.current is None:
            # A blank new-entry form is not "unsaved work".
            return bool(state["key"] or state["note"] or state["tags"]
                        or state["body"].strip() or state["blob"])

        entry = self.current
        return (
            state["key"] != entry.key
            or state["note"] != (entry.note or "")
            or state["tags"] != (entry.tags or "")
            or state["body"] != (entry.body or "")
            or state["kind"] != entry.kind
            or state["exec_ok"] != bool(entry.exec_ok)
            or state["blob"] != entry.blob
        )

    def _guard(self, action, revert=None) -> None:
        """Run `action`, unless there is unsaved work to decide about."""
        if not self._is_dirty():
            action()
            return

        self._pending_action = action
        self._pending_revert = revert
        if revert is not None:
            revert()

        name = self.f_key.get_text().strip() or "this new entry"
        self.unsaved_label.set_markup(
            "<b>You have unsaved changes.</b>\n"
            f"“{GLib.markup_escape_text(name)}” has edits that are not saved "
            "yet. Save them, discard them, or stay here and carry on."
        )
        self.unsaved_bar.set_visible(True)
        self._note("⚠  Unsaved changes — save, discard, or keep editing.")

    def _resolve_unsaved(self, choice: str) -> None:
        action = self._pending_action
        self._pending_action = None
        self._pending_revert = None
        self._bulk_armed = False
        self.unsaved_bar.set_visible(False)

        if choice == "stay":
            self._note("Staying on this entry.")
            return

        if choice == "save":
            before = self.current
            self.save_current()
            if self._is_dirty() and self.current is before:
                # The save was refused (a clash, or a missing field), so
                # the move has to wait.
                self.unsaved_bar.set_visible(True)
                self._pending_action = action
                return
            self._note("Saved.")
        else:
            self._note("Changes discarded.")
            if self.current is not None:
                self.load_entry(self.current)
            else:
                self._clear_editor()

        if action is not None:
            action()

    @staticmethod
    def _field(title: str, widget: Gtk.Widget, hint: str | None,
               feedback: Gtk.Widget | None = None) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        label = Gtk.Label(label=title, xalign=0.0)
        label.add_css_class("field-label")
        box.append(label)
        box.append(widget)
        if hint:
            hint_label = Gtk.Label(label=hint, xalign=0.0)
            hint_label.add_css_class("field-hint")
            hint_label.set_wrap(True)
            box.append(hint_label)
        if feedback is not None:
            box.append(feedback)
        return box

    @staticmethod
    def _feedback() -> Gtk.Label:
        label = Gtk.Label(xalign=0.0)
        label.add_css_class("feedback")
        label.set_wrap(True)
        label.set_visible(False)
        return label

    @staticmethod
    def _say(widget: Gtk.Label, text: str, level: str = "warn",
             entry: Gtk.Entry | None = None) -> None:
        """Show or clear one field's inline message."""
        for css in ("feedback-error", "feedback-warn", "feedback-ok"):
            widget.remove_css_class(css)
        if entry is not None:
            for css in ("field-error", "field-warn"):
                entry.remove_css_class(css)

        if not text:
            widget.set_visible(False)
            return

        widget.set_text(text)
        widget.add_css_class(f"feedback-{level}")
        widget.set_visible(True)
        if entry is not None and level in ("error", "warn"):
            entry.add_css_class(f"field-{level}")

    # ----------------------------------------------------------------- kinds

    def _rebuild_kind_choices(self, select: str | None = None) -> None:
        counts = self.db.kind_counts()
        self._kind_choices = kinds.all_kinds(self.settings, list(counts))
        model = Gtk.StringList.new([kinds.label(k) for k in self._kind_choices])
        was_loading = self._loading
        self._loading = True
        self.f_kind.set_model(model)
        if select and select in self._kind_choices:
            self.f_kind.set_selected(self._kind_choices.index(select))
        self._loading = was_loading

    def _selected_kind(self) -> str:
        index = self.f_kind.get_selected()
        if 0 <= index < len(self._kind_choices):
            return self._kind_choices[index]
        return ""   # a brand new library has no types yet

    def _show_new_kind(self, visible: bool) -> None:
        """Open or close the type creator.

        While it is open the type dropdown and the icon button are locked.
        They act on the *selected* type, and the type being named does not
        exist yet - without this, choosing an icon mid-creation silently
        re-iconed whichever type happened to be selected.
        """
        self.new_kind_row.set_visible(visible)
        self.f_kind.set_sensitive(not visible)
        self.icon_btn.set_sensitive(not visible)
        self.add_kind_btn.set_sensitive(not visible)

        if visible:
            self.icon_row.set_visible(False)
            self.new_kind_entry.set_text("")
            self.new_kind_entry.grab_focus()
            self._check_new_kind()
        else:
            self._say(self.fb_kind, "", entry=self.new_kind_entry)
            self.confirm_kind_btn.set_sensitive(True)
            self._on_kind_changed()

    def _check_new_kind(self) -> bool:
        """Validate the typed name as it is typed. True when it can be added."""
        name = self.new_kind_entry.get_text().strip()
        known = list(self.db.kind_counts())

        if not name:
            self._say(
                self.fb_kind,
                "Name the type, then press Add. It starts with the default "
                f"{kinds.DEFAULT_ICON} icon, which you can change next.",
                "ok", self.new_kind_entry,
            )
            self.confirm_kind_btn.set_sensitive(False)
            return False

        clash = kinds.exists(self.settings, name, known)
        if clash is not None:
            self._say(
                self.fb_kind,
                f"“{kinds.label(clash)}” already exists — every type needs a "
                "distinct name. Try another.",
                "error", self.new_kind_entry,
            )
            self.confirm_kind_btn.set_sensitive(False)
            return False

        self._say(
            self.fb_kind,
            f"“{kinds.label(kinds.slug(name))}” is free. Press Add to create "
            "it, then pick its icon.",
            "ok", self.new_kind_entry,
        )
        self.confirm_kind_btn.set_sensitive(True)
        return True

    def _add_kind(self) -> None:
        if not self._check_new_kind():
            self._note("⚠  Fix the type name before adding it.")
            return

        name = self.new_kind_entry.get_text().strip()
        key, problem = kinds.add_custom(
            self.settings, name, known=list(self.db.kind_counts())
        )
        if problem is not None:            # a race the live check missed
            self._say(self.fb_kind, problem, "error", self.new_kind_entry)
            self._note(f"⚠  {problem}")
            return

        self._show_new_kind(False)
        self._rebuild_kind_choices(select=key)
        self._on_kind_changed()

        app = self.get_application()
        if hasattr(app, "refresh_kind_styles"):
            app.refresh_kind_styles()
        self._fill_sidebar()

        self._note(
            f"Created “{kinds.label(key)}” and selected it. Choose its icon, "
            "or press Cancel to keep the default."
        )
        # The type exists and is selected, so the icon editor now acts on
        # the right thing.
        self._show_icon_editor(True)

    # ------------------------------------------------------------ type icons

    def _show_icon_editor(self, visible: bool) -> None:
        if visible and self.new_kind_row.get_visible():
            self._note("⚠  Finish adding the type first, or press Cancel.")
            return
        kind = self._selected_kind()
        self.icon_row.set_visible(visible)
        if not visible:
            self._say(self.fb_kind, "")
            return
        self._show_new_kind(False)
        self.icon_entry.set_text(kinds.icon(kind, self.settings))
        self.icon_entry.grab_focus()
        if kinds.icon_image_path(kind, self.settings) is not None:
            state = " It currently uses an image you uploaded."
        elif kinds.is_default_icon(kind, self.settings):
            state = " It is still on the default icon."
        else:
            state = ""
        self._say(
            self.fb_kind,
            f"Choosing the icon for “{kinds.label(kind)}”. Type an emoji and "
            "press Set icon, or upload a .ico/.png/.svg image. It changes "
            f"everywhere that type appears.{state}",
            "ok",
        )

    def _refresh_icon_button(self, kind: str) -> None:
        self.icon_btn.set_child(ui_icons.button_content(kind, self.settings))
        if kinds.icon_image_path(kind, self.settings) is not None:
            marker = " (your image)"
        elif kinds.is_default_icon(kind, self.settings):
            marker = " (default)"
        else:
            marker = ""
        self.icon_btn.set_tooltip_text(
            f"Icon for {kinds.label(kind)}{marker} — click to change"
        )

    def _upload_icon(self) -> None:
        kind = self._selected_kind()

        def chosen(path: str) -> None:
            stored, problem = kinds.set_icon_image(self.settings, kind, path)
            if problem is not None:
                self._say(self.fb_kind, problem, "error", self.icon_entry)
                self._note(f"⚠  {problem}")
                return

            ui_icons.forget(stored)
            self._after_icon_change(
                kind,
                f"“{kinds.label(kind)}” now uses {Path(path).name} as its "
                "icon. The file was copied in, so moving the original is "
                "fine.",
            )

        ui_files.open_file(
            self, f"Choose an icon for {kinds.label(kind)}", chosen,
            patterns=tuple(f"*{s}" for s in kinds.IMAGE_SUFFIXES),
            filter_name="Images",
        )

    def _after_icon_change(self, kind: str, message: str) -> None:
        """Refresh everywhere the icon appears and say what happened."""
        self._refresh_icon_button(kind)
        self._show_icon_editor(False)
        self._fill_sidebar()
        self._fill_list()
        app = self.get_application()
        if hasattr(app, "refresh_pickers"):
            app.refresh_pickers()
        self._note(message)

    def _save_icon(self, reset: bool = False) -> None:
        kind = self._selected_kind()
        value = "" if reset else self.icon_entry.get_text().strip()
        had_image = kinds.icon_image_path(kind, self.settings) is not None
        now = kinds.set_icon(self.settings, kind, value)

        if reset:
            message = (f"“{kinds.label(kind)}” is back to the default "
                       f"{now} icon.")
            if had_image:
                message += " The uploaded image was removed."
        else:
            message = f"“{kinds.label(kind)}” now shows {now}."
            if had_image:
                message += " The uploaded image was replaced."
        self._after_icon_change(kind, message)

    # ----------------------------------------------------------- validation

    def _validate(self) -> dict:
        """Check the form and show inline feedback. Returns what it found."""
        if self._loading:
            return {}

        current_id = self.current.id if self.current else None
        key = self.f_key.get_text().strip()
        buf = self.f_body.get_buffer()
        body = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)

        found = {"clash": None, "key_ok": bool(key)}

        # --- search key -----------------------------------------------
        if not key:
            self._say(self.fb_key, "A search key is required.", "error",
                      self.f_key)
        else:
            clash = self.db.get_by_key(key)
            if clash is not None and clash.id != current_id:
                found["clash"] = clash
                self._say(
                    self.fb_key,
                    f"“{key}” already exists — {clash.display} "
                    f"({kinds.label(clash.kind)}). Saving will replace it.",
                    "error", self.f_key,
                )
            else:
                self._say(self.fb_key, "", entry=self.f_key)

        # --- content --------------------------------------------------
        if self._content_mode() == "image":
            self._say(self.fb_body, "" if self._pending_blob
                      else "No file chosen yet.", "error")
        elif not body.strip():
            self._say(self.fb_body, "Content is empty.", "error")
        else:
            same = self.db.find_by_body(body, exclude_id=current_id)
            if same is not None:
                self._say(
                    self.fb_body,
                    f"{same.key} already holds exactly this content.",
                    "warn",
                )
            else:
                self._say(self.fb_body, "")

        if found["clash"] is None and self._overwrite_armed is not None:
            self._disarm_overwrite()
        elif found["clash"] is not None and self._overwrite_armed not in (
            None, key
        ):
            self._disarm_overwrite()
        return found

    def _on_kind_changed(self, *_args) -> None:
        kind = self._selected_kind()
        if hasattr(self, "icon_btn"):
            self._refresh_icon_button(kind)
        # A type suggests a starting point; it does not decide. Any entry
        # of any type may hold text or an image.
        if hasattr(self, "mode_row") and not self.current \
                and not self._pending_blob \
                and not self._body_text().strip():
            self._set_mode("image" if kinds.is_binary(kind) else "text")
        self._refresh_content_hint()
        self.exec_row.set_visible(kind == "command")

    def _note_text(self) -> str:
        buf = self.f_note.get_buffer()
        return buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)

    def _body_text(self) -> str:
        buf = self.f_body.get_buffer()
        return buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)

    def _content_mode(self) -> str:
        return "image" if self.mode_image_btn.get_active() else "text"

    def _set_mode(self, mode: str) -> None:
        """Switch between typing and picking a file."""
        was = self._loading
        self._loading = True
        self.mode_text_btn.set_active(mode == "text")
        self.mode_image_btn.set_active(mode == "image")
        self.content_stack.set_visible_child_name(mode)
        self._show_image_preview()
        self._refresh_content_hint()
        self._loading = was

    def _on_mode_toggled(self, button, mode: str) -> None:
        if not button.get_active():
            # One of the two is always on.
            other = self.mode_image_btn if mode == "text" \
                else self.mode_text_btn
            if not other.get_active():
                button.set_active(True)
            return
        if self._loading:
            self._set_mode(mode)
            return

        # An entry holds one or the other, never both, so the side being
        # left behind is emptied there and then rather than lingering as
        # invisible content that would be saved by surprise.
        dropped = None
        if mode == "text" and self._pending_blob:
            dropped = self._pending_name or "The file"
            self._pending_blob = None
            self._pending_mime = None
            self._pending_name = None
        elif mode == "image" and self._body_text().strip():
            dropped = "text"
            self.f_body.get_buffer().set_text("")

        self._set_mode(mode)
        self._validate()
        if dropped == "text":
            self._note("Text cleared — an entry holds either text or a "
                       "file, not both.", "info")
        elif dropped:
            self._note(f"{dropped} removed — an entry holds either text "
                       "or a file, not both.", "info")

    def _refresh_content_hint(self) -> None:
        if self._content_mode() == "image":
            self.content_hint.set_text(
                "Any file. Pictures are copied as an image; everything "
                "else is copied as a file reference you can paste."
            )
        else:
            self.content_hint.set_text(
                CONTENT_HINTS.get(self._selected_kind(), DEFAULT_HINT)
            )

    # ------------------------------------------------------ editor contents

    def _clear_editor(self) -> None:
        self._loading = True
        self.f_key.set_text("")
        self.f_note.get_buffer().set_text("")
        self.f_tags.set_text("")
        self.f_body.get_buffer().set_text("")
        self._rebuild_kind_choices(select="text")
        self.f_exec.set_active(False)
        self._pending_blob = None
        self._pending_mime = None
        self._pending_name = None
        self._pending_name = None
        self._set_mode("text")
        self.f_picture.set_paintable(None)
        self.f_image_note.set_text("No file chosen")
        self.meta_note.set_text("")
        if hasattr(self, "unsaved_bar"):
            self.unsaved_bar.set_visible(False)
        self._disarm_overwrite()
        for widget, entry in ((self.fb_key, self.f_key),
                              (self.fb_body, None)):
            self._say(widget, "", entry=entry)
        self._disarm_delete()
        self._loading = False
        self._on_kind_changed()

    def load_entry(self, entry: Entry) -> None:
        self.current = entry
        self._loading = True
        self.f_key.set_text(entry.key)
        self.f_note.get_buffer().set_text(entry.note)
        self.f_tags.set_text(entry.tags)
        self.f_body.get_buffer().set_text(entry.body)
        self._rebuild_kind_choices(select=entry.kind)
        self.f_exec.set_active(entry.exec_ok)
        self._pending_blob = entry.blob
        self._pending_mime = entry.mime
        self._pending_name = entry.key
        self._set_mode("image" if entry.blob else "text")
        self._pending_mime = entry.mime
        self._show_image_preview()

        bits = []
        if entry.created_text():
            bits.append(f"Created {entry.created_text()}")
        bits.append(f"Used {entry.uses} time(s)")
        if entry.last_used:
            bits.append(f"last {entry.used_text()}")
        if entry.pack:
            bits.append(f"from pack “{entry.pack}”")
        self.meta_note.set_text("   ·   ".join(bits))

        self._disarm_delete()
        self._disarm_overwrite()
        self._loading = False
        self._on_kind_changed()
        self._validate()

    def new_entry(self) -> None:
        kind = self.section[1] if self.section[0] == "kind" else "text"
        self.current = None
        self._show_view("editor")
        self._clear_editor()
        self._rebuild_kind_choices(select=kind)
        self._on_kind_changed()
        self.f_key.grab_focus()
        self._note("New entry — give it a search key and save.")

    def _collect(self) -> Entry | None:
        key = self.f_key.get_text().strip()
        if not key:
            self._note("⚠  A search key is required.")
            self.f_key.grab_focus()
            return None

        kind = self._selected_kind()
        buf = self.f_body.get_buffer()
        body = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)

        if not self._selected_kind():
            self._note("⚠  Make a type first — press ＋ beside Type, or "
                       "“New type” on the left.")
            return None
        if self._content_mode() == "image" and not self._pending_blob:
            self._note("⚠  Choose a file, or switch to Text.")
            return None
        if self._content_mode() == "text" and not body.strip():
            self._note("⚠  Content is empty.")
            return None

        entry = self.current or Entry()
        clash = self.db.get_by_key(key)
        if clash is not None and clash.id != entry.id:
            if self._overwrite_armed != key:
                self._arm_overwrite(key, clash)
                return None
            # Confirmed: write into the entry that already owns this key.
            self._disarm_overwrite()
            entry.id = clash.id
            entry.created = clash.created
            self.current = entry
        elif self._overwrite_armed is not None:
            self._disarm_overwrite()

        entry.key = key
        entry.kind = kind
        entry.note = self._note_text().strip()
        entry.tags = self.f_tags.get_text().strip()
        entry.exec_ok = bool(self.f_exec.get_active()) and kind == "command"

        if self._content_mode() == "image":
            entry.blob = self._pending_blob
            entry.mime = self._pending_mime or "image/png"
            entry.body = ""
        else:
            entry.body = body
            entry.blob = None
            entry.mime = None
        return entry

    def save_current(self) -> None:
        entry = self._collect()
        if entry is None:
            return
        is_new = entry.id is None
        self.db.save(entry)
        self.current = entry
        self.reload(select_key=entry.key)
        self._note(f"{'Added' if is_new else 'Saved'} {entry.display}")

    def duplicate_current(self) -> None:
        entry = self._collect()
        if entry is None:
            return
        copy_entry = Entry(
            key=self.db.unique_key(entry.key), kind=entry.kind,
            body=entry.body, blob=entry.blob, mime=entry.mime,
            tags=entry.tags, exec_ok=False,
        )
        self.db.save(copy_entry)
        self.reload(select_key=copy_entry.key)
        self._note(f"Duplicated as {copy_entry.key}")

    def delete_current(self) -> None:
        if self.current is None or self.current.id is None:
            self._note("Nothing to delete.")
            return
        if not self._delete_armed:
            self._delete_armed = True
            self.delete_btn.set_label("Really delete?")
            self._note("Click Delete again to confirm.")
            return
        name = self.current.display
        self.db.delete(self.current.id)
        self.current = None
        self._disarm_delete()
        self.reload()
        self._note(f"Deleted {name}")

    def _arm_overwrite(self, key: str, clash: Entry) -> None:
        """Turn Save itself into an unmistakable overwrite confirmation."""
        self._overwrite_armed = key
        self.save_btn.set_label("Confirm overwrite")
        self.save_btn.remove_css_class("suggested-action")
        self.save_btn.add_css_class("destructive-action")
        self.save_btn.set_tooltip_text(
            f"Replaces the existing entry “{clash.display}”"
        )

        self.overwrite_banner.set_markup(
            "<b>⚠  This will overwrite an existing entry.</b>\n"
            f"“{key}” already belongs to <b>{GLib.markup_escape_text(clash.display)}</b> "
            f"({kinds.label(clash.kind)}). Pressing "
            "<b>Confirm overwrite</b> replaces its content, label, type and "
            "keywords with what is on this form. The old content cannot be "
            "recovered.\n"
            "To keep both, change the search key instead."
        )
        self.overwrite_banner.set_visible(True)

        self._say(
            self.fb_key,
            f"“{key}” already exists — {clash.display} "
            f"({kinds.label(clash.kind)}).",
            "error", self.f_key,
        )
        self._note(
            f"⚠  “{key}” exists. Press “Confirm overwrite” to replace "
            f"{clash.display}, or change the key to keep both."
        )

    def _disarm_overwrite(self) -> None:
        self._overwrite_armed = None
        if not hasattr(self, "save_btn"):
            return
        self.save_btn.set_label("Save")
        self.save_btn.remove_css_class("destructive-action")
        self.save_btn.add_css_class("suggested-action")
        self.save_btn.set_tooltip_text(None)
        self.overwrite_banner.set_visible(False)

    def _disarm_delete(self) -> None:
        self._delete_armed = False
        self.delete_btn.set_label("Delete")

    # ---------------------------------------------------------------- image

    def _show_image_preview(self) -> None:
        if not self._pending_blob:
            self.f_picture.set_paintable(None)
            self.f_picture.set_visible(False)
            self.picture_empty.set_visible(True)
            self.picture_empty.set_text(
                "No file yet — press “Choose file…” below"
            )
            self.f_image_note.set_text("No file chosen")
            return

        mime = self._pending_mime or ""
        if not mime.startswith("image/"):
            # Nothing to draw, so say what is held instead.
            self.f_picture.set_paintable(None)
            self.f_picture.set_visible(False)
            self.picture_empty.set_visible(True)
            self.picture_empty.set_text(
                f"{self._pending_name or 'File'}\n{mime or 'unknown type'}"
            )
            self.f_image_note.set_text(
                f"{mime or 'file'} · {format_size(len(self._pending_blob))}"
            )
            return

        self.f_picture.set_visible(True)
        self.picture_empty.set_visible(False)
        try:
            texture = Gdk.Texture.new_from_bytes(GLib.Bytes.new(self._pending_blob))
            self.f_picture.set_paintable(texture)
        except GLib.Error:
            self.f_picture.set_paintable(None)
        self.f_image_note.set_text(
            f"{self._pending_mime or 'image'} · "
            f"{format_size(len(self._pending_blob))}"
        )

    def _choose_image(self) -> None:
        def loaded(path: str) -> None:
            try:
                blob = Path(path).read_bytes()
            except OSError as exc:
                self._note(f"⚠  {exc}")
                return
            if len(blob) > MAX_FILE_BYTES:
                self._note(f"⚠  {Path(path).name} is "
                           f"{format_size(len(blob))}; the limit is "
                           f"{format_size(MAX_FILE_BYTES)}.")
                return

            had_text = bool(self._body_text().strip())
            self._pending_blob = blob
            self._pending_mime = (mimetypes.guess_type(path)[0]
                                  or "application/octet-stream")
            self._pending_name = Path(path).name
            if had_text:
                self.f_body.get_buffer().set_text("")
            if not self.f_key.get_text().strip():
                self.f_key.set_text(Path(path).stem)
            self._show_image_preview()
            self._validate()
            said = f"Loaded {Path(path).name}"
            if had_text:
                said += " — the text it replaced was cleared"
            self._note(said)

        ui_files.open_file(self, "Choose a file", loaded)

    # ---------------------------------------------------------------- packs

    def _choose_pack_to_import(self) -> None:
        def chosen(path: str) -> None:
            try:
                pack, imported, skipped = packs.import_pack(self.db, path)
            except Exception as exc:  # noqa: BLE001
                self._note(f"⚠  Could not import: {exc}")
                return
            self.reload()
            extra = f", {skipped} skipped" if skipped else ""
            self._note(
                f"Imported {imported} entries as “{pack}”{extra}. "
                "Commands from packs cannot run until you allow them."
            )

        ui_files.open_file(
            self, "Import a pack", chosen,
            patterns=("*.tuckbox", "*.zip"), filter_name="Tuckbox packs",
        )

    def _choose_pack_to_export(self) -> None:
        def chosen(path: str) -> None:
            try:
                count = packs.export_pack(self.db, path, name=Path(path).stem)
            except Exception as exc:  # noqa: BLE001
                self._note(f"⚠  Could not export: {exc}")
                return
            self._note(f"Exported {count} entries to {path}")

        ui_files.save_file(
            self, "Export your entries", chosen,
            initial_name="my-tuckbox.tuckbox",
            patterns=("*.tuckbox",), filter_name="Tuckbox packs",
        )

    # ----------------------------------------------------------- sheets

    def _choose_sheet(self) -> None:
        """First press previews the file, second press imports it.

        The armed file must be read before anything resets it — clearing
        it at the top of this method, as it once did, wiped the state a
        few lines before the check that looks for it, so the second
        press just reopened the file chooser for ever.
        """
        from . import sheets

        armed = self._sheet_armed
        if armed:
            self._sheet_armed = None
            self._import_armed_sheet(armed)
            return

        def chosen(path: str) -> None:
            try:
                mapping, sample = sheets.preview(path)
            except sheets.SheetError as exc:
                self._note(f"⚠  {exc.args[0].splitlines()[0]}")
                self._sheet_detail(str(exc))
                return

            names = ", ".join(sorted(mapping))
            rows = len(sample)
            self._sheet_path = path
            self._sheet_detail(
                f"Found columns: {names}.  Showing {rows} sample row(s).\n"
                f"{sheets.IMAGE_WARNING}\n"
                "Click “From sheet” again to import, or pick another file."
            )
            self._note(
                f"Ready to import {Path(path).name} — press “From sheet” "
                "again to confirm."
            )
            self._sheet_armed = path

        ui_files.open_file(
            self, "Choose a spreadsheet", chosen,
            patterns=("*.csv", "*.tsv", "*.xlsx", "*.xlsm"),
            filter_name="Spreadsheets",
        )

    def _import_armed_sheet(self, path: str) -> None:
        from . import sheets

        try:
            report = sheets.import_sheet(
                self.db, path, self.settings, overwrite=False
            )
        except sheets.SheetError as exc:
            self._note(f"⚠  {exc}")
            self._sheet_detail(str(exc))
            return

        if report.new_kinds:
            app = self.get_application()
            if hasattr(app, "refresh_kind_styles"):
                app.refresh_kind_styles()
        self.reload()

        detail = report.summary()
        if report.new_kinds:
            detail += "  New types: " + ", ".join(report.new_kinds) + "."
        if report.skipped_image:
            detail += f"  {sheets.IMAGE_WARNING}"
        self._sheet_detail(detail)
        self._note(detail)

    def _sheet_detail(self, text: str) -> None:
        """Longer spreadsheet messages go above the entry list."""
        if not hasattr(self, "sheet_note"):
            return
        self.sheet_note.set_text(text)
        self.sheet_note.set_visible(bool(text))

    # ------------------------------------------------------------- settings

    def _build_manual_page(self) -> Gtk.Widget:
        """The manual, rendered from manual.SECTIONS.

        Plain widgets rather than a web view: it has to match the rest of
        the window and work without a browser engine. Everything that
        reaches Pango is escaped, because the text is prose and prose
        contains ampersands.
        """
        import pathlib
        from html import escape

        from . import manual

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        page.add_css_class("editor")
        page.add_css_class("manual")
        scroller.set_child(page)

        title = Gtk.Label(label="Manual", xalign=0.0)
        title.add_css_class("page-title")
        page.append(title)

        intro = Gtk.Label(xalign=0.0)
        intro.set_wrap(True)
        intro.set_selectable(True)
        intro.add_css_class("field-hint")
        intro.set_max_width_chars(100)
        intro.set_halign(Gtk.Align.START)
        intro.set_text(
            "Everything Tuckbox does and what each control is for. "
            "Nothing here changes any setting — it is only reading."
        )
        page.append(intro)

        MEASURE = 100

        def body(text: str) -> Gtk.Label:
            label = Gtk.Label(xalign=0.0)
            label.set_wrap(True)
            label.set_selectable(True)
            label.set_max_width_chars(MEASURE)
            label.set_halign(Gtk.Align.START)
            label.add_css_class("manual-body")
            label.set_text(text)
            return label

        for heading, blocks in manual.SECTIONS:
            page.append(self._section(heading))
            for kind, content in blocks:
                if kind == "p":
                    page.append(body(str(content)))
                elif kind == "tip":
                    note = body(str(content))
                    note.remove_css_class("manual-body")
                    note.add_css_class("manual-tip")
                    page.append(note)
                elif kind == "list":
                    for item in content:  # type: ignore[union-attr]
                        page.append(body(f"•  {item}"))
                elif kind == "image":
                    name, caption = content  # type: ignore[misc]
                    shot = (pathlib.Path(manual.__file__).parent
                            / "assets" / "manual" / name)
                    if not shot.exists():
                        continue
                    frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                                    spacing=6)
                    frame.add_css_class("manual-shot")
                    frame.set_halign(Gtk.Align.START)
                    picture = Gtk.Picture.new_for_filename(str(shot))
                    picture.set_can_shrink(True)
                    picture.set_content_fit(Gtk.ContentFit.CONTAIN)
                    # Its own height, not the scroller's: without this a
                    # Picture in a vertical box collapses to nothing.
                    picture.set_size_request(-1, 430)
                    picture.add_css_class("manual-picture")
                    frame.append(picture)
                    if caption:
                        text = body(caption)
                        text.remove_css_class("manual-body")
                        text.add_css_class("manual-caption")
                        frame.append(text)
                    page.append(frame)
                elif kind == "rows":
                    grid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                                   spacing=8)
                    grid.add_css_class("manual-rows")
                    for term, meaning in content:  # type: ignore[union-attr]
                        row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                                      spacing=2)
                        row.add_css_class("manual-row")
                        name = Gtk.Label(xalign=0.0)
                        name.set_wrap(True)
                        name.set_selectable(True)
                        name.set_max_width_chars(MEASURE)
                        name.set_halign(Gtk.Align.START)
                        name.add_css_class("manual-term")
                        name.set_markup(f"<b>{escape(term)}</b>")
                        row.append(name)
                        row.append(body(meaning))
                        grid.append(row)
                    page.append(grid)

        tail = Gtk.Label(xalign=0.0)
        tail.set_wrap(True)
        tail.set_selectable(True)
        tail.add_css_class("field-hint")
        tail.set_max_width_chars(100)
        tail.set_halign(Gtk.Align.START)
        tail.set_text(
            "Still stuck? Run  tuckbox doctor  in a terminal. It checks "
            "every part of the setup and prints the one command that "
            "fixes whatever it finds."
        )
        page.append(tail)
        return scroller

    def _build_settings_page(self) -> Gtk.Widget:
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        page.add_css_class("editor")
        scroller.set_child(page)

        title = Gtk.Label(label="Preferences", xalign=0.0)
        title.add_css_class("page-title")
        page.append(title)

        # ---- shortcut ----------------------------------------------------
        page.append(self._section("Global shortcut"))

        self.shortcut_btn = Gtk.Button(label=shortcuts.pretty(self._pending_accel))
        self.shortcut_btn.add_css_class("shortcut-display")
        self.shortcut_btn.connect("clicked", lambda *_: self._capture_shortcut())
        shortcut_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        shortcut_row.append(self.shortcut_btn)
        apply_btn = Gtk.Button(label="Apply")
        apply_btn.add_css_class("suggested-action")
        apply_btn.connect("clicked", lambda *_: self._apply_shortcut())
        shortcut_row.append(apply_btn)
        page.append(self._field(
            "Key that opens the picker", shortcut_row,
            "None is set until you choose one. Click the key field, "
            "press the combination you want, then Apply. Combinations are "
            "not free on every desktop — if pressing it does nothing, your "
            "window manager or another app already owns it, so pick a "
            "different one. GNOME takes Alt+F1, for example.",
        ))

        self.shortcut_note = Gtk.Label(xalign=0.0)
        self.shortcut_note.add_css_class("field-hint")
        self.shortcut_note.set_wrap(True)
        self.shortcut_note.set_selectable(True)
        page.append(self.shortcut_note)

        # ---- startup -----------------------------------------------------
        page.append(self._section("Startup"))

        self.s_autostart = Gtk.Switch()
        self.s_autostart.set_valign(Gtk.Align.CENTER)
        self.s_autostart.connect("notify::active", self._on_autostart_toggled)
        page.append(self._switch_row(
            self.s_autostart, "Start Tuckbox when I log in",
            "Runs the background process so the shortcut works straight after "
            "a reboot.",
        ))

        self.autostart_note = Gtk.Label(xalign=0.0)
        self.autostart_note.add_css_class("field-hint")
        self.autostart_note.set_wrap(True)
        self.autostart_note.set_selectable(True)
        page.append(self.autostart_note)

        # ---- window behaviour --------------------------------------------
        page.append(self._section("Windows and tray"))

        self.s_tray = Gtk.Switch()
        self.s_tray.set_valign(Gtk.Align.CENTER)
        self.s_tray.connect("notify::active", self._on_tray_toggled)
        page.append(self._switch_row(
            self.s_tray, "Show a tray icon while running",
            "Click it to open the picker; right-click for a menu.",
        ))

        self.tray_note = Gtk.Label(xalign=0.0)
        self.tray_note.add_css_class("field-hint")
        self.tray_note.set_wrap(True)
        page.append(self.tray_note)

        self.s_close_tray = Gtk.Switch()
        self.s_close_tray.set_valign(Gtk.Align.CENTER)
        self.s_close_tray.connect("notify::active", self._on_setting_changed)
        page.append(self._switch_row(
            self.s_close_tray, "Closing a window keeps Tuckbox running",
            "Off means the close button quits the app entirely, and the "
            "shortcut stops working until you start it again.",
        ))

        self.s_dates = Gtk.Switch()
        self.s_dates.set_valign(Gtk.Align.CENTER)
        self.s_dates.connect("notify::active", self._on_dates_toggled)
        page.append(self._switch_row(
            self.s_dates, "Show created dates in lists",
            "When each entry was added.",
        ))

        # ---- pasting -----------------------------------------------------
        page.append(self._section("Pasting"))

        self.s_auto_paste = Gtk.Switch()
        self.s_auto_paste.set_valign(Gtk.Align.CENTER)
        self.s_auto_paste.connect("notify::active", self._on_setting_changed)
        page.append(self._switch_row(
            self.s_auto_paste, "Paste automatically after choosing",
            "Needs wtype on wlroots compositors, or ydotool with /dev/uinput "
            "access on GNOME and KDE. Off by default: copying always works, "
            "pasting does not.",
        ))

        self.s_term_paste = Gtk.Switch()
        self.s_term_paste.set_valign(Gtk.Align.CENTER)
        self.s_term_paste.connect("notify::active", self._on_setting_changed)
        page.append(self._switch_row(
            self.s_term_paste, "Send Ctrl+Shift+V instead of Ctrl+V",
            "Terminals use the shifted form.",
        ))

        self.s_close = Gtk.Switch()
        self.s_close.set_valign(Gtk.Align.CENTER)
        self.s_close.connect("notify::active", self._on_setting_changed)
        page.append(self._switch_row(
            self.s_close, "Close the picker after choosing",
            "Turn off to copy several things in a row.",
        ))

        self.s_max = self._no_scroll_steal(Gtk.SpinButton.new_with_range(5, 200, 5))
        self.s_max.connect("value-changed", self._on_setting_changed)
        page.append(self._field("Results shown in the picker", self.s_max, None))

        self.s_delay = self._no_scroll_steal(
            Gtk.SpinButton.new_with_range(0, 500, 10)
        )
        self.s_delay.connect("value-changed", self._on_setting_changed)
        page.append(self._field(
            "Paste delay (ms)", self.s_delay,
            "How long to wait for focus to return to the previous window "
            "before sending the paste keystroke.",
        ))

        self.env_note = Gtk.Label(xalign=0.0)
        self.env_note.add_css_class("field-hint")
        self.env_note.set_wrap(True)
        page.append(self.env_note)

        # ---- removal -----------------------------------------------------
        # ---- terminal ----------------------------------------------------
        page.append(self._section("In a terminal"))

        self.s_term = Gtk.Switch()
        self.s_term.set_halign(Gtk.Align.END)
        self.s_term.connect("state-set", lambda *_: self._on_terminal_mode())
        page.append(self._switch_row(
            self.s_term, "Run the command straight away",
            "Off: typing  tuckbox ?key  puts the command on your next "
            "prompt so you can read it, and nothing happens until you "
            "press Enter. On: it runs immediately.",
        ))

        self.term_note = Gtk.Label(xalign=0.0)
        self.term_note.add_css_class("field-hint")
        self.term_note.set_wrap(True)
        self.term_note.set_selectable(True)
        self.term_note.set_text(
            "This needs one line in your shell's startup file. Bash: "
            'eval "$(tuckbox shell-init bash)" in ~/.bashrc. '
            "Zsh: the same with zsh in ~/.zshrc. "
            "Fish: tuckbox shell-init fish | source in "
            "~/.config/fish/config.fish."
        )
        self.term_note.set_margin_start(12)
        self.term_note.set_margin_bottom(8)
        page.append(self.term_note)

        page.append(self._section("Remove Tuckbox"))

        danger = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        danger.add_css_class("danger-zone")

        self.s_keep_library = Gtk.CheckButton(label="Keep my library")
        danger.append(self.s_keep_library)

        self.backup_note = Gtk.Label(xalign=0.0)
        self.backup_note.add_css_class("field-hint")
        self.backup_note.set_wrap(True)
        self.backup_note.set_selectable(True)
        danger.append(self.backup_note)

        remove_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.uninstall_btn = Gtk.Button(label="Uninstall Tuckbox")
        self.uninstall_btn.add_css_class("destructive-action")
        self.uninstall_btn.connect("clicked", lambda *_: self._on_uninstall())
        remove_row.append(self.uninstall_btn)

        self.uninstall_note = Gtk.Label(xalign=0.0)
        self.uninstall_note.add_css_class("field-hint")
        self.uninstall_note.set_wrap(True)
        self.uninstall_note.set_hexpand(True)
        self.uninstall_note.set_selectable(True)   # so the command can be copied
        remove_row.append(self.uninstall_note)
        danger.append(remove_row)
        page.append(danger)
        return scroller

    @staticmethod
    def _no_scroll_steal(widget: Gtk.Widget) -> Gtk.Widget:
        """Stop a spin button eating wheel events meant for the page."""

        def forward(controller, _dx, dy):
            node = controller.get_widget()
            while node is not None and not isinstance(node, Gtk.ScrolledWindow):
                node = node.get_parent()
            if node is None:
                return True
            adjustment = node.get_vadjustment()
            step = adjustment.get_step_increment() or 50
            target = adjustment.get_value() + dy * step * 3
            upper = adjustment.get_upper() - adjustment.get_page_size()
            adjustment.set_value(max(adjustment.get_lower(), min(target, upper)))
            return True

        controller = Gtk.EventControllerScroll.new(
            Gtk.EventControllerScrollFlags.VERTICAL
        )
        controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        controller.connect("scroll", forward)
        widget.add_controller(controller)
        return widget

    @staticmethod
    def _section(title: str) -> Gtk.Widget:
        label = Gtk.Label(label=title, xalign=0.0)
        label.add_css_class("section-head")
        return label

    def _switch_row(self, switch: Gtk.Switch, title: str, hint: str) -> Gtk.Widget:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        row.set_margin_top(2)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        text.set_hexpand(True)
        label = Gtk.Label(label=title, xalign=0.0)
        label.add_css_class("field-label")
        text.append(label)
        hint_label = Gtk.Label(label=hint, xalign=0.0)
        hint_label.add_css_class("field-hint")
        hint_label.set_wrap(True)
        text.append(hint_label)
        row.append(text)
        row.append(switch)
        return row

    def _refresh_settings(self) -> None:
        self._loading = True

        self.s_auto_paste.set_active(bool(self.settings.get("auto_paste")))
        self.s_term_paste.set_active(bool(self.settings.get("paste_terminal_style")))
        self.s_close.set_active(bool(self.settings.get("close_on_select", True)))
        self.s_term.set_active(
            str(self.settings.get("terminal_action", "insert")) == "run"
        )
        self.s_tray.set_active(bool(self.settings.get("show_tray", True)))
        self.s_close_tray.set_active(bool(self.settings.get("close_to_tray", True)))
        self.s_dates.set_active(bool(self.settings.get("show_dates", True)))
        self.s_max.set_value(int(self.settings.get("max_results", 40)))
        self.s_delay.set_value(int(self.settings.get("paste_delay_ms", 80)))

        self._pending_accel = (self.settings.get("shortcut") or "").strip()
        self.shortcut_btn.set_label(shortcuts.pretty(self._pending_accel))
        self.shortcut_note.set_text(shortcuts.describe_environment())

        state = integration.autostart_state()
        self.s_autostart.set_active(state.enabled)
        note = state.describe()
        if state.hint:
            note += f"\n\nYour compositor ignores desktop autostart. Add:\n    {state.hint}"
        self.autostart_note.set_text(note)

        app = self.get_application()
        self.tray_note.set_text(
            app.tray_status() if hasattr(app, "tray_status") else ""
        )

        backend = clipboard.paste_available()
        self.env_note.set_text(
            f"Session: {clipboard.session_type()}.  "
            + (f"Paste backend available: {backend}."
               if backend else "No paste backend installed — copy only.")
        )

        total = sum(self.db.kind_counts().values())
        self.s_keep_library.set_label(
            f"Keep my library ({total} entries) instead of deleting it"
        )
        self.backup_note.set_text(
            "Uninstalling removes everything: autostart, the menu entry, the "
            "icon and your library. A backup pack is written to "
            f"{integration.backup_destination()} first, so nothing is lost."
        )
        self._loading = False

    # ------------------------------------------------------ settings events

    def _on_terminal_mode(self) -> None:
        if self._loading:
            return
        mode = "run" if self.s_term.get_active() else "insert"
        self.settings["terminal_action"] = mode
        config.save_settings(self.settings)
        self._note(
            "Terminal commands run as soon as you press Enter on "
            "tuckbox ?key." if mode == "run" else
            "Terminal commands are put on your next prompt, and wait."
        )

    def _on_setting_changed(self, *_args) -> None:
        if self._loading:
            return
        self.settings["auto_paste"] = self.s_auto_paste.get_active()
        self.settings["paste_terminal_style"] = self.s_term_paste.get_active()
        self.settings["close_on_select"] = self.s_close.get_active()
        self.settings["close_to_tray"] = self.s_close_tray.get_active()
        self.settings["max_results"] = int(self.s_max.get_value())
        self.settings["paste_delay_ms"] = int(self.s_delay.get_value())
        config.save_settings(self.settings)
        self._note("Preferences saved.")

    def _on_dates_toggled(self, *_args) -> None:
        if self._loading:
            return
        self.settings["show_dates"] = self.s_dates.get_active()
        config.save_settings(self.settings)
        self._note("Preferences saved.")

    def _on_autostart_toggled(self, *_args) -> None:
        if self._loading:
            return
        wanted = self.s_autostart.get_active()
        notes = (integration.enable_autostart() if wanted
                 else integration.disable_autostart())
        self._refresh_settings()
        self._note(("Autostart on. " if wanted else "Autostart off. ") + notes[0])

    def _on_tray_toggled(self, *_args) -> None:
        if self._loading:
            return
        self.settings["show_tray"] = self.s_tray.get_active()
        config.save_settings(self.settings)
        app = self.get_application()
        if hasattr(app, "apply_tray_setting"):
            app.apply_tray_setting()
        self._refresh_settings()
        self._note("Tray setting saved.")

    # ------------------------------------------------------------- shortcut

    def _capture_shortcut(self) -> None:
        """Grab the next key combination the user presses."""
        if self._capturing_shortcut:
            return
        self._capturing_shortcut = True
        self.shortcut_btn.set_label("Press a combination…")
        self.shortcut_btn.add_css_class("capturing")

        controller = Gtk.EventControllerKey()
        controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)

        def finish(_ctrl, keyval, _code, state):
            modifier_only = keyval in (
                Gdk.KEY_Control_L, Gdk.KEY_Control_R, Gdk.KEY_Alt_L,
                Gdk.KEY_Alt_R, Gdk.KEY_Shift_L, Gdk.KEY_Shift_R,
                Gdk.KEY_Super_L, Gdk.KEY_Super_R, Gdk.KEY_Meta_L,
                Gdk.KEY_Meta_R, Gdk.KEY_ISO_Level3_Shift,
            )
            if modifier_only:
                return True

            self._capturing_shortcut = False
            self.shortcut_btn.remove_css_class("capturing")
            self.remove_controller(controller)

            if keyval == Gdk.KEY_Escape:
                self.shortcut_btn.set_label(shortcuts.pretty(self._pending_accel))
                self._note("Shortcut unchanged.")
                return True

            mask = state & Gtk.accelerator_get_default_mod_mask()
            accel = Gtk.accelerator_name(keyval, mask)
            if not accel or shortcuts.parse_accel(accel) is None:
                self._note("⚠  That key can't be used on its own.")
                self.shortcut_btn.set_label(shortcuts.pretty(self._pending_accel))
                return True

            self._pending_accel = accel
            self.shortcut_btn.set_label(shortcuts.pretty(accel))
            self._note("Press Apply to bind it.")
            return True

        controller.connect("key-pressed", finish)
        self.add_controller(controller)

    def _apply_shortcut(self) -> None:
        accel = self._pending_accel
        if not accel:
            self._note("⚠  Click the key field and press the combination "
                       "you want first.")
            return
        self.settings["shortcut"] = accel
        config.save_settings(self.settings)

        ok, message = shortcuts.apply(accel)
        app = self.get_application()
        if hasattr(app, "rebind_shortcut"):
            app.rebind_shortcut()

        self.shortcut_note.set_text(message)
        self._note(
            f"Shortcut set to {shortcuts.pretty(accel)}." if ok
            else "Saved, but it needs a manual step — see the note above."
        )

    # ------------------------------------------------------------ uninstall

    def _on_uninstall(self) -> None:
        keep = self.s_keep_library.get_active()
        if not self._uninstall_armed:
            self._uninstall_armed = True
            self.uninstall_btn.set_label("Click again to confirm")
            targets = integration.removable_paths(keep_library=keep)
            self.uninstall_note.set_text(
                f"Will remove {len(targets)} item(s)"
                + (". Your library will be kept." if keep
                   else ", your library included — backed up first.")
            )
            return

        # Removing files, stopping the daemon and rebuilding the desktop
        # caches all take a moment. Doing that here would freeze the
        # window, so it happens on a worker and reports back.
        self._uninstall_armed = False
        self.uninstall_btn.set_sensitive(False)
        self.uninstall_btn.set_label("Removing…")
        self.uninstall_note.set_text("Removing Tuckbox. This window closes "
                                     "when it is done.")
        self._note("Removing Tuckbox…", "info")

        def finished(report) -> bool:
            self.uninstall_btn.set_label("Uninstalled")
            summary = f"Removed {len(report.removed)} item(s)."
            if report.backup:
                summary += (f"  Backup saved to {report.backup} — restore "
                            f"with 'tuckbox import --restore "
                            f"{report.backup.name}'")
            if report.package_left:
                # Closing on this quietly is how an uninstall ends up only
                # half done, so it is said plainly and the window waits.
                summary += ("\n\nThe tuckbox command is still installed. "
                            "Your distribution's pip would not remove it "
                            "automatically. Run this in a terminal to "
                            "finish:\n\n"
                            "    pip uninstall tuckbox "
                            "--break-system-packages")
                self.uninstall_note.set_text(summary)
                self._note("⚠  Files removed, but the command is still "
                           "installed — see the note above.")
                return False
            self.uninstall_note.set_text(summary)
            self._note("Tuckbox has been removed. Closing…")
            GLib.timeout_add(1500, bye)
            return False

        def failed(exc) -> bool:
            self.uninstall_btn.set_sensitive(True)
            self.uninstall_btn.set_label("Uninstall")
            self.uninstall_note.set_text(f"Could not finish: {exc}")
            self._note(f"⚠  Uninstall failed: {exc}")
            return False

        def bye() -> bool:
            app = self.get_application()
            if hasattr(app, "quit_everything"):
                app.quit_everything()
            else:
                app.quit()
            return False

        def work() -> None:
            try:
                report = integration.uninstall(keep_library=keep,
                                               remove_package=True,
                                               self_running=True)
            except Exception as exc:  # noqa: BLE001
                GLib.idle_add(failed, exc)
                return
            GLib.idle_add(finished, report)

        threading.Thread(target=work, daemon=True).start()

    # ----------------------------------------------------------------- misc

    def _broadcast(self) -> None:
        """Let the picker know the library moved under it."""
        app = self.get_application()
        if hasattr(app, "library_changed"):
            app.library_changed()

    def reveal_entry(self, key: str) -> None:
        """Jump to one entry, used when the picker asks to show it."""
        entry = self.db.get_by_key(key)
        if entry is None:
            self._note(f"⚠  “{key}” is no longer in the library.")
            return

        self._goto_section(("kind", entry.kind))
        for row in self._rows:
            if row.entry.key == key:
                self._loading = True
                self.entry_list.select_row(row)
                self._loading = False
                self._show_view("editor")
                self.load_entry(row.entry)
                break
        self._note(f"Showing {entry.display}.", "info")

    def reload(self, select_key: str | None = None) -> None:
        self._fill_sidebar()
        if self.section[0] != "settings":
            self._fill_list()
        if select_key:
            for row in self._rows:
                if row.entry.key == select_key:
                    self.entry_list.select_row(row)
                    break
        self._broadcast()

    def _note(self, text: str, level: str | None = None) -> None:
        """Say what just happened, marked by how it went.

        The level is inferred from the message when not given, so the
        dozens of existing call sites keep working.
        """
        if level is None:
            level = "warn" if text.lstrip().startswith("⚠") else "success"

        clean = text.lstrip()
        for prefix in ("⚠", "✓", "✗"):
            if clean.startswith(prefix):
                clean = clean[len(prefix):].lstrip()

        marks = {"success": "✓", "error": "✗", "warn": "⚠", "info": "›"}
        self.status_mark.set_text(marks.get(level, "›"))
        self.status.set_text(clean)

        for css in ("status-success", "status-error", "status-warn",
                    "status-info"):
            self.status_mark.remove_css_class(css)
            self.status.remove_css_class(css)
        self.status_mark.add_css_class(f"status-{level}")
        self.status.add_css_class(f"status-{level}")
