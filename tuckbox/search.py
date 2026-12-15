"""Ranked search over entries.

Ranking order, strongest first:
  exact key, key prefix, label prefix, key substring, label substring,
  tag hit, fuzzy subsequence on key, fuzzy subsequence on label.
Ties break on how often the entry has been used.

`emoji=laugh` needs no special handling: keys contain the `=` themselves,
so typing `emoji=la` is an ordinary prefix match. `@kind` tokens filter by
kind, e.g. `@image laugh`.
"""

from __future__ import annotations

from .db import Entry



def subsequence_score(needle: str, haystack: str) -> int | None:
    """Score a fuzzy match, or None if `needle` isn't a subsequence.

    Rewards matches that start early and run contiguously, so "etp" scores
    better against "etemplate" than against "excellent-tapestry-plan".
    """
    if not needle:
        return 0

    pos = 0
    first = None
    runs = 0
    last_hit = -2

    for ch in needle:
        found = haystack.find(ch, pos)
        if found < 0:
            return None
        if first is None:
            first = found
        if found == last_hit + 1:
            runs += 1
        last_hit = found
        pos = found + 1

    spread = last_hit - (first or 0) + 1
    density = int(100 * len(needle) / max(spread, 1))
    head_bonus = max(0, 30 - (first or 0))
    return density + runs * 6 + head_bonus


FIELDS = ("key", "tags", "kind")


def score_entry(entry: Entry, query: str,
                fields: tuple[str, ...] = FIELDS,
                kind_name: str = "") -> int | None:
    """Score one entry against a lowercase query, or None for no match.

    Only the search key, the keywords and the type are ever matched.
    Content is deliberately left out: searching it turns one typed word
    into a pile of entries that merely mention it, and the thing being
    looked for ends up buried.
    """
    if not query:
        return min(entry.uses, 99)

    key = entry.key.lower() if "key" in fields else ""
    tags = [t.lower() for t in entry.tag_list] if "tags" in fields else []
    kind = (kind_name or entry.kind).lower() if "kind" in fields else ""
    recency = min(entry.uses, 99)

    if key == query:
        return 10000 + recency
    if kind and kind == query:
        return 8800 + recency

    if key.startswith(query):
        # A shorter remainder means a closer match.
        return 5000 - min(len(key) - len(query), 500) + recency

    if any(t == query for t in tags):
        return 3500 + recency
    if kind and kind.startswith(query):
        return 3300 + recency

    if query in key:
        return 3000 - min(key.index(query), 100) + recency

    if any(query in t for t in tags):
        return 2000 + recency
    if kind and query in kind:
        return 1800 + recency

    fuzzy_key = subsequence_score(query, key)
    if fuzzy_key is not None:
        return 1000 + fuzzy_key + recency

    return None


def search(entries: list[Entry], raw_query: str, limit: int = 40,
           kinds: set[str] | None = None,
           fields: tuple[str, ...] = FIELDS,
           kind_names: dict[str, str] | None = None) -> list[Entry]:
    """Filter and rank `entries`. Returns the entries carrying scores.

    `kinds` narrows to those types, `fields` says which parts of an
    entry may be matched. Both come from buttons in the window rather
    than from anything the user has to type.
    """
    query = " ".join(raw_query.lower().split())
    names = kind_names or {}

    hits: list[Entry] = []
    for entry in entries:
        if kinds and entry.kind not in kinds:
            continue
        score = score_entry(entry, query, fields,
                            names.get(entry.kind, entry.kind))
        if score is None:
            continue
        entry.score = score
        hits.append(entry)

    hits.sort(key=lambda e: (-e.score, e.key))
    return hits[:limit]
