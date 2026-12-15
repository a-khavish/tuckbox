"""Tests for types, sorting, dates and shortcut handling."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tuckbox import kinds, sheets, shortcuts  # noqa: E402
from tuckbox.db import Database, Entry, format_size  # noqa: E402


class TestKinds(unittest.TestCase):
    def setUp(self):
        self.settings = {"custom_kinds": []}
        patcher = mock.patch("tuckbox.config.save_settings", lambda *_a: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_builtins_are_listed_first(self):
        listed = kinds.all_kinds(self.settings)
        self.assertEqual(listed[:5], kinds.BUILTIN)

    def test_adding_a_custom_type(self):
        key, error = kinds.add_custom(self.settings, "SQL Queries")
        self.assertEqual(key, "sql-queries")
        self.assertIsNone(error)
        self.assertIn("sql-queries", kinds.all_kinds(self.settings))

    def test_custom_type_label_is_readable(self):
        self.assertEqual(kinds.label("sql-queries"), "Sql Queries")

    def test_empty_name_is_rejected(self):
        key, error = kinds.add_custom(self.settings, "   ")
        self.assertIsNone(key)
        self.assertIn("name", error)

    def test_a_duplicate_type_is_refused(self):
        kinds.add_custom(self.settings, "Meeting Notes")
        key, error = kinds.add_custom(self.settings, "meeting-notes")
        self.assertIsNone(key)
        self.assertIn("already exists", error)
        self.assertEqual(self.settings["custom_kinds"], ["meeting-notes"])

    def test_duplicate_check_ignores_spacing_and_case(self):
        kinds.add_custom(self.settings, "Meeting Notes")
        for variant in ("  MEETING   NOTES ", "meeting notes", "Meeting-Notes"):
            key, error = kinds.add_custom(self.settings, variant)
            self.assertIsNone(key, variant)
            self.assertIn("already exists", error, variant)

    def test_the_shipped_names_are_free_to_use(self):
        """Nothing is reserved: Text and the rest are yours to make."""
        settings = {"custom_kinds": []}
        for name in ("Text", "Emoji", "Image", "Command", "Template"):
            key, err = kinds.add_custom(settings, name)
            self.assertIsNotNone(key, name)
            self.assertIsNone(err, name)
        self.assertEqual(len(settings["custom_kinds"]), 5)

    def test_a_type_already_in_the_database_is_refused(self):
        key, error = kinds.add_custom(
            self.settings, "From A Pack", known=["from-a-pack"]
        )
        self.assertIsNone(key)
        self.assertIn("already exists", error)

    def test_new_types_start_with_the_default_icon(self):
        key, _ = kinds.add_custom(self.settings, "Recipes")
        self.assertEqual(kinds.icon(key, self.settings), kinds.DEFAULT_ICON)
        self.assertTrue(kinds.is_default_icon(key, self.settings))

    def test_builtin_icons_are_not_the_default_marker(self):
        for name in kinds.BUILTIN:
            self.assertNotEqual(kinds.icon(name, self.settings),
                                kinds.DEFAULT_ICON, name)

    def test_setting_an_icon_sticks(self):
        key, _ = kinds.add_custom(self.settings, "Recipes")
        self.assertEqual(kinds.set_icon(self.settings, key, "🍲"), "🍲")
        self.assertFalse(kinds.is_default_icon(key, self.settings))

    def test_clearing_an_icon_restores_the_default(self):
        key, _ = kinds.add_custom(self.settings, "Recipes")
        kinds.set_icon(self.settings, key, "🍲")
        self.assertEqual(kinds.set_icon(self.settings, key, ""),
                         kinds.DEFAULT_ICON)
        self.assertTrue(kinds.is_default_icon(key, self.settings))

    def test_a_builtin_icon_can_be_overridden(self):
        kinds.set_icon(self.settings, "text", "✍️")
        self.assertEqual(kinds.icon("text", self.settings), "✍️")

    def test_an_overlong_icon_is_trimmed(self):
        key, _ = kinds.add_custom(self.settings, "Recipes")
        value = kinds.set_icon(self.settings, key, "abcdefgh")
        self.assertLessEqual(len(value), 4)

    def test_slug_strips_punctuation(self):
        self.assertEqual(kinds.slug("Meeting Notes!!"), "meeting-notes")
        self.assertEqual(kinds.slug("a///b"), "a-b")

    def test_a_name_already_in_use_is_refused(self):
        settings = {"custom_kinds": []}
        kinds.add_custom(settings, "Recipes")
        key, err = kinds.add_custom(settings, "recipes")
        self.assertIsNone(key)
        self.assertIn("already", err.lower())
        self.assertEqual(settings["custom_kinds"], ["recipes"])

    def test_a_fresh_install_has_no_types_at_all(self):
        self.assertEqual(kinds.all_kinds({}), [])
        self.assertEqual(kinds.BUILTIN, [])

    def test_a_type_in_the_library_shows_even_if_never_declared(self):
        """An imported pack can bring entries of a type nobody made."""
        self.assertEqual(kinds.all_kinds({}, ["from-a-pack"]),
                         ["from-a-pack"])

    def test_removing_a_custom_type(self):
        kinds.add_custom(self.settings, "sql")
        kinds.remove_custom(self.settings, "sql")
        self.assertNotIn("sql", kinds.all_kinds(self.settings))

    def test_kinds_found_in_the_database_are_included(self):
        listed = kinds.all_kinds(self.settings, extra=["from-a-pack"])
        self.assertIn("from-a-pack", listed)

    def test_colours_are_stable_and_distinct(self):
        first = kinds.colour("sql")
        self.assertEqual(first, kinds.colour("sql"))
        self.assertNotEqual(first, kinds.colour("notes"))

    def test_colour_is_a_hex_triplet(self):
        for name in ("sql", "notes", "a", "zzz-long-name"):
            value = kinds.colour(name)
            self.assertRegex(value, r"^#[0-9a-f]{6}$")

    def test_css_covers_every_kind(self):
        css = kinds.css_for_kinds(["text", "sql"])
        self.assertIn(".chip-text", css)
        self.assertIn(".chip-sql", css)

    def test_only_images_are_binary(self):
        self.assertTrue(kinds.is_binary("image"))
        self.assertFalse(kinds.is_binary("text"))
        self.assertFalse(kinds.is_binary("sql"))


class TestSortingAndDates(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "t.db")
        now = int(time.time())
        for index, (key, created, uses) in enumerate([
            ("charlie", now - 300, 5),
            ("alpha", now - 100, 1),
            ("bravo", now - 200, 9),
        ]):
            entry = Entry(key=key, body="x", created=created, uses=uses)
            self.db.save(entry)
            self.db.conn.execute(
                "UPDATE entries SET created = ?, uses = ?, last_used = ? "
                "WHERE id = ?",
                (created, uses, created + index, entry.id),
            )
        self.db.conn.commit()

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def _keys(self, order):
        return [e.key for e in self.db.all_entries(order=order)]

    def test_alphabetical(self):
        self.assertEqual(self._keys("key"), ["alpha", "bravo", "charlie"])

    def test_reverse_alphabetical(self):
        self.assertEqual(self._keys("key_desc"), ["charlie", "bravo", "alpha"])

    def test_newest_first(self):
        self.assertEqual(self._keys("created"), ["alpha", "bravo", "charlie"])

    def test_oldest_first(self):
        self.assertEqual(self._keys("created_asc"), ["charlie", "bravo", "alpha"])

    def test_most_used(self):
        self.assertEqual(self._keys("uses")[0], "bravo")

    def test_unknown_order_falls_back_to_name(self):
        self.assertEqual(self._keys("nonsense"), ["alpha", "bravo", "charlie"])

    def test_every_advertised_order_works(self):
        for order in Database.ORDERS:
            self.assertEqual(len(self.db.all_entries(order=order)), 3, order)

    def test_created_text_is_populated(self):
        entry = self.db.get_by_key("alpha")
        self.assertTrue(entry.created_text())
        self.assertIn(time.strftime("%Y"), entry.created_text())

    def test_created_text_empty_when_unknown(self):
        self.assertEqual(Entry(key="k", created=0).created_text(), "")

    def test_used_text_reports_never(self):
        self.assertEqual(Entry(key="k").used_text(), "never used")

    def test_new_entries_get_a_created_stamp(self):
        entry = Entry(key="fresh", body="x")
        self.db.save(entry)
        self.assertGreater(self.db.get(entry.id).created, 0)

    def test_format_size_units(self):
        self.assertEqual(format_size(12), "12 B")
        self.assertEqual(format_size(2048), "2 KB")
        self.assertEqual(format_size(3 * 1024 * 1024), "3.0 MB")


class TestShortcutParsing(unittest.TestCase):
    def test_parses_modifiers(self):
        mods, key = shortcuts.parse_accel("<Control><Alt>space")
        self.assertEqual(mods, ["Control", "Alt"])
        self.assertEqual(key, "space")

    def test_super_is_recognised(self):
        mods, key = shortcuts.parse_accel("<Super>space")
        self.assertEqual(mods, ["Super"])
        self.assertEqual(key, "space")

    def test_primary_maps_to_control(self):
        mods, _ = shortcuts.parse_accel("<Primary>k")
        self.assertEqual(mods, ["Control"])

    def test_modifier_order_is_normalised(self):
        first, _ = shortcuts.parse_accel("<Shift><Control>a")
        second, _ = shortcuts.parse_accel("<Control><Shift>a")
        self.assertEqual(first, second)

    def test_rejects_empty(self):
        self.assertIsNone(shortcuts.parse_accel(""))
        self.assertIsNone(shortcuts.parse_accel("<Control>"))

    def test_pretty_is_human(self):
        self.assertEqual(shortcuts.pretty("<Control><Alt>F1"), "Ctrl + Alt + F1")
        self.assertEqual(shortcuts.pretty(""), "None set")

    def test_portal_syntax(self):
        self.assertEqual(shortcuts.to_portal("<Super>space"), "LOGO+space")
        self.assertEqual(shortcuts.to_portal("<Control><Shift>p"), "CTRL+SHIFT+p")

    def test_hyprland_syntax(self):
        self.assertEqual(shortcuts.to_hyprland("<Alt>F1"), "ALT, F1")

    def test_sway_syntax(self):
        self.assertEqual(shortcuts.to_sway("<Super>space"), "Mod4+space")

    def test_nothing_is_bound_by_default(self):
        """A key free on one desktop is taken on the next, so none is picked."""
        self.assertEqual(shortcuts.DEFAULT_ACCEL, "")
        self.assertIsNone(shortcuts.parse_accel(shortcuts.DEFAULT_ACCEL))

    def test_the_shipped_settings_carry_no_shortcut(self):
        from tuckbox import config
        self.assertEqual(config.DEFAULTS["shortcut"], "")

    def test_compositor_lines_mention_the_command(self):
        for name in ("hyprland", "sway", "niri", "river"):
            with mock.patch("tuckbox.integration.compositor", lambda n=name: n):
                line = shortcuts.compositor_line("<Alt>F1")
                self.assertIsNotNone(line, name)
                self.assertIn("pick", line, name)

    def test_no_compositor_means_no_line(self):
        with mock.patch("tuckbox.integration.compositor", lambda: None):
            self.assertIsNone(shortcuts.compositor_line("<Alt>F1"))

    def test_apply_rejects_rubbish(self):
        ok, message = shortcuts.apply("not-an-accel")
        self.assertFalse(ok)
        self.assertIn("valid", message)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestSheets(unittest.TestCase):
    def setUp(self):
        from tuckbox import sheets
        self.sheets = sheets
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.db = Database(self.dir / "s.db")
        self.settings = {"custom_kinds": []}
        patcher = mock.patch("tuckbox.config.save_settings", lambda *_a: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def _csv(self, text: str) -> Path:
        path = self.dir / "in.csv"
        path.write_text(text, encoding="utf-8")
        return path

    def test_template_round_trips(self):
        path = self.sheets.write_template(self.dir / "t.csv")
        report = self.sheets.import_sheet(self.db, path, self.settings)
        self.assertEqual(report.added, 4)
        self.assertEqual(report.total_skipped, 0)

    def test_header_spellings_are_flexible(self):
        path = self._csv("Trigger,Type,Content,Keywords\n"
                         "a thing,text,hello,one\n")
        mapping, _ = self.sheets.preview(path)
        self.assertEqual(set(mapping), {"key", "kind", "body", "tags"})

    def test_a_title_column_is_no_longer_taken(self):
        """Entries have one name now, so a Title column is ignored."""
        path = self._csv("Key,Type,Title,Content\n"
                         "a thing,text,Something else,hello\n")
        mapping, _ = self.sheets.preview(path)
        self.assertNotIn("label", mapping)

    def test_missing_columns_explain_themselves(self):
        path = self._csv("colour,size\nred,big\n")
        with self.assertRaises(self.sheets.SheetError) as caught:
            self.sheets.preview(path)
        self.assertIn("key", str(caught.exception))

    def test_image_rows_are_skipped_with_a_reason(self):
        path = self._csv("key,kind,body\n"
                         "img=x,image,cannot-work\n"
                         "text=y,text,fine\n")
        report = self.sheets.import_sheet(self.db, path, self.settings)
        self.assertEqual(report.skipped_image, 1)
        self.assertEqual(report.added, 1)
        self.assertTrue(any("image" in p for p in report.problems))

    def test_duplicates_are_skipped_not_overwritten(self):
        path = self._csv("key,body\nk=1,first\n")
        self.sheets.import_sheet(self.db, path, self.settings)
        self._csv("key,body\nk=1,second\n")
        report = self.sheets.import_sheet(self.db, path, self.settings)
        self.assertEqual(report.skipped_duplicate, 1)
        self.assertEqual(self.db.get_by_key("k=1").body, "first")

    def test_overwrite_updates_in_place(self):
        path = self._csv("key,body\nk=1,first\n")
        self.sheets.import_sheet(self.db, path, self.settings)
        self._csv("key,body\nk=1,second\n")
        report = self.sheets.import_sheet(
            self.db, path, self.settings, overwrite=True
        )
        self.assertEqual(report.updated, 1)
        self.assertEqual(self.db.get_by_key("k=1").body, "second")

    def test_empty_rows_are_skipped(self):
        path = self._csv("key,body\n,nothing\nk=1,\nk=2,ok\n")
        report = self.sheets.import_sheet(self.db, path, self.settings)
        self.assertEqual(report.added, 1)
        self.assertEqual(report.skipped_empty, 2)

    def test_unknown_type_becomes_a_new_kind(self):
        path = self._csv("key,kind,body\nq=1,SQL Queries,SELECT 1\n")
        report = self.sheets.import_sheet(self.db, path, self.settings)
        self.assertEqual(report.added, 1)
        self.assertIn("sql-queries", report.new_kinds)
        self.assertEqual(self.db.get_by_key("q=1").kind, "sql-queries")

    def test_sheets_never_grant_execution(self):
        path = self._csv("key,kind,body\nc=1,command,rm -rf /tmp/x\n")
        self.sheets.import_sheet(self.db, path, self.settings)
        self.assertFalse(self.db.get_by_key("c=1").exec_ok,
                         "a spreadsheet must not be able to arm a command")

    def test_semicolon_delimited_file(self):
        path = self._csv("key;kind;body\nk=1;text;hello there\n")
        report = self.sheets.import_sheet(self.db, path, self.settings)
        self.assertEqual(report.added, 1)

    def test_multiline_body_survives(self):
        path = self._csv('key,body\nk=1,"line one\nline two"\n')
        self.sheets.import_sheet(self.db, path, self.settings)
        self.assertIn("\n", self.db.get_by_key("k=1").body)

    def test_unsupported_extension_is_refused(self):
        bad = self.dir / "x.pdf"
        bad.write_bytes(b"%PDF")
        with self.assertRaises(self.sheets.SheetError):
            self.sheets.read_rows(bad)

    def test_missing_file_is_refused(self):
        with self.assertRaises(self.sheets.SheetError):
            self.sheets.read_rows(self.dir / "nope.csv")

    @unittest.skipUnless(
        importlib.util.find_spec("openpyxl"), "openpyxl not installed"
    )
    def test_xlsx_round_trip(self):
        path = self.sheets.write_template(self.dir / "t.xlsx")
        report = self.sheets.import_sheet(self.db, path, self.settings)
        self.assertEqual(report.added, 4)

    def test_summary_reads_sensibly(self):
        report = self.sheets.SheetReport(added=2, skipped_image=1)
        self.assertIn("2 added", report.summary())
        self.assertIn("image", report.summary())
        self.assertEqual(self.sheets.SheetReport().summary(),
                         "Nothing to import.")


class TestDuplicateLookups(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "d.db")
        self.a = Entry(key="a=1", label="Shared label", body="same text")
        self.b = Entry(key="b=1", label="Other", body="different")
        self.db.save(self.a)
        self.db.save(self.b)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_finds_a_duplicate_label(self):
        found = self.db.find_by_label("Shared label")
        self.assertIsNotNone(found)
        self.assertEqual(found.key, "a=1")

    def test_label_match_ignores_case(self):
        self.assertIsNotNone(self.db.find_by_label("shared LABEL"))

    def test_excludes_the_entry_being_edited(self):
        self.assertIsNone(
            self.db.find_by_label("Shared label", exclude_id=self.a.id)
        )

    def test_finds_identical_content(self):
        found = self.db.find_by_body("same text")
        self.assertEqual(found.key, "a=1")

    def test_blank_lookups_find_nothing(self):
        self.assertIsNone(self.db.find_by_label("   "))
        self.assertIsNone(self.db.find_by_body(""))

    def test_content_lookup_excludes_self(self):
        self.assertIsNone(
            self.db.find_by_body("same text", exclude_id=self.a.id)
        )


class TestIconImages(unittest.TestCase):
    def setUp(self):
        from tuckbox import config, kinds as kinds_mod

        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.kinds = kinds_mod

        patches = [
            mock.patch.object(config, "DATA_DIR", self.dir / "data"),
            mock.patch.object(kinds_mod, "ICON_DIR", self.dir / "icons"),
            mock.patch.object(config, "save_settings", lambda *_a: None),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

        self.settings = {"custom_kinds": [], "kind_icons": {},
                         "kind_icon_files": {}}
        self.png = self.dir / "logo.png"
        self.png.write_bytes(bytes.fromhex(
            "89504e470d0a1a0a0000000d49484452000000010000000108060000"
            "001f15c4890000000d4944415478da63f8ffff3f0005fe02fea6b7d4"
            "0c0000000049454e44ae426082"
        ))

    def tearDown(self):
        self.tmp.cleanup()

    def test_uploading_copies_the_file_in(self):
        stored, error = self.kinds.set_icon_image(
            self.settings, "text", self.png
        )
        self.assertIsNone(error)
        self.assertTrue(stored.is_file())
        self.assertNotEqual(stored, self.png, "it must be a copy")

    def test_the_icon_survives_losing_the_original(self):
        self.kinds.set_icon_image(self.settings, "text", self.png)
        self.png.unlink()
        self.assertIsNotNone(
            self.kinds.icon_image_path("text", self.settings)
        )

    def test_an_image_counts_as_customised(self):
        self.kinds.set_icon_image(self.settings, "text", self.png)
        self.assertFalse(self.kinds.is_default_icon("text", self.settings))

    def test_an_image_replaces_a_text_icon(self):
        self.kinds.set_icon(self.settings, "text", "✍️")
        self.kinds.set_icon_image(self.settings, "text", self.png)
        self.assertNotIn("text", self.settings["kind_icons"])

    def test_a_text_icon_removes_the_image(self):
        self.kinds.set_icon_image(self.settings, "text", self.png)
        self.kinds.set_icon(self.settings, "text", "✍️")
        self.assertIsNone(self.kinds.icon_image_path("text", self.settings))

    def test_use_default_clears_an_uploaded_image(self):
        self.kinds.set_icon_image(self.settings, "text", self.png)
        self.assertEqual(self.kinds.set_icon(self.settings, "text", ""),
                         self.kinds.BUILTIN_ICONS["text"])
        self.assertIsNone(self.kinds.icon_image_path("text", self.settings))
        self.assertTrue(self.kinds.is_default_icon("text", self.settings))

    def test_uploading_twice_leaves_one_file(self):
        self.kinds.set_icon_image(self.settings, "text", self.png)
        other = self.dir / "second.png"
        other.write_bytes(self.png.read_bytes()
                          if self.png.exists() else b"\x89PNG")
        self.kinds.set_icon_image(self.settings, "text", other)
        self.assertEqual(
            len(list((self.dir / "icons").glob("text.*"))), 1
        )

    def test_a_missing_file_is_refused(self):
        stored, error = self.kinds.set_icon_image(
            self.settings, "text", self.dir / "nope.png"
        )
        self.assertIsNone(stored)
        self.assertIn("No such file", error)

    def test_a_non_image_is_refused(self):
        doc = self.dir / "notes.txt"
        doc.write_text("hello")
        stored, error = self.kinds.set_icon_image(self.settings, "text", doc)
        self.assertIsNone(stored)
        self.assertIn("not an image", error)

    def test_an_empty_file_is_refused(self):
        empty = self.dir / "empty.png"
        empty.touch()
        stored, error = self.kinds.set_icon_image(self.settings, "text", empty)
        self.assertIsNone(stored)
        self.assertIn("empty", error)

    def test_an_oversized_file_is_refused(self):
        big = self.dir / "big.png"
        big.write_bytes(b"\x00" * (self.kinds.MAX_ICON_BYTES + 1))
        stored, error = self.kinds.set_icon_image(self.settings, "text", big)
        self.assertIsNone(stored)
        self.assertIn("capped", error)

    def test_ico_files_are_accepted(self):
        self.assertIn(".ico", self.kinds.IMAGE_SUFFIXES)
        ico = self.dir / "favicon.ico"
        ico.write_bytes(b"\x00\x00\x01\x00" + b"\x00" * 60)
        stored, error = self.kinds.set_icon_image(self.settings, "text", ico)
        self.assertIsNone(error)
        self.assertEqual(stored.suffix, ".ico")

    def test_a_dangling_reference_falls_back(self):
        stored, _ = self.kinds.set_icon_image(self.settings, "text", self.png)
        stored.unlink()
        self.assertIsNone(self.kinds.icon_image_path("text", self.settings))
        self.assertEqual(self.kinds.icon("text", self.settings),
                         self.kinds.BUILTIN_ICONS["text"])


class TestBulkOperations(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "b.db")
        self.made = []
        for key, kind in [("a=1", "text"), ("a=2", "text"),
                          ("r=1", "recipes"), ("r=2", "recipes"),
                          ("e=1", "emoji")]:
            entry = Entry(key=key, kind=kind, body="x")
            self.db.save(entry)
            self.made.append(entry)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_delete_many_removes_exactly_those(self):
        ids = [e.id for e in self.made[:2]]
        self.assertEqual(self.db.delete_many(ids), 2)
        keys = {e.key for e in self.db.all_entries()}
        self.assertEqual(keys, {"r=1", "r=2", "e=1"})

    def test_delete_many_with_nothing_is_a_no_op(self):
        self.assertEqual(self.db.delete_many([]), 0)
        self.assertEqual(len(self.db.all_entries()), 5)

    def test_delete_many_ignores_unknown_ids(self):
        self.assertEqual(self.db.delete_many([9999]), 0)
        self.assertEqual(len(self.db.all_entries()), 5)

    def test_delete_all_of_them(self):
        self.assertEqual(
            self.db.delete_many([e.id for e in self.made]), 5
        )
        self.assertEqual(self.db.all_entries(), [])

    def test_reassign_kind_moves_entries(self):
        self.assertEqual(self.db.reassign_kind("recipes", "text"), 2)
        self.assertEqual(self.db.kind_counts().get("recipes"), None)
        self.assertEqual(self.db.kind_counts()["text"], 4)

    def test_reassign_keeps_the_content(self):
        self.db.reassign_kind("recipes", "text")
        self.assertEqual(self.db.get_by_key("r=1").body, "x")

    def test_delete_by_kind_removes_the_lot(self):
        self.assertEqual(self.db.delete_by_kind("recipes"), 2)
        self.assertNotIn("recipes", self.db.kind_counts())
        self.assertEqual(len(self.db.all_entries()), 3)

    def test_delete_by_kind_of_an_unused_type(self):
        self.assertEqual(self.db.delete_by_kind("nothing-here"), 0)
        self.assertEqual(len(self.db.all_entries()), 5)


class TestRemovableTypes(unittest.TestCase):
    def setUp(self):
        self.settings = {"custom_kinds": ["recipes"]}

    def test_a_type_in_use_can_be_removed(self):
        settings = {"custom_kinds": ["recipes", "notes"]}
        kinds.remove(settings, "recipes")
        self.assertNotIn("recipes", kinds.all_kinds(settings))
        self.assertIn("notes", kinds.all_kinds(settings))

    def test_a_removed_builtin_stays_gone(self):
        kinds.remove(self.settings, "emoji")
        again = dict(self.settings)
        self.assertNotIn("emoji", kinds.all_kinds(again))

    def test_entries_still_in_the_database_keep_their_type_visible(self):
        kinds.remove(self.settings, "image")
        self.assertIn("image", kinds.all_kinds(self.settings, ["image"]))

    def test_a_removed_type_stays_out_of_the_list(self):
        kinds.remove(self.settings, "recipes")
        self.assertNotIn("recipes", kinds.all_kinds(self.settings))
        self.assertIn("recipes", kinds.removed(self.settings))

    def test_the_name_is_free_again_after_removal(self):
        kinds.remove(self.settings, "template")
        self.assertIsNone(kinds.exists(self.settings, "Template"))
        key, err = kinds.add_custom(self.settings, "Template")
        self.assertIsNone(err)
        self.assertEqual(key, "template")
        self.assertEqual(kinds.removed(self.settings), [])

    def test_restore_undoes_a_removal(self):
        settings = {"custom_kinds": ["notes"]}
        kinds.remove(settings, "notes")
        settings["custom_kinds"] = ["notes"]
        kinds.restore(settings, "notes")
        self.assertIn("notes", kinds.all_kinds(settings))

    def test_removing_them_all_leaves_an_empty_list(self):
        for kind in list(kinds.BUILTIN) + ["recipes"]:
            kinds.remove(self.settings, kind)
        self.assertEqual(kinds.all_kinds(self.settings), [])


class TestGlyphFitting(unittest.TestCase):
    def fit(self, text):
        return kinds.fit_icon(text)

    def test_a_word_is_cut_to_two_letters(self):
        self.assertEqual(self.fit("fndf"), "fn")

    def test_an_emoji_passes_through_whole(self):
        self.assertEqual(self.fit("🖼️"), "🖼️")

    def test_a_single_letter_is_left_alone(self):
        self.assertEqual(self.fit("S"), "S")

    def test_blank_stays_blank(self):
        self.assertEqual(self.fit("   "), "")


class TestSpreadsheetRoundTrip(unittest.TestCase):
    """The shape of file people actually hand this thing."""

    def setUp(self):
        if importlib.util.find_spec("openpyxl") is None:
            self.skipTest("openpyxl not installed")
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "s.db")
        self.settings = {"custom_kinds": []}
        self.path = Path(self.tmp.name) / "entries.xlsx"

        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.append(["Key", "Type", "Content", "Keywords"])
        ws.append(["go to the project folder", "command",
                   "cd ~/projects", "cd, folder"])
        ws.append(["standup notes", "meeting notes",
                   "Attendees:\nYesterday:\nToday:", "standup"])
        ws.append(["tick", "emoji", "✅", "done, yes"])
        notes = wb.create_sheet("Read me")
        notes.append(["ignored"])
        wb.save(self.path)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def _import(self):
        return sheets.import_sheet(self.db, str(self.path), self.settings)

    def test_every_row_lands(self):
        report = self._import()
        self.assertEqual(report.added, 3)
        self.assertEqual(len(self.db.all_entries()), 3)

    def test_only_the_first_sheet_is_read(self):
        self._import()
        self.assertIsNone(self.db.get_by_key("ignored"))

    def test_a_phrase_key_survives_whole(self):
        self._import()
        self.assertIsNotNone(self.db.get_by_key("go to the project folder"))

    def test_line_breaks_in_content_are_kept(self):
        self._import()
        body = self.db.get_by_key("standup notes").body
        self.assertEqual(body.count("\n"), 2)

    def test_an_unknown_type_is_created(self):
        report = self._import()
        self.assertIn("meeting-notes", report.new_kinds)
        self.assertIn("meeting-notes", self.settings["custom_kinds"])

    def test_keywords_are_split_on_commas(self):
        self._import()
        self.assertEqual(
            self.db.get_by_key("go to the project folder").tag_list,
            ["cd", "folder"],
        )

    def test_emoji_come_through_intact(self):
        self._import()
        self.assertEqual(self.db.get_by_key("tick").body, "✅")

    def test_importing_twice_adds_nothing_the_second_time(self):
        self._import()
        again = sheets.import_sheet(self.db, str(self.path), self.settings)
        self.assertEqual(again.added, 0)
        self.assertEqual(len(self.db.all_entries()), 3)


class TestTerminalLookup(unittest.TestCase):
    """`tuckbox ?key` resolving to exactly one thing."""

    def setUp(self):
        from tuckbox import shell
        self.shell = shell
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "t.db")
        for key, body in [
            ("list listening ports", "ss -tulpn"),
            ("list files", "ls -la"),
            ("go to projects", "cd ~/projects"),
        ]:
            self.db.save(Entry(key=key, kind="command", body=body))

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_an_exact_key_wins_outright(self):
        entry = self.shell.resolve(self.db, "list files")
        self.assertEqual(entry.body, "ls -la")

    def test_a_partial_key_resolves_when_only_one_fits(self):
        entry = self.shell.resolve(self.db, "projects")
        self.assertEqual(entry.body, "cd ~/projects")

    def test_an_unknown_key_says_so(self):
        with self.assertRaises(self.shell.NotFound):
            self.shell.resolve(self.db, "nothing like this")

    def test_an_empty_query_is_refused(self):
        with self.assertRaises(self.shell.NotFound):
            self.shell.resolve(self.db, "   ")

    def test_a_file_entry_is_not_offered_to_the_shell(self):
        self.db.save(Entry(key="a picture", kind="image",
                           blob=b"\x89PNG", mime="image/png"))
        with self.assertRaises(self.shell.NotFound):
            self.shell.resolve(self.db, "a picture")

    def test_insert_is_what_happens_unless_asked_otherwise(self):
        self.assertEqual(self.shell.mode_of({}), "insert")
        self.assertEqual(self.shell.mode_of({"terminal_action": "run"}),
                         "run")
        self.assertEqual(self.shell.mode_of({"terminal_action": "???"}),
                         "insert")

    def test_every_shell_gets_a_function_that_defers_to_the_real_command(self):
        for name in ("bash", "zsh", "fish"):
            text = self.shell.snippet(name)
            self.assertIn("command tuckbox", text, name)
            self.assertIn("resolve", text, name)

    def test_an_unknown_shell_is_refused_by_name(self):
        with self.assertRaises(ValueError):
            self.shell.snippet("csh")

    def test_the_rc_line_matches_the_shell(self):
        self.assertIn("shell-init bash", self.shell.rc_line("bash"))
        self.assertIn("source", self.shell.rc_line("fish"))

    def test_the_rc_line_does_nothing_once_tuckbox_is_gone(self):
        """Otherwise every shell start would print an error after removal."""
        self.assertIn("command -v tuckbox", self.shell.rc_line("bash"))
        self.assertIn("command -v tuckbox", self.shell.rc_line("zsh"))
        self.assertIn("type -q tuckbox", self.shell.rc_line("fish"))


class TestDescriptionField(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "d.db")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_a_description_survives_a_save(self):
        self.db.save(Entry(key="ports", body="ss -tulpn",
                           note="which process holds a port"))
        self.assertEqual(self.db.get_by_key("ports").note,
                         "which process holds a port")

    def test_it_defaults_to_nothing(self):
        self.db.save(Entry(key="plain", body="x"))
        self.assertEqual(self.db.get_by_key("plain").note, "")

    def test_it_leads_the_line_under_the_name(self):
        entry = Entry(key="ports", body="ss -tulpn", note="why", tags="net")
        self.assertTrue(entry.subtitle().startswith("why"))

    def test_the_line_copes_without_one(self):
        entry = Entry(key="ports", body="ss -tulpn", tags="net")
        self.assertIn("ss -tulpn", entry.subtitle())
        self.assertNotIn("·  ·", entry.subtitle())

    def test_it_is_never_searched(self):
        self.db.save(Entry(key="ports", body="ss", note="unique-note-word"))
        from tuckbox.search import search
        self.assertEqual(search(self.db.all_entries(), "unique-note-word"), [])


class TestPhraseKeys(unittest.TestCase):
    """Everything after the ? is the key, however it was typed."""

    def setUp(self):
        from tuckbox import shell
        self.shell = shell
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "p.db")
        self.db.save(Entry(key="go to folder downloads", kind="command",
                           body="cd ~/Downloads"))
        self.db.save(Entry(key="go to downloads", kind="command",
                           body="cd ~/Downloads && ls"))

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_a_long_phrase_finds_its_entry(self):
        entry = self.shell.resolve(self.db, "go to folder downloads")
        self.assertEqual(entry.body, "cd ~/Downloads")

    def test_trailing_spaces_are_ignored(self):
        entry = self.shell.resolve(self.db, "go to downloads     ")
        self.assertEqual(entry.body, "cd ~/Downloads && ls")

    def test_leading_spaces_are_ignored(self):
        entry = self.shell.resolve(self.db, "   go to downloads")
        self.assertEqual(entry.body, "cd ~/Downloads && ls")

    def test_doubled_spaces_inside_are_ignored(self):
        entry = self.shell.resolve(self.db, "go  to   downloads")
        self.assertEqual(entry.body, "cd ~/Downloads && ls")

    def test_a_tab_counts_as_a_space(self):
        entry = self.shell.resolve(self.db, "go\tto\tdownloads")
        self.assertEqual(entry.body, "cd ~/Downloads && ls")

    def test_case_does_not_matter(self):
        entry = self.shell.resolve(self.db, "GO TO Downloads")
        self.assertEqual(entry.body, "cd ~/Downloads && ls")

    def test_the_longer_key_is_not_shadowed_by_the_shorter_one(self):
        """An exact phrase wins even though another key is a prefix of it."""
        entry = self.shell.resolve(self.db, "go to folder downloads")
        self.assertEqual(entry.key, "go to folder downloads")

    def test_tidy_leaves_a_normal_key_alone(self):
        self.assertEqual(self.shell.tidy("go to downloads"),
                         "go to downloads")

    def test_each_shell_takes_the_whole_line_after_the_question_mark(self):
        for name in ("bash", "zsh"):
            self.assertIn('"$*"', self.shell.snippet(name), name)
        self.assertIn("string join", self.shell.snippet("fish"))

    def test_zsh_turns_off_globbing_after_defining_the_function(self):
        text = self.shell.snippet("zsh")
        self.assertIn("noglob", text)
        self.assertLess(text.index("tuckbox() {"), text.index("alias"),
                        "the alias would expand inside the definition")


class TestDescriptionInLists(unittest.TestCase):
    def test_a_multiline_description_is_flattened_for_the_row(self):
        entry = Entry(key="k", body="b",
                      note="first line\nsecond line\n\nthird")
        line = entry.subtitle()
        self.assertNotIn("\n", line)
        self.assertIn("first line second line third", line)

    def test_a_very_long_description_is_cut(self):
        entry = Entry(key="k", body="b", note="word " * 60)
        self.assertLessEqual(len(entry.subtitle().split("·")[0].strip()), 70)


class TestFishQuirks(unittest.TestCase):
    """fish needs more care than the other two shells."""

    def setUp(self):
        from tuckbox import shell
        self.shell = shell

    def test_the_question_mark_is_tested_with_a_regex(self):
        """A glob test breaks once qmark-noglob is on, and fails silently."""
        text = self.shell.snippet("fish")
        self.assertIn("string match -qr", text)
        self.assertNotIn("string match -q '\\?*'", text)

    def test_both_ways_round_the_wildcard_are_offered(self):
        text = self.shell.snippet("fish")
        self.assertIn("qmark-noglob", text)
        self.assertIn('"?go to downloads"', text)

    def test_the_note_names_the_flag(self):
        note = self.shell.NOTES["fish"]
        self.assertIn("set -U fish_features qmark-noglob", note)

    def test_the_other_shells_need_no_note(self):
        self.assertNotIn("bash", self.shell.NOTES)
        self.assertNotIn("zsh", self.shell.NOTES)


class TestShellFunctionMarker(unittest.TestCase):
    """A shell opened before setup ran has no function, and cannot say so."""

    def setUp(self):
        from tuckbox import shell
        self.shell = shell

    def test_every_snippet_exports_the_marker(self):
        for name in ("bash", "zsh", "fish"):
            self.assertIn(self.shell.MARKER, self.shell.snippet(name), name)

    def test_the_marker_is_set_before_the_function_is_used(self):
        """It must survive even if the function body is never called."""
        for name in ("bash", "zsh", "fish"):
            text = self.shell.snippet(name)
            self.assertLess(text.index(self.shell.MARKER),
                            text.index("resolve"), name)

    def test_fish_sets_it_as_an_environment_variable(self):
        self.assertIn("set -gx TUCKBOX_SHELL_FUNCTION 1",
                      self.shell.snippet("fish"))

    def test_the_posix_shells_export_it(self):
        for name in ("bash", "zsh"):
            self.assertIn("export TUCKBOX_SHELL_FUNCTION=1",
                          self.shell.snippet(name), name)


class TestPasteBackendChoice(unittest.TestCase):
    """Having a tool installed is not the same as it working here."""

    def setUp(self):
        from tuckbox import clipboard
        self.clipboard = clipboard

    def _with(self, session, compositor, tools):
        return (
            mock.patch.object(self.clipboard, "session_type",
                              return_value=session),
            mock.patch("tuckbox.integration.compositor",
                       return_value=compositor),
            mock.patch("shutil.which",
                       side_effect=lambda n: f"/usr/bin/{n}"
                       if n in tools else None),
        )

    def _available(self, session, compositor, tools):
        a, b, c = self._with(session, compositor, tools)
        with a, b, c:
            return self.clipboard.paste_available()

    def test_wtype_is_chosen_on_a_wlroots_compositor(self):
        self.assertEqual(
            self._available("wayland", "sway", {"wtype", "ydotool"}), "wtype")

    def test_gnome_gets_ydotool_even_when_wtype_is_installed(self):
        """wtype speaks a protocol GNOME does not implement."""
        self.assertEqual(
            self._available("wayland", None, {"wtype", "ydotool"}), "ydotool")

    def test_x11_gets_xdotool(self):
        self.assertEqual(
            self._available("x11", None, {"xdotool", "ydotool"}), "xdotool")

    def test_nothing_installed_means_no_backend(self):
        self.assertIsNone(self._available("wayland", None, set()))

    def test_the_problem_names_the_tool_to_install(self):
        a, b, c = self._with("wayland", None, set())
        with a, b, c:
            self.assertIn("ydotool", self.clipboard.paste_problem())
        a, b, c = self._with("wayland", "sway", set())
        with a, b, c:
            self.assertIn("wtype", self.clipboard.paste_problem())
        a, b, c = self._with("x11", None, set())
        with a, b, c:
            self.assertIn("xdotool", self.clipboard.paste_problem())

    def test_ydotool_without_its_daemon_is_reported(self):
        a, b, c = self._with("wayland", None, {"ydotool"})
        with a, b, c, \
             mock.patch.object(self.clipboard, "_ydotoold_running",
                               return_value=False), \
             mock.patch("os.access", return_value=True), \
             mock.patch("pathlib.Path.exists", return_value=True):
            self.assertIn("ydotoold", self.clipboard.paste_problem())

    def test_a_working_setup_reports_no_problem(self):
        a, b, c = self._with("x11", None, {"xdotool"})
        with a, b, c:
            self.assertIsNone(self.clipboard.paste_problem())


class TestFocusPolicyReport(unittest.TestCase):
    """A desktop set to 'strict' overrides anything the app can do."""

    def _gsettings(self, value, code=0):
        from tuckbox import integration
        result = mock.Mock(returncode=code, stdout=f"'{value}'\n")
        return mock.patch.object(integration.subprocess, "run",
                                 return_value=result)

    def test_smart_is_reported_without_a_complaint(self):
        from tuckbox import integration
        with self._gsettings("smart"):
            self.assertEqual(integration.focus_policy(), ("smart", None))

    def test_strict_names_the_setting_and_how_to_change_it(self):
        from tuckbox import integration
        with self._gsettings("strict"):
            value, trouble = integration.focus_policy()
        self.assertEqual(value, "strict")
        self.assertIn("focus-new-windows", trouble)
        self.assertIn("smart", trouble)

    def test_a_desktop_without_gsettings_says_nothing(self):
        from tuckbox import integration
        with mock.patch.object(integration.subprocess, "run",
                               side_effect=FileNotFoundError):
            self.assertEqual(integration.focus_policy(), ("unknown", None))

    def test_a_failed_lookup_says_nothing(self):
        from tuckbox import integration
        with self._gsettings("", code=1):
            self.assertEqual(integration.focus_policy(), ("unknown", None))


class TestManualContent(unittest.TestCase):
    """The manual is prose, but its shape still has to hold."""

    def setUp(self):
        from tuckbox import manual
        self.manual = manual

    def test_every_section_has_a_heading_and_something_in_it(self):
        for heading, blocks in self.manual.SECTIONS:
            self.assertTrue(heading.strip(), "a section has no heading")
            self.assertTrue(blocks, f"{heading!r} is empty")

    def test_every_block_is_a_kind_the_renderer_knows(self):
        known = {"p", "list", "rows", "tip", "image"}
        for heading, blocks in self.manual.SECTIONS:
            for kind, _content in blocks:
                self.assertIn(kind, known, f"{heading}: unknown block {kind}")

    def test_row_blocks_are_pairs_of_real_text(self):
        for heading, blocks in self.manual.SECTIONS:
            for kind, content in blocks:
                if kind != "rows":
                    continue
                for pair in content:
                    self.assertEqual(len(pair), 2, f"{heading}: not a pair")
                    term, meaning = pair
                    self.assertTrue(term.strip(), f"{heading}: blank term")
                    self.assertTrue(meaning.strip(),
                                    f"{heading}: {term} explains nothing")

    def test_no_markup_leaks_into_the_prose(self):
        """render() escapes, so raw tags here would show up literally."""
        for heading, blocks in self.manual.SECTIONS:
            for kind, content in blocks:
                if kind == "image":
                    continue
                texts = ([content] if isinstance(content, str)
                         else [t for pair in content for t in pair]
                         if kind == "rows" else list(content))
                for text in texts:
                    self.assertNotIn("<b>", text, f"{heading}: markup in text")
                    self.assertNotIn("</", text, f"{heading}: markup in text")

    def test_every_picture_the_manual_names_is_actually_shipped(self):
        """A missing file is skipped silently, so nothing else catches it."""
        import pathlib as _p

        assets = _p.Path(self.manual.__file__).parent / "assets" / "manual"
        named = [content[0]
                 for _heading, blocks in self.manual.SECTIONS
                 for kind, content in blocks if kind == "image"]
        self.assertTrue(named, "the manual has no pictures at all")
        for name in named:
            self.assertTrue((assets / name).is_file(),
                            f"manual names {name}, which is not in assets")

    def test_pictures_carry_a_caption(self):
        for _heading, blocks in self.manual.SECTIONS:
            for kind, content in blocks:
                if kind != "image":
                    continue
                name, caption = content
                self.assertTrue(caption.strip(), f"{name} has no caption")

    def test_the_manual_documents_every_setting_that_exists(self):
        """The thing most likely to rot: a setting added and not written up.

        Pulls the switch and field labels straight out of the settings
        page source and checks each one is named somewhere in the manual.
        """
        import pathlib
        import re

        source = (pathlib.Path(self.manual.__file__).parent
                  / "ui_manager.py").read_text()
        start = source.index("def _build_settings_page")
        end = source.index("def ", source.index("return scroller", start))
        page = source[start:end]

        labels = set(re.findall(r'_switch_row\(\s*self\.\w+,\s*"([^"]+)"', page))
        labels |= set(re.findall(r'_field\(\s*\n?\s*"([^"]+)"', page))
        self.assertGreater(len(labels), 8, "label scrape found almost nothing")

        documented = " ".join(
            term + " " + meaning
            for _heading, blocks in self.manual.SECTIONS
            for kind, content in blocks if kind == "rows"
            for term, meaning in content
        )
        missing = [l for l in labels if l not in documented]
        self.assertEqual(missing, [],
                         f"settings with no entry in the manual: {missing}")
