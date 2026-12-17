"""Unit tests for file operations, collisions, hotkeys, system commands, and storage."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from collections import namedtuple
from pathlib import Path
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config.models import ActionType, AppSettings, Shortcut, ThemeMode
from src.config.storage import ShortcutStorage
from src.core.file_ops import (
    TransferProgress,
    execute_transfer,
    fast_scan_tree,
    resolve_collision,
    undo_move_batch,
)
from src.core.hotkey_manager import (
    DuplicateHotkeyError,
    InvalidHotkeyError,
    format_hotkey_display,
    normalize_hotkey,
    suggest_next_hotkey,
    validate_unique_hotkey,
)
from src.core.system_ops import (
    build_startup_command,
    close_window_by_hwnd,
    execute_power_action,
    launch_program,
)

DiskUsage = namedtuple("DiskUsage", ["total", "used", "free"])


class TestCollisionResolution(unittest.TestCase):
    """Validates automatic non-overwriting filename and folder collision resolution."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dest = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_no_collision_returns_original_name(self) -> None:
        target = resolve_collision(self.dest, "documento.pdf")
        self.assertEqual(target, self.dest / "documento.pdf")

    def test_file_collision_increments_counter(self) -> None:
        (self.dest / "archivo.txt").write_text("v0", encoding="utf-8")
        first = resolve_collision(self.dest, "archivo.txt")
        self.assertEqual(first.name, "archivo (1).txt")

        first.write_text("v1", encoding="utf-8")
        second = resolve_collision(self.dest, "archivo.txt")
        self.assertEqual(second.name, "archivo (2).txt")

    def test_dotfile_collision_preserves_dot_name(self) -> None:
        (self.dest / ".gitignore").write_text("*.pyc", encoding="utf-8")
        renamed = resolve_collision(self.dest, ".gitignore")
        self.assertEqual(renamed.name, ".gitignore (1)")

    def test_directory_collision_preserves_dots_in_folder_name(self) -> None:
        (self.dest / "release_v1.2").mkdir()
        renamed = resolve_collision(self.dest, "release_v1.2", is_dir=True)
        self.assertEqual(renamed.name, "release_v1.2 (1)")


