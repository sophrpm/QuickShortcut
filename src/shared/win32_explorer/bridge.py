"""Universal Windows file explorer bridge orchestrating COM, ListView, and safe clipboard."""

from __future__ import annotations

import ctypes
import threading
import time

import pythoncom
import pywintypes
import win32com.client
import win32gui
import win32process
from win32com.shell import shell as win32_shell

from src.shared.win32_explorer.clipboard_capture import (
    parse_clipboard_text_paths,
    read_paths_from_clipboard as _read_paths_from_clipboard,
    restore_clipboard as _restore_clipboard,
    send_clean_ctrl_c as _send_clean_ctrl_c,
    snapshot_clipboard as _snapshot_clipboard,
)
from src.shared.win32_explorer.listview_reader import (
    deduplicate_existing_paths,
    is_absolute_windows_path,
    normalize_directory_cell,
    read_everything_listview,
    resolve_listview_row_path,
)
from src.shared.win32_explorer.structs import (
    ACTIVE_TAB_WINDOW_CLASS,
    CLIPBOARD_POLL_INTERVAL_SEC,
    CLIPBOARD_WAIT_TIMEOUT_SEC,
    COMMON_DIALOG_CLASS,
    DESKTOP_WINDOW_CLASSES,
    EXCLUDED_UNIVERSAL_EXES,
    EXPLORER_WINDOW_CLASS,
    IGNORED_SHELL_CLASSES,
    KNOWN_FILE_EXPLORER_EXES,
    NATIVE_EXPLORER_CLASSES,
    SHELL_DEFVIEW_CLASS,
    SWC_DESKTOP,
    SWFO_NEEDDISPATCH,
    TERMINAL_WINDOW_CLASSES,
    TEXT_INPUT_CLASS_PREFIXES,
    ElevationMismatchError,
    ExplorerBridgeError,
    ExplorerKind,
    ForegroundWindowContext,
    _GUITHREADINFO,
    _INPUT,
    _LVITEMW_32,
    _LVITEMW_64,
)
from src.shared.win32_explorer.win32_bindings import (
    _ADVAPI32,
    _KERNEL32,
    _USER32,
    com_apartment as _com_apartment,
)
from src.shared.win32_explorer.window_classifier import (
    classify_foreground_window,
    find_child_window_by_classes as _find_child_window_by_classes,
    get_focused_control_class as _get_focused_control_class,
    get_process_executable_name as _get_process_executable_name,
    is_target_process_elevated_mismatch as _is_target_process_elevated_mismatch,
)
from src.utils.logger import get_logger

logger = get_logger("shared.win32_explorer.bridge")

_THREAD_COM_STATE = threading.local()


def init_thread_com_shell() -> None:
    """Pre-initialize an STA COM apartment and cached ``Shell.Application`` on the current worker thread."""
    if getattr(_THREAD_COM_STATE, "initialized", False):
        return
    try:
        pythoncom.CoInitialize()
        _THREAD_COM_STATE.initialized = True
        try:
            _THREAD_COM_STATE.shell_app = win32com.client.Dispatch("Shell.Application")
        except Exception:  # noqa: BLE001
            _THREAD_COM_STATE.shell_app = None
    except Exception as exc:  # noqa: BLE001
        logger.debug("Pre-warming worker COM STA apartment failed: %s", exc)


def cleanup_thread_com_shell() -> None:
    """Release any cached ``Shell.Application`` proxy and uninitialize COM on the current worker thread."""
    if not getattr(_THREAD_COM_STATE, "initialized", False):
        return
    _THREAD_COM_STATE.shell_app = None
    _THREAD_COM_STATE.initialized = False
    try:
        pythoncom.CoUninitialize()
    except Exception:  # noqa: BLE001
        pass


def _pump_sta_messages() -> None:
    """Drain pending Win32/COM STA messages on pre-warmed worker threads to prevent stale proxies."""
    try:
        pythoncom.PumpWaitingMessages()
    except Exception:  # noqa: BLE001
        pass


def _get_or_create_thread_shell_app(*, force_refresh: bool = False) -> object:
    """Return a cached ``Shell.Application`` proxy on pre-warmed STA threads (or create fresh)."""
    if not getattr(_THREAD_COM_STATE, "initialized", False):
        return win32com.client.Dispatch("Shell.Application")
    _pump_sta_messages()
    cached = getattr(_THREAD_COM_STATE, "shell_app", None)
    if cached is None or force_refresh:
        cached = win32com.client.Dispatch("Shell.Application")
        _THREAD_COM_STATE.shell_app = cached
    return cached


