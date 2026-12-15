"""The editor's save logic, exercised without driving the widgets.

ui_manager imports GTK at module level, so these skip where PyGObject is
absent. Run them with the interpreter that has it:

    python3.12 -m unittest discover -s tests
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    import gi

    gi.require_version("Gtk", "4.0")
    from tuckbox.ui_manager import ManagerWindow

    HAVE_GTK = True
except (ImportError, ValueError):
    ManagerWindow = None
    HAVE_GTK = False

from tuckbox.db import Database, Entry  # noqa: E402


def _buffer(text: str):
    buf = mock.Mock()
    buf.get_text.return_value = text
    buf.get_start_iter.return_value = None
    buf.get_end_iter.return_value = None
    return buf


@unittest.skipUnless(HAVE_GTK, "PyGObject/GTK4 not available")
class TestSaveLogic(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "e.db")
        self.existing = Entry(key="emoji=fire", kind="emoji", label="Fire",
                              body="🔥")
        self.db.save(self.existing)

        self.notes = []
        self.said = []

        self.fake = mock.Mock()
        self.fake.db = self.db
        self.fake.current = None
        self.fake._overwrite_armed = None
        self.fake._pending_blob = None
        self.fake._pending_mime = None
        self.fake._note = self.notes.append
        self.fake._say = lambda *a, **k: self.said.append(a)

        # _collect delegates the arming to these; the real ones drive
        # widgets, so stand in for just the state they own.
        def arm(key, clash):
            self.fake._overwrite_armed = key
            self.notes.append(
                f"“{key}” exists. Press “Confirm overwrite” to replace "
                f"{clash.display}."
            )

        def disarm():
            self.fake._overwrite_armed = None

        self.fake._arm_overwrite = arm
        self.fake._disarm_overwrite = disarm
        self.fake._selected_kind.return_value = "emoji"
        self.fake.f_key.get_text.return_value = "emoji=fire"
        self.fake.f_label.get_text.return_value = "New fire"
        self.fake.f_tags.get_text.return_value = "hot"
        self.fake._note_text.return_value = ""
        self.fake.f_exec.get_active.return_value = False
        self.fake.f_body.get_buffer.return_value = _buffer("NEW CONTENT")
        self.fake._content_mode.return_value = "text"

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def _collect(self):
        return ManagerWindow._collect(self.fake)

    def test_first_save_of_a_duplicate_is_refused_and_arms(self):
        self.assertIsNone(self._collect())
        self.assertEqual(self.fake._overwrite_armed, "emoji=fire")
        self.assertTrue(any("Confirm overwrite" in n for n in self.notes))

    def test_second_save_overwrites_the_existing_row(self):
        self._collect()                      # arms
        entry = self._collect()              # confirms
        self.assertIsNotNone(entry)
        self.assertEqual(entry.id, self.existing.id,
                         "must write into the row that owns the key")

    def test_overwrite_keeps_the_original_created_date(self):
        self._collect()
        entry = self._collect()
        self.assertEqual(entry.created, self.db.get(self.existing.id).created)

    def test_overwriting_does_not_add_a_row(self):
        self._collect()
        entry = self._collect()
        self.db.save(entry)
        self.assertEqual(len(self.db.all_entries()), 1)
        self.assertEqual(self.db.get_by_key("emoji=fire").body, "NEW CONTENT")

    def test_a_fresh_key_saves_without_confirmation(self):
        self.fake.f_key.get_text.return_value = "emoji=brand-new"
        entry = self._collect()
        self.assertIsNotNone(entry)
        self.assertIsNone(entry.id)

    def test_editing_the_same_entry_is_not_a_clash(self):
        self.fake.current = self.existing
        entry = self._collect()
        self.assertIsNotNone(entry, "editing an entry is not a duplicate")
        self.assertEqual(entry.id, self.existing.id)

    def test_empty_key_is_refused(self):
        self.fake.f_key.get_text.return_value = "   "
        self.assertIsNone(self._collect())
        self.assertTrue(any("key is required" in n for n in self.notes))

    def test_empty_content_is_refused(self):
        self.fake.f_key.get_text.return_value = "emoji=new"
        self.fake.f_body.get_buffer.return_value = _buffer("   ")
        self.assertIsNone(self._collect())
        self.assertTrue(any("empty" in n for n in self.notes))

    def test_image_mode_without_a_file_is_refused(self):
        self.fake.f_key.get_text.return_value = "img=new"
        self.fake._selected_kind.return_value = "image"
        self.fake._content_mode.return_value = "image"
        self.assertIsNone(self._collect())
        self.assertTrue(any("file" in n.lower() for n in self.notes))

    def test_exec_flag_only_sticks_on_commands(self):
        self.fake.f_key.get_text.return_value = "emoji=new"
        self.fake.f_exec.get_active.return_value = True
        entry = self._collect()
        self.assertFalse(entry.exec_ok, "only commands may be executable")


if __name__ == "__main__":
    unittest.main(verbosity=2)


@unittest.skipUnless(HAVE_GTK, "PyGObject/GTK4 not available")
class TestDirtyDetection(unittest.TestCase):
    """_is_dirty decides whether navigating away needs a prompt."""

    def setUp(self):
        self.entry = Entry(id=7, key="a=1", kind="text", label="Label",
                           body="body", tags="x,y", exec_ok=False)
        self.fake = mock.Mock()
        self.fake._loading = False
        self.fake.view = "editor"
        self.fake.current = self.entry
        self.fake._pending_blob = None
        self.fake._selected_kind.return_value = "text"
        self.fake.f_key.get_text.return_value = "a=1"
        self.fake.f_label.get_text.return_value = "Label"
        self.fake.f_tags.get_text.return_value = "x,y"
        self.fake._note_text.return_value = ""
        self.fake.f_exec.get_active.return_value = False
        self.fake.f_body.get_buffer.return_value = _buffer("body")
        self.fake._form_state = lambda: ManagerWindow._form_state(self.fake)

    def _dirty(self):
        return ManagerWindow._is_dirty(self.fake)

    def test_untouched_form_is_clean(self):
        self.assertFalse(self._dirty())

    def test_changed_body_is_dirty(self):
        self.fake.f_body.get_buffer.return_value = _buffer("something else")
        self.assertTrue(self._dirty())

    def test_changed_key_is_dirty(self):
        self.fake.f_key.get_text.return_value = "a=2"
        self.assertTrue(self._dirty())

    def test_a_swapped_in_file_is_dirty(self):
        self.fake._pending_blob = b"\x89PNG new"
        self.assertTrue(self._dirty())

    def test_a_dropped_file_is_dirty(self):
        self.fake.current.blob = b"\x89PNG was here"
        self.fake._pending_blob = None
        self.assertTrue(self._dirty())

    def test_changed_tags_is_dirty(self):
        self.fake.f_tags.get_text.return_value = "x"
        self.fake._note_text.return_value = ""
        self.assertTrue(self._dirty())

    def test_changed_type_is_dirty(self):
        self.fake._selected_kind.return_value = "command"
        self.assertTrue(self._dirty())

    def test_changed_exec_flag_is_dirty(self):
        self.fake.f_exec.get_active.return_value = True
        self.assertTrue(self._dirty())

    def test_a_new_image_is_dirty(self):
        self.fake._pending_blob = b"\x89PNG"
        self.assertTrue(self._dirty())

    def test_blank_new_entry_form_is_clean(self):
        self.fake.current = None
        for field in ("f_key", "f_label", "f_tags"):
            getattr(self.fake, field).get_text.return_value = ""
        self.fake.f_body.get_buffer.return_value = _buffer("")
        self.assertFalse(self._dirty(),
                         "an empty new-entry form is not unsaved work")

    def test_partly_filled_new_entry_is_dirty(self):
        self.fake.current = None
        self.fake.f_key.get_text.return_value = "new=thing"
        self.fake.f_label.get_text.return_value = ""
        self.fake.f_tags.get_text.return_value = ""
        self.fake._note_text.return_value = ""
        self.fake.f_body.get_buffer.return_value = _buffer("")
        self.assertTrue(self._dirty())

    def test_whitespace_only_body_is_not_work(self):
        self.fake.current = None
        for field in ("f_key", "f_label", "f_tags"):
            getattr(self.fake, field).get_text.return_value = ""
        self.fake.f_body.get_buffer.return_value = _buffer("   \n  ")
        self.assertFalse(self._dirty())

    def test_preferences_is_never_dirty(self):
        self.fake.view = "settings"
        self.fake.f_body.get_buffer.return_value = _buffer("changed")
        self.assertFalse(self._dirty(),
                         "preferences save as they change")

    def test_loading_suppresses_the_check(self):
        self.fake._loading = True
        self.fake.f_body.get_buffer.return_value = _buffer("changed")
        self.assertFalse(self._dirty())


@unittest.skipUnless(HAVE_GTK, "PyGObject/GTK4 not available")
class TestContentMode(unittest.TestCase):
    """Any type may hold text or a picture; the switch decides, not the type."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "m.db")
        self.notes = []

        self.fake = mock.Mock()
        self.fake.db = self.db
        self.fake.current = None
        self.fake._overwrite_armed = None
        self.fake._pending_blob = None
        self.fake._pending_mime = None
        self.fake._note = self.notes.append
        self.fake._say = lambda *a, **k: None
        self.fake._disarm_overwrite = lambda: None
        self.fake.f_key.get_text.return_value = "notes=diagram"
        self.fake.f_label.get_text.return_value = "Sprint diagram"
        self.fake.f_tags.get_text.return_value = ""
        self.fake._note_text.return_value = ""
        self.fake.f_exec.get_active.return_value = False
        self.fake.f_body.get_buffer.return_value = _buffer("")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def _collect(self):
        return ManagerWindow._collect(self.fake)

    def test_a_custom_type_can_hold_an_image(self):
        self.fake._selected_kind.return_value = "meeting-notes"
        self.fake._content_mode.return_value = "image"
        self.fake._pending_blob = b"\x89PNG fake"
        self.fake._pending_mime = "image/png"
        entry = self._collect()
        self.assertIsNotNone(entry)
        self.assertEqual(entry.kind, "meeting-notes")
        self.assertEqual(entry.blob, b"\x89PNG fake")
        self.assertEqual(entry.body, "")

    def test_image_mode_without_a_file_is_refused(self):
        self.fake._selected_kind.return_value = "recipes"
        self.fake._content_mode.return_value = "image"
        self.assertIsNone(self._collect())
        self.assertTrue(any("file" in n.lower() for n in self.notes))

    def test_the_image_type_can_hold_plain_text(self):
        self.fake._selected_kind.return_value = "image"
        self.fake._content_mode.return_value = "text"
        self.fake.f_body.get_buffer.return_value = _buffer("just words")
        entry = self._collect()
        self.assertIsNotNone(entry)
        self.assertEqual(entry.body, "just words")
        self.assertIsNone(entry.blob)

    def test_switching_to_text_drops_a_previously_loaded_image(self):
        self.fake._selected_kind.return_value = "meeting-notes"
        self.fake._content_mode.return_value = "text"
        self.fake._pending_blob = b"leftover"
        self.fake.f_body.get_buffer.return_value = _buffer("words win")
        entry = self._collect()
        self.assertIsNone(entry.blob)
        self.assertIsNone(entry.mime)
        self.assertEqual(entry.body, "words win")

    def test_text_mode_still_needs_something_typed(self):
        self.fake._selected_kind.return_value = "text"
        self.fake._content_mode.return_value = "text"
        self.assertIsNone(self._collect())
        self.assertTrue(any("empty" in n.lower() for n in self.notes))

    def test_an_image_entry_survives_a_save_and_reload(self):
        self.fake._selected_kind.return_value = "recipes"
        self.fake._content_mode.return_value = "image"
        self.fake._pending_blob = b"\x89PNG fake"
        self.fake._pending_mime = "image/jpeg"
        self.db.save(self._collect())
        back = self.db.get_by_key("notes=diagram")
        self.assertEqual(back.blob, b"\x89PNG fake")
        self.assertEqual(back.mime, "image/jpeg")
        self.assertEqual(back.kind, "recipes")