class TestFileOperations(unittest.TestCase):
    """Validates copy/move operations, error handling, and safety checks."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.src_dir = self.base / "origen"
        self.dst_dir = self.base / "destino"
        self.src_dir.mkdir()
        self.dst_dir.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_move_never_overwrites_existing_file(self) -> None:
        existing = self.dst_dir / "nota.txt"
        existing.write_text("contenido original", encoding="utf-8")

        incoming = self.src_dir / "nota.txt"
        incoming.write_text("contenido nuevo", encoding="utf-8")

        report = execute_transfer([incoming], self.dst_dir, ActionType.MOVE)

        self.assertEqual(report.success_count, 1)
        self.assertEqual(report.renamed_count, 1)
        self.assertFalse(report.has_errors)
        self.assertFalse(incoming.exists())
        self.assertEqual(existing.read_text(encoding="utf-8"), "contenido original")
        self.assertEqual(
            (self.dst_dir / "nota (1).txt").read_text(encoding="utf-8"),
            "contenido nuevo",
        )

    def test_copy_directory_with_collision_keeps_source_and_renames_target(self) -> None:
        (self.dst_dir / "proyecto").mkdir()
        (self.dst_dir / "proyecto" / "keep.txt").write_text("keep", encoding="utf-8")

        src_folder = self.src_dir / "proyecto"
        src_folder.mkdir()
        (src_folder / "main.py").write_text("print('ok')", encoding="utf-8")

        report = execute_transfer([src_folder], self.dst_dir, ActionType.COPY)

        self.assertEqual(report.success_count, 1)
        self.assertEqual(report.renamed_count, 1)
        self.assertTrue(src_folder.exists())
        self.assertTrue((self.dst_dir / "proyecto (1)" / "main.py").exists())
        self.assertTrue((self.dst_dir / "proyecto" / "keep.txt").exists())

    def test_missing_destination_reports_error_cleanly(self) -> None:
        sample = self.src_dir / "archivo.txt"
        sample.write_text("hola", encoding="utf-8")
        missing_dest = self.base / "no_existe"

        report = execute_transfer([sample], missing_dest, ActionType.MOVE)

        self.assertEqual(report.success_count, 0)
        self.assertTrue(report.has_errors)
        self.assertTrue(sample.exists())

    def test_rejects_moving_directory_into_itself(self) -> None:
        folder = self.src_dir / "carpeta"
        nested = folder / "subcarpeta"
        nested.mkdir(parents=True)

        report = execute_transfer([folder], nested, ActionType.MOVE)

        self.assertEqual(report.success_count, 0)
        self.assertTrue(report.has_errors)
        self.assertIn("dentro de sí misma", report.errors[0])

    def test_locked_file_permission_error_is_captured(self) -> None:
        sample = self.src_dir / "bloqueado.docx"
        sample.write_text("datos", encoding="utf-8")

        with patch.object(shutil, "move", side_effect=PermissionError("File in use")):
            report = execute_transfer([sample], self.dst_dir, ActionType.MOVE)

        self.assertEqual(report.success_count, 0)
        self.assertTrue(report.has_errors)
        self.assertIn("bloqueado", report.errors[0])

    def test_insufficient_disk_space_aborts_copy_before_writing(self) -> None:
        sample = self.src_dir / "grande.bin"
        sample.write_bytes(b"0" * 4096)

        with patch.object(
            shutil,
            "disk_usage",
            return_value=DiskUsage(total=10000, used=9500, free=500),
        ):
            report = execute_transfer([sample], self.dst_dir, ActionType.COPY)

        self.assertEqual(report.success_count, 0)
        self.assertTrue(report.has_errors)
        self.assertIn("Espacio insuficiente", report.errors[0])
        self.assertFalse((self.dst_dir / "grande.bin").exists())

    def test_notification_summary_pluralization(self) -> None:
        files = []
        for idx in range(3):
            file_path = self.src_dir / f"item_{idx}.txt"
            file_path.write_text("data", encoding="utf-8")
            files.append(file_path)

        report = execute_transfer(files, self.dst_dir, ActionType.MOVE)
        title, message = report.format_notification()

        self.assertEqual(title, "QuickShortcut")
        self.assertIn("3 elementos movidos a", message)

    def test_undo_move_batch_restores_files_safely(self) -> None:
        sample = self.src_dir / "informe.txt"
        sample.write_text("contenido importante", encoding="utf-8")

        move_report = execute_transfer([sample], self.dst_dir, ActionType.MOVE)
        self.assertEqual(move_report.success_count, 1)
        self.assertFalse(sample.exists())

        undo_report = undo_move_batch(move_report.succeeded)
        self.assertEqual(undo_report.success_count, 1)
        self.assertFalse(undo_report.has_errors)
        self.assertTrue(sample.exists())
        self.assertEqual(sample.read_text(encoding="utf-8"), "contenido importante")

    def test_fast_scan_and_parallel_copy_emits_progress(self) -> None:
        tree_root = self.src_dir / "lote_grande"
        nested = tree_root / "sub"
        nested.mkdir(parents=True)
        for idx in range(12):
            (nested / f"archivo_{idx}.bin").write_bytes(b"A" * 8192)

        files, dirs, total_bytes = fast_scan_tree(tree_root)
        self.assertEqual(len(files), 12)
        self.assertEqual(len(dirs), 1)
        self.assertEqual(total_bytes, 12 * 8192)

        snapshots: list[TransferProgress] = []
        report = execute_transfer(
            [tree_root],
            self.dst_dir,
            ActionType.COPY,
            progress_callback=snapshots.append,
            max_workers=4,
        )

        self.assertEqual(report.success_count, 1)
        self.assertFalse(report.has_errors)
        self.assertEqual(report.total_bytes_transferred, 12 * 8192)
        self.assertTrue(any(s.phase == "done" for s in snapshots))
        for idx in range(12):
            self.assertTrue((self.dst_dir / "lote_grande" / "sub" / f"archivo_{idx}.bin").exists())

    def test_transfer_honors_cancel_event(self) -> None:
        sample = self.src_dir / "cancelable.bin"
        sample.write_bytes(b"X" * 1024)
        cancel_event = threading.Event()
        cancel_event.set()

        report = execute_transfer(
            [sample],
            self.dst_dir,
            ActionType.COPY,
            cancel_event=cancel_event,
        )
        self.assertTrue(report.cancelled)
        self.assertEqual(report.success_count, 0)
        self.assertFalse((self.dst_dir / "cancelable.bin").exists())

    def test_ask_destination_shortcut_serializes_without_fixed_path(self) -> None:
        sc = Shortcut(
            hotkey="Ctrl+Alt+7",
            action=ActionType.COPY,
            destination="",
            ask_destination=True,
        )
        restored = Shortcut.from_dict(sc.to_dict())
        self.assertTrue(restored.ask_destination)
        self.assertEqual(restored.destination, "")
        self.assertIn("Elegir carpeta destino", restored.summary_target())


class TestHotkeyValidationAndSuggestion(unittest.TestCase):
    """Validates hotkey normalization, duplicate prevention, and smart defaults."""

    def test_normalize_and_display_format(self) -> None:
        self.assertEqual(normalize_hotkey("alt + ctrl + 1"), "Ctrl+Alt+1")
        self.assertEqual(normalize_hotkey("shift+alt+ctrl+5"), "Ctrl+Shift+Alt+5")
        self.assertEqual(format_hotkey_display("ctrl+alt+1"), "Ctrl + Alt + 1")

    def test_rejects_hotkey_without_modifiers(self) -> None:
        with self.assertRaises(InvalidHotkeyError):
            normalize_hotkey("1")

    def test_prevents_duplicate_hotkeys_case_and_order_insensitive(self) -> None:
        existing = [
            Shortcut(
                id="sc-1",
                hotkey="Ctrl+Alt+1",
                action=ActionType.MOVE,
                destination=r"C:\Temp",
            )
        ]

        with self.assertRaises(DuplicateHotkeyError):
            validate_unique_hotkey("alt + ctrl + 1", existing)

        validated = validate_unique_hotkey("alt + ctrl + 1", existing, exclude_id="sc-1")
        self.assertEqual(validated, "Ctrl+Alt+1")

    def test_smart_default_hotkey_progression(self) -> None:
        self.assertEqual(suggest_next_hotkey([]), "Ctrl+Alt+1")
        self.assertEqual(suggest_next_hotkey(["Ctrl+Alt+1", "Ctrl+Alt+2"]), "Ctrl+Alt+3")

        all_ctrl_alt = [f"Ctrl+Alt+{n}" for n in range(1, 10)]
        self.assertEqual(suggest_next_hotkey(all_ctrl_alt), "Ctrl+Shift+Alt+1")


class TestSystemCommandsAndConfirmation(unittest.TestCase):
    """Validates confirmation policies, program launching, window close, and power ops."""

    def test_confirmation_policy_rules(self) -> None:
        file_shortcut = Shortcut(
            hotkey="Ctrl+Alt+1",
            action=ActionType.MOVE,
            destination=r"C:\Temp",
            require_confirmation=False,
        )
        power_shortcut = Shortcut(
            hotkey="Ctrl+Alt+9",
            action=ActionType.SYSTEM_SHUTDOWN,
            require_confirmation=False,
        )

        default_settings = AppSettings(confirm_all_actions=False, confirm_power_actions=True)
        self.assertFalse(file_shortcut.should_confirm(default_settings))
        self.assertTrue(power_shortcut.should_confirm(default_settings))

        global_on = AppSettings(confirm_all_actions=True, confirm_power_actions=False)
        self.assertTrue(file_shortcut.should_confirm(global_on))
        self.assertTrue(power_shortcut.should_confirm(global_on))

        per_shortcut_on = Shortcut(
            hotkey="Ctrl+Alt+2",
            action=ActionType.COPY,
            destination=r"C:\Temp",
            require_confirmation=True,
        )
        self.assertTrue(
            per_shortcut_on.should_confirm(
                AppSettings(confirm_all_actions=False, confirm_power_actions=False)
            )
        )

    def test_launch_program_reports_missing_executable(self) -> None:
        result = launch_program(r"C:\RutaInexistente\no_existe_12345.exe")
        self.assertFalse(result.success)
        self.assertIn("No existe", result.message)

    def test_launch_program_invokes_popen_with_args(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            fake_exe = Path(tmp_dir) / "tool.exe"
            fake_exe.write_bytes(b"MZ")
            with patch.object(subprocess, "Popen") as mock_popen:
                result = launch_program(str(fake_exe), '--flag "hello world"')
                self.assertTrue(result.success)
                mock_popen.assert_called_once()
                launched_cmd = mock_popen.call_args.args[0]
                self.assertEqual(launched_cmd[0], str(fake_exe))
                self.assertIn("--flag", launched_cmd)

    def test_close_window_blocks_protected_shell_classes(self) -> None:
        fake_win32gui = MagicMock()
        fake_win32gui.IsWindow.return_value = True
        fake_win32gui.GetClassName.return_value = "Shell_TrayWnd"
        fake_win32con = MagicMock(WM_CLOSE=0x0010)

        with (
            patch("src.core.system_ops.win32gui", fake_win32gui),
            patch("src.core.system_ops.win32con", fake_win32con),
        ):
            result = close_window_by_hwnd(12345, "Barra de tareas", "Shell_TrayWnd")
            self.assertFalse(result.success)
            fake_win32gui.PostMessage.assert_not_called()

    def test_power_commands_dispatch_safely(self) -> None:
        completed = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
        with patch.object(subprocess, "run", return_value=completed) as mock_run:
            res_restart = execute_power_action(ActionType.SYSTEM_RESTART)
            res_shutdown = execute_power_action(ActionType.SYSTEM_SHUTDOWN)
            self.assertTrue(res_restart.success)
            self.assertTrue(res_shutdown.success)
            self.assertEqual(mock_run.call_count, 2)
            self.assertEqual(mock_run.call_args_list[0].args[0], ["shutdown", "/r", "/t", "0"])
            self.assertEqual(mock_run.call_args_list[1].args[0], ["shutdown", "/s", "/t", "0"])

    def test_startup_command_contains_main_script(self) -> None:
        cmd = build_startup_command()
        self.assertIn("main.py", cmd)


class TestStorageRecoveryAndSettings(unittest.TestCase):
    """Validates atomic persistence, settings round-trip, v1 migration, and .bak recovery."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.config_file = Path(self._tmp.name) / "shortcuts_config.json"
        self.storage = ShortcutStorage(config_path=self.config_file)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_atomic_save_and_reload_shortcuts_and_settings(self) -> None:
        shortcuts = [
            Shortcut(
                id="abc123",
                hotkey="Ctrl+Alt+1",
                action=ActionType.COPY,
                destination=r"D:\Proyectos",
                require_confirmation=True,
            ),
            Shortcut(
                id="sys1",
                hotkey="Ctrl+Alt+L",
                action=ActionType.SYSTEM_LOCK,
            ),
        ]
        settings = AppSettings(
            theme=ThemeMode.DARK,
            run_on_startup=True,
            confirm_all_actions=True,
            confirm_power_actions=True,
            terms_accepted=True,
            terms_accepted_at="2026-12-16T00:00:00+00:00",
        )
        self.storage.save(shortcuts, settings)
        result = self.storage.load_with_status()

        self.assertFalse(result.recovered_from_corruption)
        self.assertEqual(len(result.shortcuts), 2)
        self.assertTrue(result.shortcuts[0].require_confirmation)
        self.assertEqual(result.shortcuts[1].action, ActionType.SYSTEM_LOCK)
        self.assertEqual(result.settings.theme, ThemeMode.DARK)
        self.assertTrue(result.settings.confirm_all_actions)
        self.assertTrue(result.settings.terms_accepted)

    def test_migrates_v1_config_without_settings_cleanly(self) -> None:
        v1_payload = {
            "version": 1,
            "shortcuts": [
                {
                    "id": "legacy1",
                    "hotkey": "Ctrl+Alt+1",
                    "action": "move",
                    "destination": r"C:\Destino",
                }
            ],
        }
        self.config_file.write_text(json.dumps(v1_payload), encoding="utf-8")

        result = self.storage.load_with_status()
        self.assertFalse(result.recovered_from_corruption)
        self.assertEqual(len(result.shortcuts), 1)
        self.assertEqual(result.shortcuts[0].id, "legacy1")
        self.assertEqual(result.settings.theme, ThemeMode.SYSTEM)
        self.assertTrue(result.settings.confirm_power_actions)

    def test_corrupt_json_creates_bak_and_resets_cleanly(self) -> None:
        self.config_file.write_text("{json invalido!!!", encoding="utf-8")

        result = self.storage.load_with_status()

        self.assertTrue(result.recovered_from_corruption)
        self.assertEqual(result.shortcuts, [])
        self.assertIsNotNone(result.backup_path)
        assert result.backup_path is not None
        self.assertTrue(result.backup_path.exists())
        self.assertEqual(result.backup_path.read_text(encoding="utf-8"), "{json invalido!!!")

        second_result = self.storage.load_with_status()
        self.assertFalse(second_result.recovered_from_corruption)
        self.assertEqual(second_result.shortcuts, [])

    def test_export_and_import_profile_roundtrip(self) -> None:
        export_file = Path(self._tmp.name) / "profile_export.json"
        shortcuts = [
            Shortcut(
                id="exp1",
                hotkey="Ctrl+Alt+5",
                action=ActionType.RUN_PROGRAM,
                destination=r"C:\Windows\notepad.exe",
                arguments="notes.txt",
                enabled=False,
            )
        ]
        settings = AppSettings(theme=ThemeMode.LIGHT, confirm_all_actions=True)

        self.storage.export_to(export_file, shortcuts, settings)
        imported_shortcuts, imported_settings = self.storage.import_from(export_file)

        self.assertEqual(len(imported_shortcuts), 1)
        self.assertEqual(imported_shortcuts[0].id, "exp1")
        self.assertFalse(imported_shortcuts[0].enabled)
        self.assertEqual(imported_settings.theme, ThemeMode.LIGHT)
        self.assertTrue(imported_settings.confirm_all_actions)


