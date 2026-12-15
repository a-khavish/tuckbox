"""SQLite storage for snippet entries.

One table. `kind` is a column, not a folder, so the picker can search
everything at once and the manager's sections are just saved filters over
the same rows.
"""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id        INTEGER PRIMARY KEY,
    key       TEXT    NOT NULL UNIQUE,
    kind      TEXT    NOT NULL DEFAULT 'text',
    label     TEXT    NOT NULL DEFAULT '',
    note      TEXT    NOT NULL DEFAULT '',
    body      TEXT    NOT NULL DEFAULT '',
    blob      BLOB,
    mime      TEXT,
    tags      TEXT    NOT NULL DEFAULT '',
    pack      TEXT,
    exec_ok   INTEGER NOT NULL DEFAULT 0,
    uses      INTEGER NOT NULL DEFAULT 0,
    last_used INTEGER NOT NULL DEFAULT 0,
    created   INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_entries_kind ON entries(kind);
CREATE INDEX IF NOT EXISTS idx_entries_key  ON entries(key);
CREATE INDEX IF NOT EXISTS idx_entries_uses ON entries(uses DESC);
"""


def format_size(nbytes: int) -> str:
    """Human size that doesn't round small files away to '0 KB'."""
    if nbytes < 1024:
        return f"{nbytes} B"
    if nbytes < 1024 * 1024:
        return f"{nbytes / 1024:.0f} KB"
    return f"{nbytes / (1024 * 1024):.1f} MB"


@dataclass
class Entry:
    """One thing the user can insert."""

    id: int | None = None
    key: str = ""
    kind: str = "text"
    label: str = ""
    body: str = ""
    blob: bytes | None = None
    mime: str | None = None
    tags: str = ""
    pack: str | None = None
    note: str = ""
    exec_ok: bool = False
    uses: int = 0
    last_used: int = 0
    created: int = 0

    # Not persisted: set by the search layer.
    score: int = field(default=0, compare=False)

    @property
    def display(self) -> str:
        """What the entry is called. The search key, and only that.

        Older libraries may still carry a separate label; it is kept in
        the file so nothing is lost, but it is no longer shown or
        searched — one name is less to think about and less to mistype.
        """
        return self.key

    @property
    def tag_list(self) -> list[str]:
        return [t.strip() for t in self.tags.split(",") if t.strip()]

    def subtitle(self) -> str:
        """The line under the name: what it holds, then its keywords.

        The name is the search key now, so repeating the key here would
        just print it twice.
        """
        if self.blob:
            held = f"{self.mime or 'file'} · {format_size(len(self.blob))}"
        else:
            held = " ".join((self.body or "").split())[:70]
        tags = ", ".join(self.tag_list)
        # A description can run to several lines; the row gets one.
        note = " ".join((self.note or "").split())[:70]
        parts = [p for p in (note, held, tags) if p]
        return "   ·   ".join(parts)

    def created_text(self, fmt: str = "%d %b %Y, %H:%M") -> str:
        """When this entry was added, for display. Empty if unknown."""
        if not self.created:
            return ""
        return time.strftime(fmt, time.localtime(self.created))

    def used_text(self, fmt: str = "%d %b %Y, %H:%M") -> str:
        if not self.last_used:
            return "never used"
        return time.strftime(fmt, time.localtime(self.last_used))

    def preview(self, limit: int = 90) -> str:
        """One-line summary for the picker."""
        if self.kind == "image":
            size = len(self.blob or b"")
            return f"{self.mime or 'image'} · {format_size(size)}"
        text = " ".join(self.body.split())
        if len(text) > limit:
            return text[: limit - 1] + "…"
        return text

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Entry:
        return cls(
            id=row["id"],
            key=row["key"],
            kind=row["kind"],
            label=row["label"],
            body=row["body"],
            blob=row["blob"],
            mime=row["mime"],
            tags=row["tags"],
            pack=row["pack"],
            note=row["note"] if "note" in row.keys() else "",
            exec_ok=bool(row["exec_ok"]),
            uses=row["uses"],
            last_used=row["last_used"],
            created=row["created"],
        )


