"""Rendering a type's icon, whether it is an emoji or an uploaded image.

Everywhere a type is shown asks for a widget rather than a string, so the
two kinds of icon are interchangeable at every call site.

Images go through GdkPixbuf rather than Gdk.Texture.new_from_file, because
that is what understands .ico — the format most people have lying around
when they go looking for an icon.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango  # noqa: E402

from . import kinds  # noqa: E402

DEFAULT_SIZE = 20

# Decoded textures, keyed by (path, mtime, size). Icons are drawn for every
# row of every list, so decoding each time would be wasteful.
_cache: dict = {}


def load_texture(path, size: int = DEFAULT_SIZE):
    """A square texture for an image file, or None if it cannot be read."""
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return None

    key = (str(path), stamp, size)
    if key in _cache:
        return _cache[key]

    try:
        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
            str(path), size, size, True
        )
        texture = Gdk.Texture.new_for_pixbuf(pixbuf)
    except (GLib.Error, OSError):
        return None

    # Keep the cache from growing without bound in a long session.
    if len(_cache) > 128:
        _cache.clear()
    _cache[key] = texture
    return texture


def forget(path=None) -> None:
    """Drop cached textures, so a replaced icon is picked up at once."""
    if path is None:
        _cache.clear()
        return
    for key in [k for k in _cache if k[0] == str(path)]:
        del _cache[key]


def icon_widget(kind: str, settings: dict, size: int = DEFAULT_SIZE,
                css_class: str = "row-glyph") -> Gtk.Widget:
    """The icon for `kind`, as a widget ready to drop into a row."""
    path = kinds.icon_image_path(kind, settings)
    if path is not None:
        texture = load_texture(path, size)
        if texture is not None:
            picture = Gtk.Image.new_from_paintable(texture)
            picture.set_pixel_size(size)
            picture.add_css_class(css_class)
            picture.add_css_class("icon-image")
            return picture

    return glyph_label(kinds.icon(kind, settings), size, css_class)


def glyph_label(text: str, size: int = DEFAULT_SIZE,
                css_class: str = "row-glyph") -> Gtk.Label:
    """A glyph in a box of fixed width.

    Icons are free text, so one type can hold an emoji and the next a
    whole word. Pinning the width keeps every label and badge after it
    on the same vertical line instead of stepping left and right.
    """
    label = Gtk.Label(label=kinds.fit_icon(text))
    label.add_css_class(css_class)
    label.set_width_chars(2)
    label.set_max_width_chars(2)
    label.set_ellipsize(Pango.EllipsizeMode.END)
    label.set_xalign(0.5)
    label.set_halign(Gtk.Align.CENTER)
    label.set_size_request(size + 8, -1)
    return label


def button_content(kind: str, settings: dict,
                   size: int = DEFAULT_SIZE) -> Gtk.Widget:
    """Icon sized for the editor's icon button."""
    return icon_widget(kind, settings, size=size, css_class="icon-button-mark")


def chip_content(kind: str, settings: dict, text: str,
                 size: int = 16) -> Gtk.Widget:
    """Icon plus label, for a filter chip."""
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    box.append(icon_widget(kind, settings, size=size, css_class="chip-mark"))
    box.append(Gtk.Label(label=text))
    return box
