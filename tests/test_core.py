"""Tests for the parts that don't need a display."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tuckbox.db import Database, Entry, seed_examples  # noqa: E402
from tuckbox import packs  # noqa: E402
from tuckbox.search import search, subsequence_score  # noqa: E402


class TempDB(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "test.db")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()


class TestDatabase(TempDB):
    def test_save_and_fetch(self):
        entry = Entry(key="text=hi", kind="text", body="Hello")
        entry_id = self.db.save(entry)
        self.assertIsNotNone(entry_id)

        fetched = self.db.get(entry_id)
        self.assertEqual(fetched.key, "text=hi")
        self.assertEqual(fetched.body, "Hello")
        self.assertEqual(fetched.display, "text=hi",
                         "the search key is the only name an entry has")

    def test_display_falls_back_to_key(self):
        self.assertEqual(Entry(key="a=b").display, "a=b")

    def test_update_does_not_duplicate(self):
        entry = Entry(key="text=hi", body="one")
        self.db.save(entry)
        entry.body = "two"
        self.db.save(entry)
        self.assertEqual(len(self.db.all_entries()), 1)
        self.assertEqual(self.db.get_by_key("text=hi").body, "two")

    def test_unique_key(self):
        self.db.save(Entry(key="dup", body="x"))
        self.assertEqual(self.db.unique_key("dup"), "dup-2")
        self.db.save(Entry(key="dup-2", body="x"))
        self.assertEqual(self.db.unique_key("dup"), "dup-3")
        self.assertEqual(self.db.unique_key("fresh"), "fresh")

    def test_key_exists_excludes_self(self):
        entry = Entry(key="k", body="x")
        self.db.save(entry)
        self.assertTrue(self.db.key_exists("k"))
        self.assertFalse(self.db.key_exists("k", exclude_id=entry.id))

    def test_bump_use(self):
        entry = Entry(key="k", body="x")
        self.db.save(entry)
        self.db.bump_use(entry.id)
        self.db.bump_use(entry.id)
        self.assertEqual(self.db.get(entry.id).uses, 2)

    def test_kind_counts(self):
        self.db.save(Entry(key="a", kind="emoji", body="x"))
        self.db.save(Entry(key="b", kind="emoji", body="y"))
        self.db.save(Entry(key="c", kind="text", body="z"))
        self.assertEqual(self.db.kind_counts(), {"emoji": 2, "text": 1})

    def test_image_blob_round_trip(self):
        blob = bytes(range(256))
        entry = Entry(key="img=x", kind="image", blob=blob, mime="image/png")
        self.db.save(entry)
        self.assertEqual(self.db.get(entry.id).blob, blob)

    def test_preview_for_image_reports_size(self):
        entry = Entry(key="i", kind="image", blob=b"\x00" * 2048, mime="image/png")
        self.assertIn("image/png", entry.preview())
        self.assertIn("KB", entry.preview())

    def test_preview_collapses_whitespace(self):
        entry = Entry(key="t", body="a\n\n  b\tc")
        self.assertEqual(entry.preview(), "a b c")

    def test_preview_truncates(self):
        entry = Entry(key="t", body="x" * 200)
        self.assertEqual(len(entry.preview(50)), 50)

    def test_tag_list(self):
        self.assertEqual(Entry(key="k", tags=" a , b ,,c ").tag_list,
                         ["a", "b", "c"])

    def test_seed_only_once(self):
        self.assertGreater(seed_examples(self.db), 0)
        self.assertEqual(seed_examples(self.db), 0)


class TestSearch(TempDB):
    def setUp(self):
        super().setUp()
        for entry in [
            Entry(key="emoji=laugh", kind="emoji",
                  body="😂", tags="emoji,face,funny"),
            Entry(key="emoji=heart", kind="emoji",
                  body="❤️", tags="emoji,love"),
            Entry(key="email=template-eng", kind="template", body="Hi", tags="email,english"),
            Entry(key="email=template-fre", kind="template", body="Bonjour", tags="email,french"),
            Entry(key="email=template-spa", kind="template", body="Hola", tags="email,spanish"),
            Entry(key="img=laugh", kind="image", blob=b"x", mime="image/png", tags="funny"),
            Entry(key="cmd=laugh", kind="command", body="echo haha"),
        ]:
            self.db.save(entry)
        self.entries = self.db.all_entries()

    def test_prefix_groups_a_namespace(self):
        hits = search(self.entries, "email=template-")
        self.assertEqual(len(hits), 3)
        self.assertTrue(all(h.key.startswith("email=template-") for h in hits))

    def test_narrowing_reaches_one(self):
        hits = search(self.entries, "email=template-fre")
        self.assertEqual(hits[0].key, "email=template-fre")

    def test_mixed_kinds_for_one_word(self):
        hits = search(self.entries, "laugh")
        kinds = {h.kind for h in hits}
        self.assertEqual(kinds, {"emoji", "image", "command"})

    def test_exact_key_wins(self):
        hits = search(self.entries, "cmd=laugh")
        self.assertEqual(hits[0].key, "cmd=laugh")

    def test_kind_filter(self):
        hits = search(self.entries, "laugh", kinds={"image"})
        self.assertEqual([h.key for h in hits], ["img=laugh"])

    def test_kind_filter_alone(self):
        hits = search(self.entries, "", kinds={"template"})
        self.assertEqual(len(hits), 3)

    def test_a_type_name_finds_its_entries(self):
        hits = search(self.entries, "template")
        self.assertEqual({h.kind for h in hits}, {"template"})

    def test_fields_can_be_narrowed_to_the_key(self):
        hits = search(self.entries, "french", fields=("key",))
        self.assertEqual(hits, [])

    def test_fields_can_be_narrowed_to_keywords(self):
        hits = search(self.entries, "french", fields=("tags",))
        self.assertEqual(hits[0].key, "email=template-fre")

    def test_a_plain_phrase_needs_no_punctuation(self):
        self.db.save(Entry(key="go to the project folder", kind="command",
                           body="cd ~/projects", tags="cd,folder"))
        hits = search(self.db.all_entries(), "go to the project")
        self.assertEqual(hits[0].key, "go to the project folder")

    def test_tag_match(self):
        hits = search(self.entries, "french")
        self.assertEqual(hits[0].key, "email=template-fre")

    def test_keyword_match(self):
        hits = search(self.entries, "love")
        self.assertEqual(hits[0].key, "emoji=heart")

    def test_fuzzy_subsequence(self):
        hits = search(self.entries, "emjlgh")
        self.assertTrue(hits)
        self.assertEqual(hits[0].key, "emoji=laugh")

    def test_empty_query_returns_everything(self):
        self.assertEqual(len(search(self.entries, "")), len(self.entries))

    def test_no_match_returns_nothing(self):
        self.assertEqual(search(self.entries, "zzzzqqq"), [])

    def test_limit_is_respected(self):
        self.assertEqual(len(search(self.entries, "", limit=2)), 2)

    def test_use_count_breaks_ties(self):
        spa = self.db.get_by_key("email=template-spa")
        for _ in range(10):
            self.db.bump_use(spa.id)
        hits = search(self.db.all_entries(), "email=template-")
        self.assertEqual(hits[0].key, "email=template-spa")

    def test_case_insensitive(self):
        self.assertEqual(search(self.entries, "LAUGH")[0].kind in
                         {"emoji", "image", "command"}, True)

    def test_content_is_never_searched(self):
        """Body text is deliberately outside the search."""
        self.assertEqual(search(self.entries, "Bonjour"), [])
        self.assertEqual(search(self.entries, "echo haha"), [])

    def test_subsequence_rejects_non_subsequence(self):
        self.assertIsNone(subsequence_score("xyz", "abc"))

    def test_subsequence_prefers_contiguous(self):
        tight = subsequence_score("abc", "abcdefgh")
        loose = subsequence_score("abc", "axxbxxcxx")
        self.assertGreater(tight, loose)


class TestPacks(TempDB):
    def test_round_trip(self):
        self.db.save(Entry(key="text=a", kind="text", body="alpha",
                           tags="x,y"))
        self.db.save(Entry(key="img=b", kind="image", blob=b"\x89PNG-ish",
                           mime="image/png"))

        path = Path(self.tmp.name) / "out.tuckbox"
        count = packs.export_pack(self.db, path, name="demo pack")
        self.assertEqual(count, 2)
        self.assertTrue(path.is_file())

        manifest = packs.read_manifest(path)
        self.assertEqual(manifest["name"], "demo pack")

        pack, imported, skipped = packs.import_pack(self.db, path)
        self.assertEqual((pack, imported, skipped), ("demo-pack", 2, 0))

        keys = {e.key for e in self.db.all_entries()}
        self.assertIn("demo-pack/text=a", keys)
        self.assertIn("demo-pack/img=b", keys)

        imported_img = self.db.get_by_key("demo-pack/img=b")
        self.assertEqual(imported_img.blob, b"\x89PNG-ish")
        self.assertEqual(imported_img.pack, "demo-pack")

    def test_imported_commands_are_inert(self):
        self.db.save(Entry(key="cmd=danger", kind="command",
                           body="rm -rf /tmp/x", exec_ok=True))
        path = Path(self.tmp.name) / "p.tuckbox"
        packs.export_pack(self.db, path, name="p")
        packs.import_pack(self.db, path)

        imported = self.db.get_by_key("p/cmd=danger")
        self.assertFalse(imported.exec_ok,
                         "a pack must never arrive with execution allowed")

    def test_import_twice_does_not_collide(self):
        self.db.save(Entry(key="text=a", body="alpha"))
        path = Path(self.tmp.name) / "p.tuckbox"
        packs.export_pack(self.db, path, name="p")
        packs.import_pack(self.db, path)
        packs.import_pack(self.db, path)
        keys = {e.key for e in self.db.all_entries()}
        self.assertIn("p/text=a", keys)
        self.assertIn("p/text=a-2", keys)

    def test_rejects_rubbish(self):
        bad = Path(self.tmp.name) / "bad.tuckbox"
        bad.write_bytes(b"not a zip at all")
        with self.assertRaises(Exception):
            packs.read_manifest(bad)

    def test_delete_pack(self):
        self.db.save(Entry(key="text=a", body="alpha"))
        path = Path(self.tmp.name) / "p.tuckbox"
        packs.export_pack(self.db, path, name="p")
        packs.import_pack(self.db, path)
        self.assertEqual(self.db.delete_pack("p"), 1)
        self.assertEqual(self.db.packs(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