class Database:
    def __init__(self, path: Path | str | None = None):
        config.ensure_dirs()
        self.path = Path(path) if path else config.DB_PATH
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)
        self._add_missing_columns()
        self.conn.commit()

    # ---------------------------------------------------------------- read

    # How the library can be sorted. The picker always ranks by relevance,
    # so these only apply to the manager's list.
    ORDERS = {
        "key": ("Name A–Z", "key COLLATE NOCASE ASC"),
        "key_desc": ("Name Z–A", "key COLLATE NOCASE DESC"),
        "created": ("Newest first", "created DESC, key ASC"),
        "created_asc": ("Oldest first", "created ASC, key ASC"),
        "uses": ("Most used", "uses DESC, key ASC"),
        "used": ("Recently used", "last_used DESC, uses DESC, key ASC"),
        "kind": ("Type", "kind ASC, key COLLATE NOCASE ASC"),
    }

    @classmethod
    def order_clause(cls, order: str) -> str:
        return cls.ORDERS.get(order, cls.ORDERS["key"])[1]

    @staticmethod
    def _order(by_key: bool) -> str:
        """The picker wants what you reach for most; the library wants A-Z."""
        return "key COLLATE NOCASE ASC" if by_key else "uses DESC, key ASC"

    def all_entries(self, by_key: bool = False,
                    order: str | None = None) -> list[Entry]:
        clause = self.order_clause(order) if order else self._order(by_key)
        cur = self.conn.execute(f"SELECT * FROM entries ORDER BY {clause}")
        return [Entry.from_row(r) for r in cur]

    def by_kind(self, kind: str, by_key: bool = False,
                order: str | None = None) -> list[Entry]:
        clause = self.order_clause(order) if order else self._order(by_key)
        cur = self.conn.execute(
            f"SELECT * FROM entries WHERE kind = ? ORDER BY {clause}", (kind,)
        )
        return [Entry.from_row(r) for r in cur]

    def get(self, entry_id: int) -> Entry | None:
        cur = self.conn.execute("SELECT * FROM entries WHERE id = ?", (entry_id,))
        row = cur.fetchone()
        return Entry.from_row(row) if row else None

    def get_by_key(self, key: str) -> Entry | None:
        cur = self.conn.execute("SELECT * FROM entries WHERE key = ?", (key,))
        row = cur.fetchone()
        return Entry.from_row(row) if row else None

    def kind_counts(self) -> dict[str, int]:
        cur = self.conn.execute("SELECT kind, COUNT(*) n FROM entries GROUP BY kind")
        return {r["kind"]: r["n"] for r in cur}

    def _add_missing_columns(self) -> None:
        """Bring an older library up to date without touching its rows."""
        have = {row["name"] for row in
                self.conn.execute("PRAGMA table_info(entries)")}
        for name, decl in (("note", "TEXT NOT NULL DEFAULT ''"),):
            if name not in have:
                self.conn.execute(
                    f"ALTER TABLE entries ADD COLUMN {name} {decl}"
                )
        self.conn.commit()

    def packs(self) -> list[str]:
        cur = self.conn.execute(
            "SELECT DISTINCT pack FROM entries WHERE pack IS NOT NULL ORDER BY pack"
        )
        return [r["pack"] for r in cur]

    # --------------------------------------------------------------- write

    def save(self, entry: Entry) -> int:
        """Insert or update. Returns the row id."""
        now = int(time.time())
        if entry.id is None:
            cur = self.conn.execute(
                """INSERT INTO entries
                   (key, kind, label, note, body, blob, mime, tags, pack,
                    exec_ok, uses, last_used, created)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    entry.key,
                    entry.kind,
                    entry.label,
                    entry.note,
                    entry.body,
                    entry.blob,
                    entry.mime,
                    entry.tags,
                    entry.pack,
                    int(entry.exec_ok),
                    entry.uses,
                    entry.last_used,
                    entry.created or now,
                ),
            )
            entry.id = cur.lastrowid
        else:
            self.conn.execute(
                """UPDATE entries SET
                     key=?, kind=?, label=?, note=?, body=?, blob=?, mime=?,
                     tags=?, pack=?, exec_ok=?
                   WHERE id=?""",
                (
                    entry.key,
                    entry.kind,
                    entry.label,
                    entry.note,
                    entry.body,
                    entry.blob,
                    entry.mime,
                    entry.tags,
                    entry.pack,
                    int(entry.exec_ok),
                    entry.id,
                ),
            )
        self.conn.commit()
        return entry.id

    def delete(self, entry_id: int) -> None:
        self.conn.execute("DELETE FROM entries WHERE id = ?", (entry_id,))
        self.conn.commit()

    def delete_many(self, ids: list[int]) -> int:
        """Remove several entries in one transaction."""
        if not ids:
            return 0
        marks = ",".join("?" * len(ids))
        cur = self.conn.execute(
            f"DELETE FROM entries WHERE id IN ({marks})", tuple(ids)
        )
        self.conn.commit()
        return cur.rowcount

    def reassign_kind(self, old: str, new: str) -> int:
        """Move every entry of one type to another type."""
        cur = self.conn.execute(
            "UPDATE entries SET kind = ? WHERE kind = ?", (new, old)
        )
        self.conn.commit()
        return cur.rowcount

    def delete_by_kind(self, kind: str) -> int:
        cur = self.conn.execute("DELETE FROM entries WHERE kind = ?", (kind,))
        self.conn.commit()
        return cur.rowcount

    def delete_pack(self, pack: str) -> int:
        cur = self.conn.execute("DELETE FROM entries WHERE pack = ?", (pack,))
        self.conn.commit()
        return cur.rowcount

    def bump_use(self, entry_id: int) -> None:
        self.conn.execute(
            "UPDATE entries SET uses = uses + 1, last_used = ? WHERE id = ?",
            (int(time.time()), entry_id),
        )
        self.conn.commit()

    def find_by_label(self, label: str,
                      exclude_id: int | None = None) -> Entry | None:
        if not label.strip():
            return None
        cur = self.conn.execute(
            "SELECT * FROM entries WHERE label = ? COLLATE NOCASE "
            "AND (? IS NULL OR id != ?) LIMIT 1",
            (label.strip(), exclude_id, exclude_id),
        )
        row = cur.fetchone()
        return Entry.from_row(row) if row else None

    def find_by_body(self, body: str,
                     exclude_id: int | None = None) -> Entry | None:
        """Another entry holding exactly this content."""
        if not body.strip():
            return None
        cur = self.conn.execute(
            "SELECT * FROM entries WHERE body = ? AND (? IS NULL OR id != ?) "
            "LIMIT 1",
            (body, exclude_id, exclude_id),
        )
        row = cur.fetchone()
        return Entry.from_row(row) if row else None

    def key_exists(self, key: str, exclude_id: int | None = None) -> bool:
        if exclude_id is None:
            cur = self.conn.execute("SELECT 1 FROM entries WHERE key = ?", (key,))
        else:
            cur = self.conn.execute(
                "SELECT 1 FROM entries WHERE key = ? AND id != ?", (key, exclude_id)
            )
        return cur.fetchone() is not None

    def unique_key(self, base: str) -> str:
        """Return `base`, or base-2, base-3... if taken."""
        if not self.key_exists(base):
            return base
        n = 2
        while self.key_exists(f"{base}-{n}"):
            n += 1
        return f"{base}-{n}"

    def close(self) -> None:
        self.conn.close()


def seed_examples(db: Database) -> int:
    """Put a handful of entries in an empty database so the picker isn't blank."""
    if db.all_entries():
        return 0

    examples = [
        Entry(key="emoji=laugh", kind="emoji", body="😂",
              tags="emoji,face,funny"),
        Entry(key="emoji=heart", kind="emoji", body="❤️",
              tags="emoji,love"),
        Entry(key="emoji=shrug", kind="emoji", body=r"¯\_(ツ)_/¯",
              tags="emoji,kaomoji"),
        Entry(key="emoji=check", kind="emoji", body="✅",
              tags="emoji,done"),
        Entry(
            key="email=template-eng",
            kind="template",
            body=(
                "Hi {{name}},\n\n"
                "Thanks for getting in touch. "
                "I'll look into this and come back to you shortly.\n\n"
                "Best regards,\n"
            ),
            tags="email,template,english",
        ),
        Entry(
            key="email=template-fre",
            kind="template",
            body=(
                "Bonjour {{name}},\n\n"
                "Merci de votre message. "
                "Je regarde cela et je reviens vers vous rapidement.\n\n"
                "Cordialement,\n"
            ),
            tags="email,template,french",
        ),
        Entry(
            key="cmd=docker-prune",
            kind="command",
            body="docker system prune -af --volumes",
            tags="docker,cleanup",
        ),
        Entry(
            key="cmd=ports",
            kind="command",
            body="ss -tulpn | grep LISTEN",
            tags="network,debug",
        ),
        Entry(key="text=lorem", kind="text",
              body="Lorem ipsum dolor sit amet, consectetur adipiscing elit.",
              tags="filler,placeholder"),
    ]
    for e in examples:
        db.save(e)
    return len(examples)
