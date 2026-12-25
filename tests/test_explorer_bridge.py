"""Unit tests for universal ExplorerBridge (File Explorer, Desktop, Everything, and 3rd-party)."""

from __future__ import annotations

import ctypes
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config.models import AppSettings
from src.core import explorer_bridge as eb
from src.core.explorer_bridge import (
    ExplorerBridge,
    ExplorerBridgeError,
    ExplorerKind,
    ForegroundWindowContext,
    classify_foreground_window,
    deduplicate_existing_paths,
    is_absolute_windows_path,
    normalize_directory_cell,
    parse_clipboard_text_paths,
    resolve_listview_row_path,
)
from src.core.system_ops import relaunch_as_administrator


class TestWin32StructLayouts(unittest.TestCase):
    """Verify ctypes struct sizes match exact Win32 ABI layouts."""

    def test_lvitemw_struct_sizes(self) -> None:
        self.assertEqual(ctypes.sizeof(eb._LVITEMW_64), 88)
        self.assertEqual(ctypes.sizeof(eb._LVITEMW_32), 60)

    def test_input_struct_size_matches_pointer_width(self) -> None:
        expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
        self.assertEqual(ctypes.sizeof(eb._INPUT), expected)


class TestWindowClassification(unittest.TestCase):
    """Verify window classification across native, Everything, third-party, and excluded apps."""

    def test_classifies_native_file_explorer(self) -> None:
        self.assertEqual(
            classify_foreground_window("CabinetWClass", "explorer.exe", 1000, current_pid=9999),
            ExplorerKind.NATIVE_EXPLORER,
        )
        self.assertEqual(
            classify_foreground_window("ExploreWClass", "explorer.exe", 1000, current_pid=9999),
            ExplorerKind.NATIVE_EXPLORER,
        )

    def test_classifies_desktop_only_when_shell_defview_present(self) -> None:
        self.assertEqual(
            classify_foreground_window(
                "Progman", "explorer.exe", 1000, current_pid=9999, has_shell_defview=True
            ),
            ExplorerKind.DESKTOP,
        )
        self.assertEqual(
            classify_foreground_window(
                "WorkerW", "explorer.exe", 1000, current_pid=9999, has_shell_defview=False
            ),
            ExplorerKind.IGNORED,
        )

    def test_classifies_everything_variants(self) -> None:
        self.assertEqual(
            classify_foreground_window("EVERYTHING", "everything.exe", 2000, current_pid=9999),
            ExplorerKind.EVERYTHING,
        )
        self.assertEqual(
            classify_foreground_window(
                "EVERYTHING_(1.5a)", "Everything64.exe", 2001, current_pid=9999
            ),
            ExplorerKind.EVERYTHING,
        )
        self.assertEqual(
            classify_foreground_window("SomeCustomClass", "everything.exe", 2002, current_pid=9999),
            ExplorerKind.EVERYTHING,
        )

    def test_classifies_known_third_party_file_explorers(self) -> None:
        cases = [
            ("WinUIDesktopWin32WindowClass", "Files.exe"),
            ("dopus.lister", "dopus.exe"),
            ("TTOTAL_CMD", "TOTALCMD64.EXE"),
            ("HwndWrapper[OneCommander]", "OneCommander.exe"),
            ("FreeCommanderXE.SingleInst.1", "FreeCommander.exe"),
            ("ThunderRT6FormDC", "XYplorer.exe"),
            ("Q-Dir", "Q-Dir_x64.exe"),
            ("FM", "7zFM.exe"),
            ("UltraSearchWnd", "UltraSearch.exe"),
        ]
        for cls_name, exe_name in cases:
            with self.subTest(cls=cls_name, exe=exe_name):
                self.assertEqual(
                    classify_foreground_window(cls_name, exe_name, 3000, current_pid=9999),
                    ExplorerKind.KNOWN_THIRD_PARTY,
                )

    def test_classifies_open_save_shell_dialog(self) -> None:
        self.assertEqual(
            classify_foreground_window(
                "#32770", "notepad.exe", 4000, current_pid=9999, has_shell_defview=True
            ),
            ExplorerKind.SHELL_DIALOG,
        )

    def test_ignores_own_process_terminals_browsers_and_editors(self) -> None:
        self.assertEqual(
            classify_foreground_window("Qt6QWindowIcon", "python.exe", 9999, current_pid=9999),
            ExplorerKind.IGNORED,
        )
        for cls_name, exe_name in [
            ("CASCADIA_HOSTING_WINDOW_CLASS", "WindowsTerminal.exe"),
            ("ConsoleWindowClass", "cmd.exe"),
            ("Chrome_WidgetWin_1", "chrome.exe"),
            ("Chrome_WidgetWin_1", "Code.exe"),
            ("Notepad", "notepad.exe"),
            ("Shell_TrayWnd", "explorer.exe"),
        ]:
            with self.subTest(cls=cls_name, exe=exe_name):
                self.assertEqual(
                    classify_foreground_window(cls_name, exe_name, 5000, current_pid=9999),
                    ExplorerKind.IGNORED,
                )

    def test_classifies_unlisted_app_as_unknown_for_safe_probe(self) -> None:
        self.assertEqual(
            classify_foreground_window("CustomWindow", "SuperExplorer.exe", 6000, current_pid=9999),
            ExplorerKind.UNKNOWN,
        )