def _is_text_input_focused(thread_id: int) -> bool:
    """Return True if the focused child control in ``thread_id`` is a text box (e.g. Search/Address)."""
    if not thread_id:
        return False
    focused_class = _get_focused_control_class(thread_id)
    if not focused_class:
        return False
    if any(focused_class.startswith(prefix) for prefix in TEXT_INPUT_CLASS_PREFIXES):
        return True
    lower = focused_class.lower()
    return "searcheditbox" in lower or "richedit" in lower


class ExplorerBridge:
    """Inspects the foreground file explorer window to retrieve selected filesystem paths."""

    def __init__(self) -> None:
        self._clipboard_lock = threading.Lock()

    def get_foreground_window_context(self) -> ForegroundWindowContext | None:
        """Inspect and classify the current Windows foreground window."""
        try:
            hwnd = int(win32gui.GetForegroundWindow())
            if not hwnd:
                return None
            class_name = str(win32gui.GetClassName(hwnd) or "").strip()
            title = str(win32gui.GetWindowText(hwnd) or "").strip()
            thread_id, pid = win32process.GetWindowThreadProcessId(hwnd)
            thread_id = int(thread_id or 0)
            pid = int(pid or 0)
        except pywintypes.error as exc:
            logger.debug("Could not query foreground window metadata: %s", exc)
            return None

        process_name = _get_process_executable_name(pid)
        has_shell_defview = False
        if (
            class_name in DESKTOP_WINDOW_CLASSES
            or class_name == COMMON_DIALOG_CLASS
            or (
                class_name not in NATIVE_EXPLORER_CLASSES
                and class_name not in IGNORED_SHELL_CLASSES
                and class_name not in TERMINAL_WINDOW_CLASSES
                and process_name not in EXCLUDED_UNIVERSAL_EXES
                and process_name not in KNOWN_FILE_EXPLORER_EXES
            )
        ):
            has_shell_defview = (
                _find_child_window_by_classes(hwnd, frozenset({SHELL_DEFVIEW_CLASS})) is not None
            )

        kind = classify_foreground_window(
            class_name=class_name,
            process_name=process_name,
            pid=pid,
            has_shell_defview=has_shell_defview,
        )
        return ForegroundWindowContext(
            hwnd=hwnd,
            class_name=class_name,
            process_name=process_name,
            pid=pid,
            thread_id=thread_id,
            title=title,
            kind=kind,
        )

    def get_foreground_explorer_hwnd(self) -> int | None:
        """Return the foreground window handle if it belongs to a recognized file explorer."""
        ctx = self.get_foreground_window_context()
        if ctx is None or ctx.kind in (ExplorerKind.IGNORED, ExplorerKind.UNKNOWN):
            return None
        return ctx.hwnd

    def get_active_selection(self, *, allow_universal_fallback: bool = True) -> list[str] | None:
        """Retrieve selected filesystem paths from the active file explorer window."""
        ctx = self.get_foreground_window_context()
        if ctx is None or ctx.kind is ExplorerKind.IGNORED:
            return None

        logger.info(
            "File hotkey target window: kind=%s class=%r process=%r pid=%d",
            ctx.kind.value,
            ctx.class_name,
            ctx.process_name,
            ctx.pid,
        )

        if ctx.kind is ExplorerKind.NATIVE_EXPLORER:
            return self._get_native_explorer_selection(
                ctx.hwnd,
                thread_id=ctx.thread_id,
                allow_clipboard_fallback=allow_universal_fallback,
            )

        if ctx.kind is ExplorerKind.DESKTOP:
            return self._get_desktop_selection(
                ctx,
                allow_clipboard_fallback=allow_universal_fallback,
            )

        if not allow_universal_fallback:
            return None

        if ctx.kind is ExplorerKind.EVERYTHING:
            return self._get_everything_selection(ctx)

        if ctx.kind in (ExplorerKind.KNOWN_THIRD_PARTY, ExplorerKind.SHELL_DIALOG):
            return self._get_third_party_selection(ctx, strict_hdrop_only=False)

        focused_class = _get_focused_control_class(ctx.thread_id)
        if any(focused_class.startswith(prefix) for prefix in TEXT_INPUT_CLASS_PREFIXES):
            logger.debug(
                "Skipping unknown window (%s) because focused control is text input (%s).",
                ctx.process_name or ctx.class_name,
                focused_class,
            )
            return None

        if _is_target_process_elevated_mismatch(ctx.pid):
            return None

        paths = self._extract_via_safe_clipboard(allow_text_paths=False)
        if not paths:
            return None
        logger.info(
            "Extracted %d path(s) from generic file explorer '%s' (%s).",
            len(paths),
            ctx.process_name or ctx.class_name,
            ctx.class_name,
        )
        return paths

    def _get_native_explorer_selection(
        self,
        foreground_hwnd: int,
        *,
        thread_id: int = 0,
        allow_clipboard_fallback: bool = True,
    ) -> list[str]:
        """Read selection from native Windows File Explorer via STA COM with safe fallback.

        Handles Windows 11 multi-tab visibility (`ShellTabWindowClass`), stale cached COM proxies,
        and Windows 11 Home/Gallery/Search/OneDrive/checkbox selections where `SelectedItems()`
        may lag or return empty despite visibly selected items.
        """
        active_tab_hwnd = self._get_active_tab_hwnd(foreground_hwnd, thread_id=thread_id)
        prewarmed = bool(getattr(_THREAD_COM_STATE, "initialized", False))

        def _query_com(*, force_refresh: bool) -> tuple[bool, list[str]]:
            shell_app = _get_or_create_thread_shell_app(force_refresh=force_refresh)
            windows = shell_app.Windows()  # type: ignore[attr-defined]
            target_window = self._find_matching_window(
                windows=windows,
                foreground_hwnd=foreground_hwnd,
                active_tab_hwnd=active_tab_hwnd,
            )
            if target_window is None:
                return False, []
            return True, self._extract_selected_paths(target_window)

        def _clipboard_recover(reason: str) -> list[str]:
            if not allow_clipboard_fallback:
                return []
            if _is_text_input_focused(thread_id):
                logger.debug(
                    "Skipping safe clipboard recovery on %s (hwnd=%s): text input is focused.",
                    EXPLORER_WINDOW_CLASS,
                    foreground_hwnd,
                )
                return []
            recovered = self._extract_via_safe_clipboard(allow_text_paths=False)
            if recovered:
                logger.info(
                    "Recovered %d selected path(s) from %s via safe clipboard (%s).",
                    len(recovered),
                    EXPLORER_WINDOW_CLASS,
                    reason,
                )
            return recovered

        try:
            if prewarmed:
                try:
                    found, paths = _query_com(force_refresh=False)
                except pywintypes.com_error:
                    found, paths = _query_com(force_refresh=True)
                else:
                    if not paths:
                        # Refresh cached Shell.Application proxy once in case explorer.exe tabs changed.
                        found, paths = _query_com(force_refresh=True)
            else:
                with _com_apartment():
                    found, paths = _query_com(force_refresh=True)

            if paths:
                return paths

            if not found:
                logger.warning(
                    "Foreground %s (hwnd=%s) was not found in Shell.Application; "
                    "falling back to safe clipboard extraction.",
                    EXPLORER_WINDOW_CLASS,
                    foreground_hwnd,
                )
                return _clipboard_recover("window not in Shell.Application")

            return _clipboard_recover("COM SelectedItems returned empty")
        except pywintypes.com_error as exc:
            logger.error("COM failure reading File Explorer selection: %s", exc)
            recovered = _clipboard_recover("COM error")
            if recovered:
                return recovered
            raise ExplorerBridgeError(
                "No se pudo comunicar con el Explorador de Windows mediante COM."
            ) from exc
        except Exception as exc:  # noqa: BLE001
            logger.exception("Unexpected error querying File Explorer selection.")
            raise ExplorerBridgeError(
                f"Error inesperado al leer la selección del Explorador: {exc}"
            ) from exc

    def _get_desktop_selection(
        self,
        ctx: ForegroundWindowContext,
        *,
        allow_clipboard_fallback: bool = True,
    ) -> list[str]:
        """Read selected Desktop items via ``ShellWindows.FindWindowSW(SWC_DESKTOP)``."""
        prewarmed = bool(getattr(_THREAD_COM_STATE, "initialized", False))
        try:
            if prewarmed:
                for force_refresh in (False, True):
                    shell_app = _get_or_create_thread_shell_app(force_refresh=force_refresh)
                    windows = shell_app.Windows()  # type: ignore[attr-defined]
                    desktop_window = windows.FindWindowSW(
                        0, None, SWC_DESKTOP, 0, SWFO_NEEDDISPATCH
                    )
                    if desktop_window is not None:
                        paths = self._extract_selected_paths(desktop_window)
                        if paths:
                            return paths
            else:
                with _com_apartment():
                    shell_app = win32com.client.Dispatch("Shell.Application")
                    windows = shell_app.Windows()
                    desktop_window = windows.FindWindowSW(
                        0, None, SWC_DESKTOP, 0, SWFO_NEEDDISPATCH
                    )
                    if desktop_window is not None:
                        paths = self._extract_selected_paths(desktop_window)
                        if paths:
                            return paths
        except Exception as exc:  # noqa: BLE001
            logger.debug("Desktop COM lookup failed, falling back to clipboard: %s", exc)

        if not allow_clipboard_fallback or _is_text_input_focused(ctx.thread_id):
            return []
        return self._extract_via_safe_clipboard(allow_text_paths=False)

    def _get_everything_selection(self, ctx: ForegroundWindowContext) -> list[str]:
        """Read selection from Voidtools Everything via direct ListView or safe clipboard."""
        if _is_target_process_elevated_mismatch(ctx.pid):
            raise self._build_elevation_error(ctx)

        lv_paths = self._read_everything_listview(ctx)
        if lv_paths is not None:
            logger.debug(
                "Read %d path(s) directly from Everything ListView (no clipboard).",
                len(lv_paths),
            )
            return lv_paths

        logger.debug("Everything ListView did not yield full paths; using safe clipboard fallback.")
        return self._extract_via_safe_clipboard(allow_text_paths=True)

    def _get_third_party_selection(
        self,
        ctx: ForegroundWindowContext,
        *,
        strict_hdrop_only: bool,
    ) -> list[str]:
        """Read selection from a known third-party file explorer or shell Open/Save dialog."""
        if _is_target_process_elevated_mismatch(ctx.pid):
            raise self._build_elevation_error(ctx)

        paths = self._extract_via_safe_clipboard(allow_text_paths=not strict_hdrop_only)
        logger.debug(
            "Extracted %d path(s) from '%s' (%s) via safe clipboard.",
            len(paths),
            ctx.process_name or ctx.class_name,
            ctx.class_name,
        )
        return paths

    def _read_everything_listview(self, ctx: ForegroundWindowContext) -> list[str] | None:
        return read_everything_listview(
            ctx,
            on_elevation_mismatch=self._build_elevation_error,
            is_elevated_mismatch_fn=_is_target_process_elevated_mismatch,
        )

    def _extract_via_safe_clipboard(self, *, allow_text_paths: bool) -> list[str]:
        """Extract selected file paths via sequence-verified ``Ctrl+C`` + clipboard restore."""
        with self._clipboard_lock:
            snapshot = _snapshot_clipboard()
            seq_before = int(_USER32.GetClipboardSequenceNumber())
            clipboard_changed = False

            try:
                _send_clean_ctrl_c()

                deadline = time.monotonic() + CLIPBOARD_WAIT_TIMEOUT_SEC
                while time.monotonic() < deadline:
                    if int(_USER32.GetClipboardSequenceNumber()) != seq_before:
                        clipboard_changed = True
                        break
                    time.sleep(CLIPBOARD_POLL_INTERVAL_SEC)

                if not clipboard_changed:
                    return []

                time.sleep(0.003)
                return _read_paths_from_clipboard(allow_text_paths=allow_text_paths)
            finally:
                if clipboard_changed:
                    _restore_clipboard(snapshot)

    @staticmethod
    def _build_elevation_error(ctx: ForegroundWindowContext) -> ElevationMismatchError:
        """Build a clear, toast-friendly Spanish UIPI error when the target runs as Admin."""
        app_name = ctx.display_app_name
        if ctx.kind is ExplorerKind.EVERYTHING:
            return ElevationMismatchError(
                "Everything corre como Administrador. Activa 'Siempre Admin' en el panel "
                "izquierdo de QuickShortcut o desactiva 'Ejecutar como administrador' en Everything."
            )
        return ElevationMismatchError(
            f"{app_name} corre como Administrador y Windows bloquea leer su selección. "
            "Activa 'Siempre Admin' en el panel izquierdo de QuickShortcut."
        )

    @staticmethod
    def _get_active_tab_hwnd(foreground_hwnd: int, *, thread_id: int = 0) -> int | None:
        """Locate the actually visible/focused ``ShellTabWindowClass`` tab on Windows 11.

        Windows 11 keeps inactive tabs as hidden ``ShellTabWindowClass`` children of
        ``CabinetWClass``. Checking only the first ``FindWindowEx`` child can match a hidden
        background tab whose selection is empty.
        """
        # 1) Prefer the visible ShellTabWindowClass ancestor of the focused control (when available).
        if thread_id:
            try:
                info = _GUITHREADINFO()
                info.cbSize = ctypes.sizeof(_GUITHREADINFO)
                if _USER32.GetGUIThreadInfo(thread_id, ctypes.byref(info)):
                    cur = int(info.hwndFocus or 0)
                    for _ in range(16):
                        if not cur or cur == foreground_hwnd:
                            break
                        if (
                            str(win32gui.GetClassName(cur) or "") == ACTIVE_TAB_WINDOW_CLASS
                            and bool(win32gui.IsWindowVisible(cur))
                        ):
                            return cur
                        cur = int(win32gui.GetParent(cur) or 0)
            except (pywintypes.error, OSError, ValueError):
                pass

        # 2) Iterate all ShellTabWindowClass children and pick the currently visible active tab.
        first_tab: int | None = None
        prev_child = 0
        try:
            for _ in range(64):
                child = int(
                    win32gui.FindWindowEx(
                        foreground_hwnd, prev_child, ACTIVE_TAB_WINDOW_CLASS, None
                    )
                )
                if not child:
                    break
                if first_tab is None:
                    first_tab = child
                if bool(win32gui.IsWindowVisible(child)):
                    return child
                prev_child = child
        except pywintypes.error:
            pass

        return first_tab

    def _find_matching_window(
        self,
        windows: object,
        foreground_hwnd: int,
        active_tab_hwnd: int | None,
    ) -> object | None:
        """Find the COM Shell window matching the foreground HWND and active tab."""
        fallback_match: object | None = None
        try:
            count = int(windows.Count)  # type: ignore[attr-defined]
        except (AttributeError, pywintypes.com_error):
            return None

        for index in range(count):
            try:
                shell_window = windows.Item(index)  # type: ignore[attr-defined]
                if shell_window is None or int(shell_window.HWND) != foreground_hwnd:
                    continue
            except (AttributeError, ValueError, pywintypes.com_error):
                continue

            if fallback_match is None:
                fallback_match = shell_window

            if active_tab_hwnd is None:
                return shell_window

            tab_hwnd = self._get_shell_browser_hwnd(shell_window)
            if tab_hwnd == active_tab_hwnd:
                return shell_window

        return fallback_match

    @staticmethod
    def _get_shell_browser_hwnd(shell_window: object) -> int | None:
        """Query ``IShellBrowser.GetWindow()`` to identify a Windows 11 Explorer tab."""
        try:
            ole_obj = shell_window._oleobj_  # type: ignore[attr-defined]
            service_provider = ole_obj.QueryInterface(pythoncom.IID_IServiceProvider)
            shell_browser = service_provider.QueryService(
                win32_shell.SID_STopLevelBrowser,
                win32_shell.IID_IShellBrowser,
            )
            return int(shell_browser.GetWindow())
        except (AttributeError, pywintypes.com_error, ValueError):
            return None

    @staticmethod
    def _extract_selected_paths(shell_window: object) -> list[str]:
        """Extract existing filesystem paths from ``window.Document.SelectedItems()``."""
        document = getattr(shell_window, "Document", None)
        if document is None:
            return []

        selected_items = document.SelectedItems()
        raw_paths: list[str] = []
        for item in selected_items:
            try:
                raw_path = str(item.Path).strip()
            except (AttributeError, pywintypes.com_error):
                continue
            if raw_path:
                raw_paths.append(raw_path)

        return deduplicate_existing_paths(raw_paths)


__all__ = [
    "CLIPBOARD_POLL_INTERVAL_SEC",
    "CLIPBOARD_WAIT_TIMEOUT_SEC",
    "ElevationMismatchError",
    "ExplorerBridge",
    "ExplorerBridgeError",
    "ExplorerKind",
    "ForegroundWindowContext",
    "_ADVAPI32",
    "_INPUT",
    "_KERNEL32",
    "_LVITEMW_32",
    "_LVITEMW_64",
    "_USER32",
    "classify_foreground_window",
    "cleanup_thread_com_shell",
    "deduplicate_existing_paths",
    "init_thread_com_shell",
    "is_absolute_windows_path",
    "normalize_directory_cell",
    "parse_clipboard_text_paths",
    "resolve_listview_row_path",
]
