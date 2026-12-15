"""Tests for autostart, desktop entry and uninstall.

Every path is redirected into a temp directory in setUp, so a failing test
can never touch the real ~/.config.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tuckbox import config, integration, notify  # noqa: E402
from tuckbox.db import Database, Entry  # noqa: E402


class IntegrationBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)

        self.data = root / "data" / "tuckbox"
        self.conf = root / "config" / "tuckbox"
        self.cache = root / "cache" / "tuckbox"

        patches = {
            config: {
                "DATA_DIR": self.data,
                "CONFIG_DIR": self.conf,
                "CACHE_DIR": self.cache,
                "DB_PATH": self.data / "snips.db",
                "SETTINGS_PATH": self.conf / "settings.json",
            },
            integration: {
                "AUTOSTART_DIR": root / "config" / "autostart",
                "AUTOSTART_FILE": root / "config" / "autostart" / "tuckbox.desktop",
                "SYSTEMD_DIR": root / "config" / "systemd" / "user",
                "SYSTEMD_UNIT": root / "config" / "systemd" / "user" / "tuckbox.service",
                "DESKTOP_DIR": root / "data" / "applications",
                "DESKTOP_FILE": root / "data" / "applications"
                / "io.tuckbox.Tuckbox.desktop",
                "ICON_DIR": root / "data" / "icons",
                "ICON_FILE": root / "data" / "icons" / "io.tuckbox.Tuckbox.svg",
            },
        }
        for module, values in patches.items():
            for name, value in values.items():
                patcher = mock.patch.object(module, name, value)
                patcher.start()
                self.addCleanup(patcher.stop)

        # Never poke the real systemd or desktop databases from a test.
        no_systemd = mock.patch.object(integration, "has_systemd", lambda: False)
        no_systemd.start()
        self.addCleanup(no_systemd.stop)

        which = mock.patch.object(integration.shutil, "which", lambda _n: None)
        which.start()
        self.addCleanup(which.stop)

        quiet = mock.patch.object(notify, "send", lambda *a, **k: True)
        quiet.start()
        self.addCleanup(quiet.stop)

        no_quit = mock.patch.object(integration, "stop_running_instance",
                                    lambda *a, **k: False)
        no_quit.start()
        self.addCleanup(no_quit.stop)

        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        home_patch = mock.patch.object(integration.Path, "home",
                                       staticmethod(lambda: self.home))
        home_patch.start()
        self.addCleanup(home_patch.stop)

    def tearDown(self):
        self.tmp.cleanup()


class TestAutostart(IntegrationBase):
    def test_disabled_by_default(self):
        state = integration.autostart_state()
        self.assertFalse(state.enabled)
        self.assertIn("will not start", state.describe())

    def test_enable_writes_desktop_entry(self):
        integration.enable_autostart(use_systemd=False)
        self.assertTrue(integration.AUTOSTART_FILE.is_file())

        text = integration.AUTOSTART_FILE.read_text()
        self.assertIn("[Desktop Entry]", text)
        self.assertIn("daemon", text)
        self.assertIn("X-GNOME-Autostart-enabled=true", text)
        self.assertIn("NoDisplay=true", text)

    def test_enable_then_state_reports_on(self):
        integration.enable_autostart(use_systemd=False)
        state = integration.autostart_state()
        self.assertTrue(state.enabled)
        self.assertTrue(state.xdg)
        self.assertIn("Starts at login", state.describe())

    def test_disable_removes_it(self):
        integration.enable_autostart(use_systemd=False)
        integration.disable_autostart()
        self.assertFalse(integration.AUTOSTART_FILE.exists())
        self.assertFalse(integration.autostart_state().enabled)

    def test_disable_when_off_is_harmless(self):
        notes = integration.disable_autostart()
        self.assertIn("not enabled", notes[0])

    def test_enable_is_idempotent(self):
        integration.enable_autostart(use_systemd=False)
        first = integration.AUTOSTART_FILE.read_text()
        integration.enable_autostart(use_systemd=False)
        self.assertEqual(integration.AUTOSTART_FILE.read_text(), first)

    def test_systemd_unit_written_when_requested(self):
        with mock.patch.object(integration, "has_systemd", lambda: True), \
             mock.patch.object(integration.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout=b"", stderr=b"")
            integration.enable_autostart(use_systemd=True)

        self.assertTrue(integration.SYSTEMD_UNIT.is_file())
        unit = integration.SYSTEMD_UNIT.read_text()
        self.assertIn("ExecStart=", unit)
        self.assertIn("Restart=on-failure", unit)
        self.assertIn("graphical-session.target", unit)

    def test_launcher_command_is_runnable(self):
        cmd = integration.launcher_command()
        self.assertTrue(cmd.endswith("daemon"))
        first = cmd.split()[0]
        self.assertTrue(Path(first).exists(), f"{first} should exist")


class TestCompositorHints(IntegrationBase):
    def test_detects_hyprland_from_desktop_var(self):
        with mock.patch.dict(integration.os.environ,
                             {"XDG_CURRENT_DESKTOP": "Hyprland"}, clear=True):
            self.assertEqual(integration.compositor(), "hyprland")
            self.assertIn("exec-once", integration.wlroots_hint())

    def test_detects_sway_from_socket(self):
        with mock.patch.dict(integration.os.environ,
                             {"SWAYSOCK": "/run/x"}, clear=True):
            self.assertEqual(integration.compositor(), "sway")

    def test_gnome_gets_no_hint(self):
        with mock.patch.dict(integration.os.environ,
                             {"XDG_CURRENT_DESKTOP": "GNOME"}, clear=True):
            self.assertIsNone(integration.compositor())
            self.assertIsNone(integration.wlroots_hint())

    def test_every_hint_names_the_daemon(self):
        for name, hint in integration.WLROOTS_HINTS.items():
            self.assertIn("tuckbox", hint, name)
            self.assertIn("daemon", hint, name)


class TestDesktopEntry(IntegrationBase):
    def test_installs_icon_and_launcher(self):
        written = integration.install_desktop_entry()
        # One icon and one launcher per place the menu might read, so
        # an unusual XDG_DATA_HOME does not hide the entry.
        self.assertGreaterEqual(len(written), 2)
        self.assertTrue(any(p.suffix == ".desktop" for p in written))
        self.assertTrue(any(p.suffix == ".svg" for p in written))
        self.assertTrue(integration.ICON_FILE.is_file())
        self.assertTrue(integration.DESKTOP_FILE.is_file())

        self.assertIn("<svg", integration.ICON_FILE.read_text())
        entry = integration.DESKTOP_FILE.read_text()
        self.assertIn("Exec=", entry)
        self.assertIn("manage", entry)
        self.assertIn(f"Icon={integration.ICON_NAME}", entry)

    def test_menu_entry_does_not_launch_the_daemon(self):
        integration.install_desktop_entry()
        self.assertNotIn("daemon", integration.DESKTOP_FILE.read_text())

    def test_ensure_creates_it_when_missing(self):
        self.assertFalse(integration.DESKTOP_FILE.exists())
        self.assertTrue(integration.ensure_desktop_entry())
        self.assertTrue(integration.DESKTOP_FILE.is_file())

    def test_ensure_is_a_no_op_once_present(self):
        integration.ensure_desktop_entry()
        self.assertFalse(integration.ensure_desktop_entry(),
                         "second run should not rewrite the entry")

    def test_ensure_repairs_a_stale_exec_line(self):
        integration.ensure_desktop_entry()
        integration.DESKTOP_FILE.write_text(
            "[Desktop Entry]\nExec=/somewhere/old/tuckbox manage\n"
        )
        self.assertTrue(integration.ensure_desktop_entry())
        self.assertIn(f"Exec={integration.menu_command()}",
                      integration.DESKTOP_FILE.read_text())

    def test_ensure_recreates_a_deleted_icon(self):
        integration.ensure_desktop_entry()
        integration.ICON_FILE.unlink()
        self.assertTrue(integration.ensure_desktop_entry())
        self.assertTrue(integration.ICON_FILE.is_file())


class TestUninstall(IntegrationBase):
    def _populate(self) -> None:
        db = Database(config.DB_PATH)
        db.save(Entry(key="text=keepme", body="precious"))
        db.close()
        integration.enable_autostart(use_systemd=False)
        integration.install_desktop_entry()

    def test_removes_everything_by_default(self):
        self._populate()
        integration.uninstall(remove_package=False)

        self.assertFalse(integration.AUTOSTART_FILE.exists())
        self.assertFalse(integration.DESKTOP_FILE.exists())
        self.assertFalse(integration.ICON_FILE.exists())
        self.assertFalse(config.DATA_DIR.exists())
        self.assertFalse(config.CONFIG_DIR.exists())

    def test_writes_a_backup_before_deleting(self):
        self._populate()
        report = integration.uninstall(remove_package=False)

        self.assertIsNotNone(report.backup, "a backup should be written")
        self.assertTrue(report.backup.is_file())
        self.assertFalse(config.DATA_DIR.exists())

    def test_the_backup_can_be_imported_again(self):
        self._populate()
        report = integration.uninstall(remove_package=False)

        from tuckbox import packs

        restored = Database(config.DB_PATH)
        pack, imported, _ = packs.import_pack(restored, report.backup)
        keys = {e.key for e in restored.all_entries()}
        restored.close()
        self.assertEqual(imported, 1)
        self.assertIn(f"{pack}/text=keepme", keys)

    def test_no_backup_when_asked(self):
        self._populate()
        report = integration.uninstall(backup=False, remove_package=False)
        self.assertIsNone(report.backup)
        self.assertFalse(config.DATA_DIR.exists())

    def test_keep_library_spares_it(self):
        self._populate()
        report = integration.uninstall(keep_library=True, remove_package=False)

        self.assertFalse(integration.DESKTOP_FILE.exists())
        self.assertTrue(config.DB_PATH.is_file(), "library must survive")
        self.assertIsNone(report.backup, "no backup needed when keeping it")

        db = Database(config.DB_PATH)
        self.assertIsNotNone(db.get_by_key("text=keepme"))
        db.close()

    def test_removable_paths_default_includes_the_library(self):
        self._populate()
        paths = integration.removable_paths()
        self.assertIn(config.DATA_DIR, paths)
        self.assertIn(integration.AUTOSTART_FILE, paths)

    def test_removable_paths_with_keep_excludes_the_library(self):
        self._populate()
        paths = integration.removable_paths(keep_library=True)
        self.assertNotIn(config.DATA_DIR, paths)
        self.assertIn(integration.DESKTOP_FILE, paths)

    def test_report_lists_what_went(self):
        self._populate()
        report = integration.uninstall(remove_package=False)
        self.assertTrue(report.removed)
        self.assertTrue(any("deleted" in n for n in report.notes))

    def test_never_removes_a_package_unasked(self):
        self._populate()
        with mock.patch.object(integration, "schedule_package_removal") as sched:
            integration.uninstall(remove_package=False)
            sched.assert_not_called()

    def test_source_checkout_is_not_pip_uninstalled(self):
        self._populate()
        with mock.patch.object(integration, "installed_via_pip", lambda: False), \
             mock.patch.object(integration, "schedule_package_removal") as sched:
            report = integration.uninstall(remove_package=True)
            sched.assert_not_called()
        self.assertTrue(any("source checkout" in n for n in report.notes))

    def test_safe_to_run_twice(self):
        self._populate()
        integration.uninstall(remove_package=False)
        integration.uninstall(remove_package=False)  # must not raise

    def test_uninstall_on_a_clean_machine_is_harmless(self):
        report = integration.uninstall(remove_package=False)
        self.assertIsNone(report.backup)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestPackageRemoval(unittest.TestCase):
    """Removing the package is the step most likely to be refused."""

    def _run(self, *results):
        calls = []

        def fake(cmd, **kwargs):
            calls.append(cmd)
            return results[min(len(calls) - 1, len(results) - 1)]

        # These cover the pip path. Without pinning the marker somewhere
        # that does not exist, the result depends on whether the machine
        # running the tests happens to have the .deb installed.
        import pathlib as _p

        with mock.patch.object(integration, "SYSTEM_MARKER",
                               _p.Path("/nonexistent/tuckbox/marker")), \
             mock.patch("subprocess.run", side_effect=fake):
            ok, message = integration.remove_package_now()
        return ok, message, calls

    def test_a_plain_uninstall_is_enough_when_it_works(self):
        ok, message, calls = self._run(
            mock.Mock(returncode=0, stdout="", stderr="")
        )
        self.assertTrue(ok)
        self.assertEqual(len(calls), 1, "no need to try harder")
        self.assertIn("removed", message)

    def test_it_retries_past_an_externally_managed_python(self):
        refused = mock.Mock(
            returncode=1, stdout="",
            stderr="error: externally-managed-environment",
        )
        ok, _message, calls = self._run(
            refused, mock.Mock(returncode=0, stdout="", stderr="")
        )
        self.assertTrue(ok)
        self.assertIn("--break-system-packages", calls[1])

    def test_a_refusal_is_reported_not_swallowed(self):
        refused = mock.Mock(
            returncode=1, stdout="",
            stderr="error: externally-managed-environment",
        )
        ok, message, _calls = self._run(refused)
        self.assertFalse(ok)
        self.assertIn("pip uninstall tuckbox", message)

    def test_the_report_says_the_package_is_still_there(self):
        refused = mock.Mock(returncode=1, stdout="", stderr="nope")
        with mock.patch("subprocess.run", return_value=refused), \
             mock.patch.object(integration, "installed_via_pip",
                               return_value=True), \
             mock.patch.object(integration, "backup_library",
                               return_value=None), \
             mock.patch.object(integration, "stop_running_instance",
                               return_value=False), \
             mock.patch.object(integration, "disable_autostart",
                               return_value=[]):
            report = integration.uninstall(keep_library=True, backup=False)
        self.assertTrue(report.package_left)


class TestLauncherHealth(IntegrationBase):
    """The launcher has to survive the folder it was installed from."""

    def test_a_stale_exec_is_rewritten(self):
        integration.install_desktop_entry()
        text = integration.DESKTOP_FILE.read_text()
        integration.DESKTOP_FILE.write_text(
            text.replace(text.split("Exec=")[1].split("\n")[0],
                         "/gone/for/good/tuckbox manage")
        )
        self.assertFalse(integration.desktop_entry_is_current())
        self.assertTrue(integration.ensure_desktop_entry())
        self.assertIn("Exec=" + integration.menu_command(),
                      integration.DESKTOP_FILE.read_text())

    def test_a_good_entry_is_left_alone(self):
        integration.install_desktop_entry()
        self.assertTrue(integration.desktop_entry_is_current())
        self.assertFalse(integration.ensure_desktop_entry())

    def test_a_missing_copy_is_noticed(self):
        integration.install_desktop_entry()
        integration.DESKTOP_FILE.unlink()
        self.assertFalse(integration.desktop_entry_is_current())

    def test_a_path_with_a_space_is_quoted(self):
        with mock.patch.object(
            integration, "launcher_argv",
            return_value=["/home/a b/.local/bin/tuckbox", "manage"],
        ):
            self.assertEqual(integration.menu_command(),
                             '"/home/a b/.local/bin/tuckbox" manage')

    def test_the_report_names_every_prerequisite(self):
        integration.install_desktop_entry()
        rows = integration.desktop_report()
        blob = " ".join(what for what, _ in rows)
        self.assertIn(".desktop", blob)
        self.assertIn("icon", blob)
        self.assertIn("menu reads", blob)


class TestDesktopShortcut(IntegrationBase):
    """The icon on the desktop itself, which is not the menu entry."""

    def setUp(self):
        super().setUp()
        self.desktop = Path(self.home) / "Desktop"
        self.desktop.mkdir(exist_ok=True)

    def test_an_icon_lands_on_the_desktop(self):
        integration.install_desktop_entry()
        path = self.desktop / integration.DESKTOP_FILE.name
        self.assertTrue(path.is_file())
        self.assertIn("Exec=", path.read_text())

    def test_it_is_executable_so_the_desktop_treats_it_as_a_launcher(self):
        integration.install_desktop_entry()
        path = self.desktop / integration.DESKTOP_FILE.name
        self.assertTrue(os.access(path, os.X_OK))

    def test_no_desktop_folder_means_no_shortcut_and_no_error(self):
        import shutil as _shutil
        _shutil.rmtree(self.desktop)
        with mock.patch.object(_shutil, "which", return_value=None):
            written = integration.install_desktop_entry()
        self.assertTrue(all("Desktop" not in str(p) for p in written))

    def test_uninstalling_takes_it_away(self):
        integration.install_desktop_entry()
        path = self.desktop / integration.DESKTOP_FILE.name
        self.assertTrue(path.is_file())
        with mock.patch.object(integration, "installed_via_pip",
                               return_value=False), \
             mock.patch.object(integration, "stop_running_instance",
                               return_value=False):
            integration.uninstall(keep_library=True, backup=False)
        self.assertFalse(path.exists())

    def test_the_report_mentions_it(self):
        integration.install_desktop_entry()
        blob = " ".join(what for what, _ in integration.desktop_report())
        self.assertIn("icon on your desktop", blob)


class TestSystemPackageDetection(unittest.TestCase):
    """A .deb is apt's to remove, not pip's."""

    def setUp(self):
        from tuckbox import integration
        self.integration = integration

    def _marker(self, text):
        import pathlib
        import tempfile
        tmp = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
        tmp.write(text)
        tmp.close()
        return mock.patch.object(self.integration, "SYSTEM_MARKER",
                                 pathlib.Path(tmp.name))

    def test_a_deb_install_is_recognised(self):
        with self._marker("deb\n"):
            self.assertEqual(self.integration.system_package(), "deb")
            self.assertIn("apt remove",
                          self.integration.system_remove_command())

    def test_rpm_and_arch_name_their_own_tools(self):
        with self._marker("rpm"):
            self.assertIn("dnf remove",
                          self.integration.system_remove_command())
        with self._marker("arch"):
            self.assertIn("pacman -R",
                          self.integration.system_remove_command())

    def test_no_marker_means_a_pip_install(self):
        import pathlib
        with mock.patch.object(self.integration, "SYSTEM_MARKER",
                               pathlib.Path("/nonexistent/tuckbox/marker")):
            self.assertIsNone(self.integration.system_package())
            self.assertIsNone(self.integration.system_remove_command())

    def test_an_unknown_marker_is_ignored(self):
        with self._marker("snap"):
            self.assertIsNone(self.integration.system_package())

    def test_removal_refuses_and_names_the_right_command(self):
        with self._marker("deb"):
            ok, message = self.integration.remove_package_now()
        self.assertFalse(ok)
        self.assertIn("sudo apt remove tuckbox", message)

    def test_removal_still_tries_pip_without_a_marker(self):
        import pathlib
        with mock.patch.object(self.integration, "SYSTEM_MARKER",
                               pathlib.Path("/nonexistent/marker")), \
             mock.patch.object(self.integration, "_pip_uninstall_attempts",
                               return_value=[]):
            ok, _message = self.integration.remove_package_now()
        self.assertFalse(ok)