class TestPathAndListViewResolution(unittest.TestCase):
    """Verify path validation, Everything ListView row reconstruction, and clipboard text parsing."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.file_a = self.root / "informe.pdf"
        self.file_a.write_text("pdf", encoding="utf-8")
        self.sub_dir = self.root / "carpeta_sub"
        self.sub_dir.mkdir()
        self.file_b = self.sub_dir / "foto.png"
        self.file_b.write_bytes(b"PNG")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_is_absolute_windows_path(self) -> None:
        self.assertTrue(is_absolute_windows_path(r"C:\Users\sophi\file.txt"))
        self.assertTrue(is_absolute_windows_path(r"\\NAS\Share\file.txt"))
        self.assertFalse(is_absolute_windows_path("relative.txt"))
        self.assertFalse(is_absolute_windows_path("C:"))
        self.assertFalse(is_absolute_windows_path("https://example.com"))

    def test_normalize_directory_cell_handles_bare_drive_root(self) -> None:
        self.assertEqual(normalize_directory_cell("C:"), "C:\\")
        self.assertEqual(normalize_directory_cell(r"D:\Docs"), r"D:\Docs")
        self.assertIsNone(normalize_directory_cell("12 KB"))

    def test_resolve_listview_row_standard_everything_columns(self) -> None:
        row = ["informe.pdf", str(self.root), "1 KB", "2026-12-16"]
        resolved, hint = resolve_listview_row_path(row)
        self.assertEqual(resolved, str(self.file_a))
        self.assertEqual(hint, (1, 0))

        # Second row reuses hint cleanly
        row2 = ["foto.png", str(self.sub_dir), "3 B", "2026-12-16"]
        resolved2, hint2 = resolve_listview_row_path(row2, hint=hint)
        self.assertEqual(resolved2, str(self.file_b))
        self.assertEqual(hint2, (1, 0))

    def test_resolve_listview_row_reordered_columns(self) -> None:
        # Path in col 2, Name in col 0 (e.g. customized Spanish Everything layout)
        row = ["informe.pdf", "1 KB", str(self.root)]
        resolved, hint = resolve_listview_row_path(row)
        self.assertEqual(resolved, str(self.file_a))
        self.assertEqual(hint, (2, 0))

    def test_resolve_listview_row_full_path_column_mode(self) -> None:
        # Everything with display_full_path_name=1
        row = [str(self.file_a), "1 KB"]
        resolved, hint = resolve_listview_row_path(row)
        self.assertEqual(resolved, str(self.file_a))
        self.assertEqual(hint, (0, None))

    def test_resolve_listview_row_bare_drive_root_path_column(self) -> None:
        # Everything shows "C:" without trailing backslash for top-level items!
        fake_existing = {r"C:\Windows"}
        fake_dirs = {"C:\\"}
        resolved, hint = resolve_listview_row_path(
            ["Windows", "C:"],
            exists_fn=lambda p: p in fake_existing,
            isdir_fn=lambda p: p in fake_dirs,
        )
        self.assertEqual(resolved, r"C:\Windows")
        self.assertEqual(hint, (1, 0))

    def test_resolve_listview_row_returns_none_when_path_column_hidden(self) -> None:
        row = ["informe.pdf", "1 KB", "2026-12-16"]
        resolved, _hint = resolve_listview_row_path(row)
        self.assertIsNone(resolved)

    def test_parse_clipboard_text_paths_strict(self) -> None:
        valid_text = f'"{self.file_a}"\r\n{self.file_b}\r\n'
        self.assertEqual(parse_clipboard_text_paths(valid_text), [str(self.file_a), str(self.file_b)])

        # Mixed with arbitrary non-path text must return empty list!
        mixed_text = f"{self.file_a}\nhello world"
        self.assertEqual(parse_clipboard_text_paths(mixed_text), [])

        # Plain relative filename must never match even if file exists in CWD
        self.assertEqual(parse_clipboard_text_paths("README.md"), [])

    def test_deduplicate_existing_paths_preserves_order(self) -> None:
        duped = [str(self.file_a), str(self.file_a).upper(), str(self.file_b)]
        result = deduplicate_existing_paths(duped)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0], str(self.file_a))
        self.assertEqual(result[1], str(self.file_b))


class TestExplorerBridgeFlows(unittest.TestCase):
    """Verify end-to-end ExplorerBridge dispatch, fallbacks, clipboard safety, and UIPI errors."""

    def setUp(self) -> None:
        self.bridge = ExplorerBridge()

    def test_everything_uses_direct_listview_without_touching_clipboard(self) -> None:
        ctx = ForegroundWindowContext(
            hwnd=111,
            class_name="EVERYTHING",
            process_name="everything.exe",
            pid=2222,
            thread_id=3333,
            title="Everything",
            kind=ExplorerKind.EVERYTHING,
        )
        with (
            patch.object(self.bridge, "get_foreground_window_context", return_value=ctx),
            patch.object(eb, "_is_target_process_elevated_mismatch", return_value=False),
            patch.object(self.bridge, "_read_everything_listview", return_value=[r"C:\a.txt"]),
            patch.object(self.bridge, "_extract_via_safe_clipboard") as mock_clip,
        ):
            result = self.bridge.get_active_selection()
            self.assertEqual(result, [r"C:\a.txt"])
            mock_clip.assert_not_called()

    def test_everything_falls_back_to_safe_clipboard_when_path_column_hidden(self) -> None:
        ctx = ForegroundWindowContext(
            hwnd=111,
            class_name="EVERYTHING",
            process_name="everything.exe",
            pid=2222,
            thread_id=3333,
            title="Everything",
            kind=ExplorerKind.EVERYTHING,
        )
        with (
            patch.object(self.bridge, "get_foreground_window_context", return_value=ctx),
            patch.object(eb, "_is_target_process_elevated_mismatch", return_value=False),
            patch.object(self.bridge, "_read_everything_listview", return_value=None),
            patch.object(
                self.bridge, "_extract_via_safe_clipboard", return_value=[r"C:\b.txt"]
            ) as mock_clip,
        ):
            result = self.bridge.get_active_selection()
            self.assertEqual(result, [r"C:\b.txt"])
            mock_clip.assert_called_once_with(allow_text_paths=True)

    def test_everything_elevated_mismatch_raises_actionable_error(self) -> None:
        ctx = ForegroundWindowContext(
            hwnd=111,
            class_name="EVERYTHING",
            process_name="everything.exe",
            pid=2222,
            thread_id=3333,
            title="Everything",
            kind=ExplorerKind.EVERYTHING,
        )
        with (
            patch.object(self.bridge, "get_foreground_window_context", return_value=ctx),
            patch.object(eb, "_is_target_process_elevated_mismatch", return_value=True),
        ):
            with self.assertRaises(ExplorerBridgeError) as cm:
                self.bridge.get_active_selection()
            self.assertIn("Everything", str(cm.exception))
            self.assertIn("Administrador", str(cm.exception))

    def test_known_third_party_explorer_extracts_selection(self) -> None:
        ctx = ForegroundWindowContext(
            hwnd=222,
            class_name="TTOTAL_CMD",
            process_name="totalcmd64.exe",
            pid=4444,
            thread_id=5555,
            title="Total Commander",
            kind=ExplorerKind.KNOWN_THIRD_PARTY,
        )
        with (
            patch.object(self.bridge, "get_foreground_window_context", return_value=ctx),
            patch.object(eb, "_is_target_process_elevated_mismatch", return_value=False),
            patch.object(
                self.bridge, "_extract_via_safe_clipboard", return_value=[r"D:\work\doc.docx"]
            ) as mock_clip,
        ):
            result = self.bridge.get_active_selection()
            self.assertEqual(result, [r"D:\work\doc.docx"])
            mock_clip.assert_called_once_with(allow_text_paths=True)

    def test_unknown_file_explorer_succeeds_on_hdrop_and_ignores_non_explorers(self) -> None:
        ctx = ForegroundWindowContext(
            hwnd=333,
            class_name="MyBrandNewExplorerWnd",
            process_name="myexplorer.exe",
            pid=6666,
            thread_id=7777,
            title="MyExplorer",
            kind=ExplorerKind.UNKNOWN,
        )
        with (
            patch.object(self.bridge, "get_foreground_window_context", return_value=ctx),
            patch.object(eb, "_get_focused_control_class", return_value="ListView"),
            patch.object(eb, "_is_target_process_elevated_mismatch", return_value=False),
            patch.object(
                self.bridge, "_extract_via_safe_clipboard", return_value=[r"C:\photo.jpg"]
            ) as mock_clip,
        ):
            self.assertEqual(self.bridge.get_active_selection(), [r"C:\photo.jpg"])
            mock_clip.assert_called_once_with(allow_text_paths=False)

        # If unknown app does not put CF_HDROP on clipboard, returns None (silent ignore!)
        with (
            patch.object(self.bridge, "get_foreground_window_context", return_value=ctx),
            patch.object(eb, "_get_focused_control_class", return_value="ListView"),
            patch.object(eb, "_is_target_process_elevated_mismatch", return_value=False),
            patch.object(self.bridge, "_extract_via_safe_clipboard", return_value=[]),
        ):
            self.assertIsNone(self.bridge.get_active_selection())

    def test_unknown_app_with_text_input_focus_is_never_probed(self) -> None:
        ctx = ForegroundWindowContext(
            hwnd=444,
            class_name="SomeApp",
            process_name="customapp.exe",
            pid=7777,
            thread_id=8888,
            title="Custom App",
            kind=ExplorerKind.UNKNOWN,
        )
        with (
            patch.object(self.bridge, "get_foreground_window_context", return_value=ctx),
            patch.object(eb, "_get_focused_control_class", return_value="RichEdit20W"),
            patch.object(self.bridge, "_extract_via_safe_clipboard") as mock_clip,
        ):
            self.assertIsNone(self.bridge.get_active_selection())
            mock_clip.assert_not_called()

    def test_universal_fallback_can_be_disabled_via_setting(self) -> None:
        ctx = ForegroundWindowContext(
            hwnd=111,
            class_name="EVERYTHING",
            process_name="everything.exe",
            pid=2222,
            thread_id=3333,
            title="Everything",
            kind=ExplorerKind.EVERYTHING,
        )
        with patch.object(self.bridge, "get_foreground_window_context", return_value=ctx):
            self.assertIsNone(self.bridge.get_active_selection(allow_universal_fallback=False))

    def test_safe_clipboard_skips_stale_clipboard_and_never_restores_if_unchanged(self) -> None:
        with (
            patch.object(eb, "_snapshot_clipboard", return_value=[(13, b"old")]),
            patch.object(eb._USER32, "GetClipboardSequenceNumber", return_value=42),
            patch.object(eb, "_send_clean_ctrl_c") as mock_send,
            patch.object(eb, "_read_paths_from_clipboard") as mock_read,
            patch.object(eb, "_restore_clipboard") as mock_restore,
            patch.object(eb, "CLIPBOARD_WAIT_TIMEOUT_SEC", 0.03),
            patch.object(eb, "CLIPBOARD_POLL_INTERVAL_SEC", 0.005),
        ):
            result = self.bridge._extract_via_safe_clipboard(allow_text_paths=True)
            self.assertEqual(result, [])
            mock_send.assert_called_once()
            mock_read.assert_not_called()
            mock_restore.assert_not_called()

    def test_safe_clipboard_reads_fresh_hdrop_and_restores_previous_snapshot(self) -> None:
        seq_values = iter([100, 100, 101])
        snapshot = [(13, "texto previo\x00".encode("utf-16-le"))]
        with (
            patch.object(eb, "_snapshot_clipboard", return_value=snapshot),
            patch.object(
                eb._USER32,
                "GetClipboardSequenceNumber",
                side_effect=lambda: next(seq_values, 101),
            ),
            patch.object(eb, "_send_clean_ctrl_c"),
            patch.object(eb, "_read_paths_from_clipboard", return_value=[r"C:\fresh.txt"]),
            patch.object(eb, "_restore_clipboard") as mock_restore,
            patch.object(eb, "CLIPBOARD_POLL_INTERVAL_SEC", 0.001),
        ):
            result = self.bridge._extract_via_safe_clipboard(allow_text_paths=False)
            self.assertEqual(result, [r"C:\fresh.txt"])
            mock_restore.assert_called_once_with(snapshot)

    def test_active_tab_hwnd_prefers_visible_tab_over_hidden_background_tabs(self) -> None:
        # Windows 11 multi-tab File Explorer keeps inactive tabs as hidden ShellTabWindowClass children.
        seq_children = iter([1001, 2002, 3003, 0])
        visible_map = {1001: False, 2002: True, 3003: False}
        with (
            patch.object(eb.win32gui, "FindWindowEx", side_effect=lambda *_a: next(seq_children, 0)),
            patch.object(eb.win32gui, "IsWindowVisible", side_effect=lambda h: visible_map.get(h, False)),
        ):
            active_tab = ExplorerBridge._get_active_tab_hwnd(9000, thread_id=0)
            self.assertEqual(active_tab, 2002)

    def test_native_explorer_recovers_via_safe_clipboard_when_com_selection_empty(self) -> None:
        fake_window = MagicMock()
        fake_window.HWND = 7000
        fake_windows = MagicMock()
        fake_windows.Count = 1
        fake_windows.Item.return_value = fake_window
        fake_shell = MagicMock()
        fake_shell.Windows.return_value = fake_windows

        with (
            patch.object(self.bridge, "_get_active_tab_hwnd", return_value=None),
            patch.object(eb, "_get_or_create_thread_shell_app", return_value=fake_shell),
            patch.object(self.bridge, "_extract_selected_paths", return_value=[]),
            patch.object(eb, "_is_text_input_focused", return_value=False),
            patch.object(
                self.bridge,
                "_extract_via_safe_clipboard",
                return_value=[r"C:\Users\sophi\QuickShortcut-Setup-1.2.0.exe"],
            ) as mock_clip,
        ):
            recovered = self.bridge._get_native_explorer_selection(
                7000, thread_id=1234, allow_clipboard_fallback=True
            )
            self.assertEqual(recovered, [r"C:\Users\sophi\QuickShortcut-Setup-1.2.0.exe"])
            mock_clip.assert_called_once_with(allow_text_paths=False)

    def test_native_explorer_skips_clipboard_recovery_when_text_input_focused(self) -> None:
        fake_window = MagicMock()
        fake_window.HWND = 7000
        fake_windows = MagicMock()
        fake_windows.Count = 1
        fake_windows.Item.return_value = fake_window
        fake_shell = MagicMock()
        fake_shell.Windows.return_value = fake_windows

        with (
            patch.object(self.bridge, "_get_active_tab_hwnd", return_value=None),
            patch.object(eb, "_get_or_create_thread_shell_app", return_value=fake_shell),
            patch.object(self.bridge, "_extract_selected_paths", return_value=[]),
            patch.object(eb, "_is_text_input_focused", return_value=True),
            patch.object(self.bridge, "_extract_via_safe_clipboard") as mock_clip,
        ):
            result = self.bridge._get_native_explorer_selection(
                7000, thread_id=1234, allow_clipboard_fallback=True
            )
            self.assertEqual(result, [])
            mock_clip.assert_not_called()


class TestSettingsAndElevationHelpers(unittest.TestCase):
    """Verify universal_explorer_support setting persistence and UAC helper behavior."""

    def test_universal_explorer_support_defaults_true_and_roundtrips(self) -> None:
        legacy = AppSettings.from_dict({"theme": "dark"})
        self.assertTrue(legacy.universal_explorer_support)

        disabled = AppSettings(universal_explorer_support=False)
        restored = AppSettings.from_dict(disabled.to_dict())
        self.assertFalse(restored.universal_explorer_support)

    def test_relaunch_as_admin_handles_uac_cancel_gracefully(self) -> None:
        fake_shell32 = MagicMock()
        fake_shell32.ShellExecuteW.return_value = 5  # SE_ERR_ACCESSDENIED / UAC cancelled
        with (
            patch("src.core.system_ops.is_running_as_admin", return_value=False),
            patch("ctypes.windll.shell32", fake_shell32),
        ):
            result = relaunch_as_administrator()
            self.assertFalse(result.success)
            self.assertIn("cancelada", result.message)


class TestElevatedExplorerSupport(unittest.TestCase):
    """Everything with run_as_admin=1 requires QuickMove to run elevated (UIPI)."""

    def test_elevation_error_is_explorer_bridge_error(self) -> None:
        ctx = ForegroundWindowContext(
            hwnd=1,
            class_name="EVERYTHING",
            process_name="everything.exe",
            pid=42,
            thread_id=1,
            title="Everything",
            kind=ExplorerKind.EVERYTHING,
        )
        err = ExplorerBridge._build_elevation_error(ctx)
        self.assertIsInstance(err, eb.ElevationMismatchError)
        self.assertIsInstance(err, ExplorerBridgeError)

    def test_everything_selection_raises_elevation_error_on_uipi_mismatch(self) -> None:
        ctx = ForegroundWindowContext(
            hwnd=1,
            class_name="EVERYTHING",
            process_name="everything.exe",
            pid=42,
            thread_id=1,
            title="Everything",
            kind=ExplorerKind.EVERYTHING,
        )
        with patch.object(eb, "_is_target_process_elevated_mismatch", return_value=True):
            with self.assertRaises(eb.ElevationMismatchError):
                ExplorerBridge()._get_everything_selection(ctx)

    def test_always_run_as_admin_setting_roundtrip(self) -> None:
        self.assertFalse(AppSettings().always_run_as_admin)
        restored = AppSettings.from_dict(AppSettings(always_run_as_admin=True).to_dict())
        self.assertTrue(restored.always_run_as_admin)
        self.assertFalse(AppSettings.from_dict({}).always_run_as_admin)

    def test_startup_task_xml_is_valid_and_elevated(self) -> None:
        from xml.etree import ElementTree as ET

        from src.core.system_ops import build_startup_task_xml

        xml = build_startup_task_xml(
            r"C:\Program Files\QuickMove & Co\QuickShortcuts.exe", "", r"PC\sophi"
        )
        root = ET.fromstring(xml.split("?>", 1)[1])
        ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
        self.assertEqual(root.find(".//t:RunLevel", ns).text, "HighestAvailable")
        self.assertEqual(root.find(".//t:DisallowStartIfOnBatteries", ns).text, "false")
        self.assertEqual(root.find(".//t:ExecutionTimeLimit", ns).text, "PT0S")
        self.assertIn("QuickMove & Co", root.find(".//t:Command", ns).text)

    def test_toggle_always_admin_on_non_admin_restarts_and_reverts_on_uac_cancel(self) -> None:
        from src import main as app_main

        fake_app = app_main.QuickMoveApplication.__new__(app_main.QuickMoveApplication)
        fake_app._state_lock = app_main.threading.Lock()
        fake_app._shortcuts = []
        fake_app._settings = AppSettings(always_run_as_admin=False)
        fake_app._persist_state = MagicMock(return_value=True)
        fake_app._push_ui_state = MagicMock()
        fake_app._restart_as_admin = MagicMock(return_value=False)
        fake_app._tray = MagicMock()

        with patch.object(app_main, "is_running_as_admin", return_value=False):
            fake_app._toggle_always_admin(True)

        fake_app._restart_as_admin.assert_called_once()
        self.assertFalse(fake_app._settings.always_run_as_admin)
        fake_app._push_ui_state.assert_called_once()

    def test_toggle_always_admin_when_already_admin_persists_and_updates_startup(self) -> None:
        from src import main as app_main

        fake_app = app_main.QuickMoveApplication.__new__(app_main.QuickMoveApplication)
        fake_app._state_lock = app_main.threading.Lock()
        fake_app._shortcuts = []
        fake_app._settings = AppSettings(always_run_as_admin=False, run_on_startup=True)
        fake_app._persist_state = MagicMock(return_value=True)
        fake_app._push_ui_state = MagicMock()
        fake_app._tray = MagicMock()

        with (
            patch.object(app_main, "is_running_as_admin", return_value=True),
            patch.object(app_main, "set_startup_enabled") as mock_startup,
        ):
            fake_app._toggle_always_admin(True)
            self.assertTrue(fake_app._settings.always_run_as_admin)
            mock_startup.assert_called_with(True, elevated=True)

            fake_app._toggle_always_admin(False)
            self.assertFalse(fake_app._settings.always_run_as_admin)
            mock_startup.assert_called_with(True, elevated=False)


if __name__ == "__main__":
    unittest.main()
