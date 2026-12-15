"""File chooser that works across GTK4 versions.

Gtk.FileDialog only exists from GTK 4.10. Ubuntu 22.04 ships 4.6 and
Debian 12 ships 4.8, so fall back to Gtk.FileChooserNative there. Both
paths hand the callback a local filesystem path, or nothing.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gio, Gtk  # noqa: E402

PathCallback = Callable[[str], None]

# Keeps native choosers alive until they emit a response.
_alive: set = set()


def _have_file_dialog() -> bool:
    return hasattr(Gtk, "FileDialog")


def _build_filter(name: str, patterns: Sequence[str]) -> Gtk.FileFilter:
    file_filter = Gtk.FileFilter()
    file_filter.set_name(name)
    for pattern in patterns:
        file_filter.add_pattern(pattern)
    return file_filter


def _native(
    parent,
    title: str,
    action,
    accept: str,
    on_path: PathCallback,
    patterns: Sequence[str] | None,
    filter_name: str,
    initial_name: str | None,
) -> None:
    chooser = Gtk.FileChooserNative.new(title, parent, action, accept, "Cancel")
    if patterns:
        chooser.add_filter(_build_filter(filter_name, patterns))
    if initial_name:
        chooser.set_current_name(initial_name)

    def responded(dialog, response):
        _alive.discard(dialog)
        try:
            if response == Gtk.ResponseType.ACCEPT:
                gfile = dialog.get_file()
                if gfile is not None and gfile.get_path():
                    on_path(gfile.get_path())
        finally:
            dialog.destroy()

    chooser.connect("response", responded)
    _alive.add(chooser)
    chooser.show()


def open_file(
    parent,
    title: str,
    on_path: PathCallback,
    patterns: Sequence[str] | None = None,
    filter_name: str = "Files",
) -> None:
    """Ask for an existing file; call `on_path` with its path if chosen."""
    if not _have_file_dialog():
        _native(parent, title, Gtk.FileChooserAction.OPEN, "Open",
                on_path, patterns, filter_name, None)
        return

    dialog = Gtk.FileDialog()
    dialog.set_title(title)
    if patterns:
        store = Gio.ListStore.new(Gtk.FileFilter)
        file_filter = _build_filter(filter_name, patterns)
        store.append(file_filter)
        dialog.set_filters(store)
        dialog.set_default_filter(file_filter)

    def done(dlg, result):
        try:
            gfile = dlg.open_finish(result)
        except GLib.Error:
            return  # cancelled
        if gfile is not None and gfile.get_path():
            on_path(gfile.get_path())

    dialog.open(parent, None, done)


def save_file(
    parent,
    title: str,
    on_path: PathCallback,
    initial_name: str | None = None,
    patterns: Sequence[str] | None = None,
    filter_name: str = "Files",
) -> None:
    """Ask where to write a file; call `on_path` with the chosen path."""
    if not _have_file_dialog():
        _native(parent, title, Gtk.FileChooserAction.SAVE, "Save",
                on_path, patterns, filter_name, initial_name)
        return

    dialog = Gtk.FileDialog()
    dialog.set_title(title)
    if initial_name:
        dialog.set_initial_name(initial_name)
    if patterns:
        store = Gio.ListStore.new(Gtk.FileFilter)
        store.append(_build_filter(filter_name, patterns))
        dialog.set_filters(store)

    def done(dlg, result):
        try:
            gfile = dlg.save_finish(result)
        except GLib.Error:
            return  # cancelled
        if gfile is not None and gfile.get_path():
            on_path(gfile.get_path())

    dialog.save(parent, None, done)