@unittest.skipUnless(HAVE_GTK, "PyGObject/GTK4 not available")
class TestSheetArming(unittest.TestCase):
    """From sheet: first press previews, second press imports.

    The second press used to reopen the file chooser for ever, because
    the armed file was cleared at the top of the same method that looks
    for it.
    """

    def setUp(self):
        self.fake = mock.Mock()
        self.fake._sheet_armed = None
        self.opened = []
        self.imported = []
        self.fake._import_armed_sheet = self.imported.append

    def _press(self):
        with mock.patch("tuckbox.ui_files.open_file") as opener:
            opener.side_effect = lambda *a, **k: self.opened.append(a[1])
            ManagerWindow._choose_sheet(self.fake)

    def test_the_first_press_opens_the_chooser(self):
        self._press()
        self.assertEqual(len(self.opened), 1)
        self.assertEqual(self.imported, [])

    def test_the_second_press_imports_instead_of_reopening(self):
        self._press()
        self.fake._sheet_armed = "/tmp/book.xlsx"
        self._press()
        self.assertEqual(len(self.opened), 1, "it reopened the chooser")
        self.assertEqual(self.imported, ["/tmp/book.xlsx"])

    def test_the_armed_file_is_cleared_once_used(self):
        self.fake._sheet_armed = "/tmp/book.xlsx"
        self._press()
        self.assertIsNone(self.fake._sheet_armed)

    def test_a_third_press_opens_the_chooser_again(self):
        self.fake._sheet_armed = "/tmp/book.xlsx"
        self._press()
        self._press()
        self.assertEqual(len(self.opened), 1)
        self.assertEqual(self.imported, ["/tmp/book.xlsx"])
