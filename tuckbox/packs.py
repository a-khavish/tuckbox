"""Sharing entries between people.

A pack is a zip: manifest.json plus an assets/ directory for image bytes.
Imported entries are namespaced under the pack name so they cannot collide
with local ones, and they are always imported inert - exec_ok is forced off,
whatever the file claims, so installing somebody's pack can never hand them
a command that runs on your machine.
"""

from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

from .db import Database, Entry

PACK_VERSION = 1
_SAFE_NAME = re.compile(r"[^a-z0-9._-]+")


def _slug(name: str) -> str:
    return _SAFE_NAME.sub("-", name.strip().lower()).strip("-") or "pack"


def export_pack(
    db: Database,
    path: Path | str,
    entries: list[Entry] | None = None,
    name: str = "my-snippets",
    author: str = "",
    description: str = "",
) -> int:
    """Write `entries` (default: everything local) to a .tuckbox zip."""
    if entries is None:
        entries = [e for e in db.all_entries() if e.pack is None]

    path = Path(path)
    records = []

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for i, entry in enumerate(entries):
            record = {
                "key": entry.key,
                "kind": entry.kind,
                "body": entry.body,
                "note": entry.note,
                "tags": entry.tags,
                "mime": entry.mime,
                "exec_ok": bool(entry.exec_ok),
            }
            if entry.blob:
                asset = f"assets/{i:04d}.bin"
                zf.writestr(asset, entry.blob)
                record["asset"] = asset
            records.append(record)

        manifest = {
            "version": PACK_VERSION,
            "name": name,
            "author": author,
            "description": description,
            "entries": records,
        }
        zf.writestr("manifest.json", json.dumps(manifest, indent=2))

    return len(records)


def read_manifest(path: Path | str) -> dict:
    """Read a pack's manifest without importing it, so a UI can preview."""
    with zipfile.ZipFile(path) as zf:
        with zf.open("manifest.json") as fh:
            manifest = json.load(fh)

    if not isinstance(manifest, dict) or "entries" not in manifest:
        raise ValueError("Not a tuckbox pack: manifest.json is malformed")
    if manifest.get("version", 0) > PACK_VERSION:
        raise ValueError(
            f"Pack needs a newer tuckbox (format v{manifest['version']})"
        )
    return manifest


def import_pack(
    db: Database,
    path: Path | str,
    pack_name: str | None = None,
    namespace: bool = True,
) -> tuple[str, int, int]:
    """Install a pack. Returns (pack name, imported, skipped).

    `namespace` prefixes every key with the pack name, so somebody else's
    pack can never collide with yours. Restoring your own backup wants the
    opposite - your original keys back - so it passes namespace=False.
    """
    manifest = read_manifest(path)
    pack = _slug(pack_name or manifest.get("name") or Path(path).stem)

    imported = 0
    skipped = 0

    with zipfile.ZipFile(path) as zf:
        for record in manifest["entries"]:
            raw_key = str(record.get("key") or "").strip()
            if not raw_key:
                skipped += 1
                continue

            key = db.unique_key(f"{pack}/{raw_key}" if namespace else raw_key)

            blob = None
            asset = record.get("asset")
            if asset:
                # Guard against a crafted manifest pointing outside the zip.
                if asset.startswith("assets/") and ".." not in asset:
                    try:
                        blob = zf.read(asset)
                    except KeyError:
                        blob = None

            kind = record.get("kind") or "text"
            db.save(
                Entry(
                    key=key,
                    kind=kind if kind in ("text", "emoji", "image", "command",
                                          "template") else "text",
                    body=str(record.get("body") or ""),
                    blob=blob,
                    mime=record.get("mime"),
                    note=str(record.get("note") or ""),
                    tags=str(record.get("tags") or ""),
                    pack=pack if namespace else None,
                    # Never trust a pack with execution rights.
                    exec_ok=False,
                )
            )
            imported += 1

    return pack, imported, skipped