class TestCreateDirectoryFeature(unittest.TestCase):
    """Validates CREATE_FOLDER action model, validation, creation, and worker flow."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base_dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_validate_folder_name_accepts_single_and_nested(self) -> None:
        from src.core.file_ops import validate_folder_name

        self.assertEqual(validate_folder_name("Proyectos 2026"), ["Proyectos 2026"])
        self.assertEqual(validate_folder_name("2026/Facturas/Enero"), ["2026", "Facturas", "Enero"])
        self.assertEqual(validate_folder_name(r"Cliente\Docs"), ["Cliente", "Docs"])

    def test_validate_folder_name_rejects_invalid_windows_names(self) -> None:
        from src.core.file_ops import validate_folder_name

        for bad in ("", "   ", r"C:\Temp", r"\\server\share", "..", "a/../b", "bad:name", "a*b", "CON", "nul.txt", "trail."):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    validate_folder_name(bad)

    def test_create_directory_single_nested_collision_and_missing_parent(self) -> None:
        from src.core.file_ops import DestinationUnavailableError, create_directory

        created = create_directory(self.base_dir, "Proyecto A")
        self.assertTrue(created.is_dir())
        self.assertEqual(created, self.base_dir / "Proyecto A")

        nested = create_directory(self.base_dir, "2026/Reportes/Q1")
        self.assertTrue(nested.is_dir())
        self.assertEqual(nested, self.base_dir / "2026" / "Reportes" / "Q1")

        with self.assertRaises(FileExistsError):
            create_directory(self.base_dir, "Proyecto A")

        renamed = create_directory(self.base_dir, "Proyecto A", auto_rename=True)
        self.assertTrue(renamed.is_dir())
        self.assertEqual(renamed.name, "Proyecto A (1)")

        with self.assertRaises(DestinationUnavailableError):
            create_directory(self.base_dir / "no_existe", "Nueva")

    def test_create_folder_shortcut_and_settings_roundtrip(self) -> None:
        from src.config.models import ActionCategory

        self.assertEqual(ActionType.CREATE_FOLDER.category, ActionCategory.FILES)
        self.assertFalse(ActionType.CREATE_FOLDER.is_file_action)
        self.assertTrue(ActionType.CREATE_FOLDER.supports_folder_target)
        self.assertTrue(ActionType.CREATE_FOLDER.requires_target)

        dynamic_sc = Shortcut(
            hotkey="Ctrl+Alt+N",
            action=ActionType.CREATE_FOLDER,
            destination="",
            ask_destination=True,
        )
        restored = Shortcut.from_dict(dynamic_sc.to_dict())
        self.assertEqual(restored.action, ActionType.CREATE_FOLDER)
        self.assertTrue(restored.ask_destination)
        self.assertEqual(restored.destination, "")

        with self.assertRaises(ValueError):
            Shortcut.from_dict(
                {
                    "hotkey": "Ctrl+Alt+N",
                    "action": "create_folder",
                    "destination": "",
                    "ask_destination": False,
                }
            )

    def test_create_folder_worker_uses_shortcut_optional_path_and_creates_dir(self) -> None:
        from src import main as app_main

        fake_app = app_main.QuickMoveApplication.__new__(app_main.QuickMoveApplication)
        fake_app._notify_safe = MagicMock()
        fake_app._record_activity = MagicMock()
        fake_app._request_destination_folder_sync = MagicMock(return_value=str(self.base_dir))
        fake_app._request_create_folder_name_sync = MagicMock(return_value=("Carpetita", False))

        shortcut = Shortcut(
            hotkey="Ctrl+Alt+N",
            action=ActionType.CREATE_FOLDER,
            destination=str(self.base_dir),
            ask_destination=True,
        )
        settings = AppSettings()
        fake_app._run_create_folder_worker(shortcut, settings)

        fake_app._request_destination_folder_sync.assert_called_once_with(
            title="Crear carpeta — Seleccionar ubicación",
            initial_dir=str(self.base_dir),
        )
        self.assertTrue((self.base_dir / "Carpetita").is_dir())
        fake_app._notify_safe.assert_called_once()
        self.assertTrue(fake_app._record_activity.call_args.args[3])


if __name__ == "__main__":
    unittest.main()
