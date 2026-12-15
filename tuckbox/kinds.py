"""Entry types.

Five come built in; the user can add their own from the editor. A custom
type is just a name — its colour is derived from that name, so every type
gets a stable, distinct chip without anyone picking colours.
"""

from __future__ import annotations

import colorsys
import hashlib

import shutil
from pathlib import Path

from . import config

# Where uploaded type icons are kept, so settings.json stays small and
# human-readable rather than carrying base64 blobs.
ICON_DIR = config.DATA_DIR / "type-icons"

IMAGE_SUFFIXES = (".ico", ".png", ".svg", ".jpg", ".jpeg", ".webp", ".gif",
                  ".bmp")
MAX_ICON_BYTES = 2 * 1024 * 1024

# Tuckbox starts empty: no entries, and no types either. These five are
# the names it knows how to label and draw if a library already uses
# them - from an older install, an imported pack or a spreadsheet - but
# none of them exists until something puts it there.
BUILTIN: list[str] = []

KNOWN = ["text", "emoji", "image", "command", "template"]

BUILTIN_LABELS = {
    "text": "Text",
    "emoji": "Emoji",
    "image": "Image",
    "command": "Command",
    "template": "Template",
}

# The icon shown beside a type everywhere it appears. A new custom type
# gets DEFAULT_ICON, so it is visibly untouched until someone picks one.
BUILTIN_ICONS = {
    "text": "📝",
    "emoji": "😀",
    "image": "🖼️",
    "command": "⌨️",
    "template": "📄",
}

DEFAULT_ICON = "🌐"

# Types that hold bytes rather than text.
BINARY_KINDS = {"image"}


def slug(name: str) -> str:
    """Normalise a user-typed type name into a stable key."""
    cleaned = "".join(
        c.lower() if c.isalnum() else "-" for c in name.strip()
    ).strip("-")
    while "--" in cleaned:
        cleaned = cleaned.replace("--", "-")
    return cleaned[:32]


def custom(settings: dict) -> list[str]:
    values = settings.get("custom_kinds") or []
    return [k for k in values if isinstance(k, str) and k and k not in BUILTIN]


def removed(settings: dict) -> list[str]:
    """Types the user has deleted that a library might still name.

    Nothing comes back by itself, but a pack or a spreadsheet can
    mention a type that was deleted, and this is what keeps it out.
    """
    values = settings.get("removed_kinds") or []
    return [k for k in values if isinstance(k, str) and k]


def all_kinds(settings: dict, extra: list[str] | None = None) -> list[str]:
    """Every type this library has: the user's own, plus any in use.

    A new install has none at all. Types appear when the user makes one,
    or when an import brings entries that name one.
    """
    gone = removed(settings)
    live = list(extra or [])
    seen = [k for k in BUILTIN if k not in gone or k in live]
    for name in custom(settings) + live:
        if name and name not in seen:
            seen.append(name)
    return seen


def exists(settings: dict, name: str, known: list[str] | None = None) -> str | None:
    """The existing type a name would collide with, or None.

    Matching is on the slug, so "Meeting Notes", "meeting-notes" and
    "  MEETING   NOTES " are all the same type.
    """
    key = slug(name)
    if not key:
        return None
    if key in removed(settings) and key not in (known or []):
        return None   # deleted, so the name is free again
    for candidate in all_kinds(settings, known or []):
        if candidate == key:
            return candidate
    return None


def add_custom(settings: dict, name: str,
               known: list[str] | None = None) -> tuple[str | None, str | None]:
    """Register a new type.

    Returns (key, error). `error` is set when the name is empty or the type
    already exists, and nothing is added in that case.
    """
    key = slug(name)
    if not key:
        return None, "Give the type a name."

    clash = exists(settings, name, known)
    if clash is not None:
        return None, f"“{label(clash)}” already exists."

    values = list(settings.get("custom_kinds") or [])
    values.append(key)
    settings["custom_kinds"] = values
    settings["removed_kinds"] = [k for k in removed(settings) if k != key]
    config.save_settings(settings)
    return key, None


def remove_custom(settings: dict, name: str) -> None:
    values = [k for k in (settings.get("custom_kinds") or []) if k != name]
    settings["custom_kinds"] = values
    config.save_settings(settings)


def remove(settings: dict, name: str) -> None:
    """Delete any type at all, built-in ones included.

    It is the user's own library on their own machine, so a shipped type
    goes the same way as one they made.
    """
    values = [k for k in (settings.get("custom_kinds") or []) if k != name]
    settings["custom_kinds"] = values
    gone = [k for k in removed(settings) if k != name]
    gone.append(name)
    settings["removed_kinds"] = gone
    config.save_settings(settings)


def restore(settings: dict, name: str) -> None:
    """Bring a deleted built-in back."""
    settings["removed_kinds"] = [k for k in removed(settings) if k != name]
    config.save_settings(settings)


def label(kind: str) -> str:
    if kind in BUILTIN_LABELS:
        return BUILTIN_LABELS[kind]
    return kind.replace("-", " ").title()


def icon_image_path(kind: str, settings: dict | None = None) -> Path | None:
    """The uploaded image for a type, if it has one and still exists."""
    if not settings:
        return None
    name = (settings.get("kind_icon_files") or {}).get(kind)
    if not name:
        return None
    path = ICON_DIR / name
    return path if path.is_file() else None


def set_icon_image(settings: dict, kind: str,
                   source: str | Path) -> tuple[Path | None, str | None]:
    """Copy an image file in and use it as this type's icon.

    Returns (stored path, error). The file is copied rather than linked, so
    moving or deleting the original later does not blank the icon.
    """
    source = Path(source)
    if not source.is_file():
        return None, f"No such file: {source}"

    suffix = source.suffix.lower()
    if suffix not in IMAGE_SUFFIXES:
        return None, (
            f"{suffix or 'That'} is not an image Tuckbox can read. Use "
            + ", ".join(IMAGE_SUFFIXES) + "."
        )

    try:
        size = source.stat().st_size
    except OSError as exc:
        return None, str(exc)
    if size > MAX_ICON_BYTES:
        return None, (
            f"That file is {size / 1024 / 1024:.1f} MB — icons are capped at "
            f"{MAX_ICON_BYTES // 1024 // 1024} MB."
        )
    if size == 0:
        return None, "That file is empty."

    ICON_DIR.mkdir(parents=True, exist_ok=True)
    target = ICON_DIR / f"{slug(kind) or 'type'}{suffix}"

    # Drop any previous image for this type, whatever its extension.
    for old in ICON_DIR.glob(f"{slug(kind) or 'type'}.*"):
        if old != target:
            try:
                old.unlink()
            except OSError:
                pass

    try:
        shutil.copyfile(source, target)
    except OSError as exc:
        return None, f"Could not copy it: {exc}"

    files = dict(settings.get("kind_icon_files") or {})
    files[kind] = target.name
    settings["kind_icon_files"] = files

    # An image wins over an emoji, so clear the emoji to avoid confusion.
    emojis = dict(settings.get("kind_icons") or {})
    emojis.pop(kind, None)
    settings["kind_icons"] = emojis

    config.save_settings(settings)
    return target, None


def clear_icon_image(settings: dict, kind: str) -> None:
    files = dict(settings.get("kind_icon_files") or {})
    name = files.pop(kind, None)
    if name:
        try:
            (ICON_DIR / name).unlink()
        except OSError:
            pass
    settings["kind_icon_files"] = files
    config.save_settings(settings)


def icon(kind: str, settings: dict | None = None) -> str:
    """The icon for a type: the user's choice, else a sensible default."""
    if settings:
        chosen = (settings.get("kind_icons") or {}).get(kind)
        if chosen:
            return chosen
    if kind in BUILTIN_ICONS:
        return BUILTIN_ICONS[kind]
    return DEFAULT_ICON


def is_default_icon(kind: str, settings: dict | None = None) -> bool:
    """True when nobody has chosen an icon for this type yet."""
    if not settings:
        return True
    if icon_image_path(kind, settings) is not None:
        return False
    return not (settings.get("kind_icons") or {}).get(kind)


def set_icon(settings: dict, kind: str, value: str | None) -> str:
    """Set or clear a type's text icon. Returns the icon now in effect.

    Clearing also removes any uploaded image, so "use default" puts the
    type back to the default marker whichever kind of icon it had.
    """
    icons = dict(settings.get("kind_icons") or {})
    cleaned = (value or "").strip()
    if cleaned:
        # One glyph is all that fits the column.
        icons[kind] = cleaned[:4]
        clear_icon_image(settings, kind)
    else:
        icons.pop(kind, None)
        clear_icon_image(settings, kind)
    settings["kind_icons"] = icons
    config.save_settings(settings)
    return icon(kind, settings)


# Kept for callers that only want a flat text marker.
def fit_icon(text: str) -> str:
    """Trim a text icon to what its slot holds.

    An emoji is one wide character and fits as it is; plain letters do
    not, and a word like "fndf" would spill over the edges of the box
    and leave the row looking out of line with the ones above it.
    """
    text = (text or "").strip()
    if not text:
        return ""
    if any(ord(ch) > 0x2000 for ch in text):
        return text          # an emoji, already the width of the slot
    return text[:2]


def glyph(kind: str, settings: dict | None = None) -> str:
    return icon(kind, settings)


def is_binary(kind: str) -> bool:
    return kind in BINARY_KINDS


def colour(kind: str) -> str:
    """A stable hex colour for a type's chip.

    Built-ins get hand-picked hues; anything else is hashed onto the colour
    wheel, kept light and saturated enough to read on the dark background.
    """
    fixed = {
        "text": "#6aa9dd",
        "emoji": "#d9a441",
        "image": "#4fb48b",
        "command": "#d2726a",
        "template": "#a07ddb",
    }
    if kind in fixed:
        return fixed[kind]

    digest = hashlib.sha256(kind.encode("utf-8")).digest()
    hue = digest[0] / 255.0
    # Skip the muddy yellow-green band so custom chips stay legible.
    if 0.16 < hue < 0.26:
        hue += 0.12
    red, green, blue = colorsys.hls_to_rgb(hue % 1.0, 0.63, 0.52)
    return "#{:02x}{:02x}{:02x}".format(
        int(red * 255), int(green * 255), int(blue * 255)
    )


def css_for_kinds(kind_list: list[str]) -> str:
    """CSS giving each type's chip its own colour."""
    rules = []
    for kind in kind_list:
        hex_colour = colour(kind)
        safe = slug(kind) or "x"
        rules.append(
            f".chip-{safe} {{ color: {hex_colour}; "
            f"background-color: alpha({hex_colour}, 0.16); "
            f"border-color: alpha({hex_colour}, 0.34); }}\n"
            f".glyph-{safe} {{ color: {hex_colour}; }}"
        )
    return "\n".join(rules)
