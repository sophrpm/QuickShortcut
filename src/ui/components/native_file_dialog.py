"""Native Windows 11 File Explorer dialogs (IFileOpenDialog) with all-files visibility, single-click folder select, and deferred screen centering."""

from __future__ import annotations

import contextlib
import ctypes
import os
from ctypes import wintypes
from pathlib import Path
from typing import Callable, Iterator

from src.utils.logger import get_logger

logger = get_logger("ui.components.native_file_dialog")

# --- COM CLSIDs / IIDs ---
CLSID_FILE_OPEN_DIALOG = "{DC1C5A9C-E88A-4dde-A5A1-60F82A20AEF7}"
IID_IFILE_OPEN_DIALOG = "{D57C7288-D4AD-4768-BE02-9D969532D960}"
IID_ISHELL_ITEM = "{43826D1E-E718-42EE-BC55-A1E261C37BFE}"
# Dedicated ClientGuid isolates persisted dialog state from legacy Save dialog registry entries.
FOLDER_DIALOG_CLIENT_GUID = "{7A4E2F10-9B5C-4D3E-8A1F-6C2D9E0B4A12}"

# --- FILEOPENDIALOGOPTIONS (FOS_*) ---
FOS_OVERWRITEPROMPT = 0x00000002
FOS_PICKFOLDERS = 0x00000020
FOS_FORCEFILESYSTEM = 0x00000040
FOS_NOVALIDATE = 0x00000100
FOS_PATHMUSTEXIST = 0x00000800
FOS_FILEMUSTEXIST = 0x00001000
FOS_CREATEPROMPT = 0x00002000
FOS_DONTADDTORECENT = 0x02000000

# --- IShellItem::GetDisplayName ---
SIGDN_FILESYSPATH = 0x80058000

# --- HRESULT constants ---
S_OK = 0
COINIT_APARTMENTTHREADED = 0x2
CLSCTX_INPROC_SERVER = 0x1
HRESULT_CANCELLED = -2147023673  # 0x800704C7 (ERROR_CANCELLED)

# --- Win32 CBT hook, subclassing & deferred window positioning ---
WH_CBT = 5
HCBT_ACTIVATE = 5
WM_CLOSE = 0x0010
WM_NCDESTROY = 0x0082
WM_COMMAND = 0x0111
WM_TIMER = 0x0113
WM_APP_CENTER_DIALOG = 0x8051
TIMER_ID_RECENTER = 0x5154
CENTER_SUBCLASS_ID = 0x5152
OK_SUBCLASS_ID = 0x5153
IDOK = 1
BN_CLICKED = 0
MONITOR_DEFAULTTONEAREST = 2
HWND_TOPMOST = ctypes.c_void_p(-1)
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_POPUP = 0x80000000

FOLDER_SENTINEL_NAME = "Seleccionar esta carpeta"

LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, WPARAM, LPARAM)
SUBCLASSPROC = ctypes.WINFUNCTYPE(
    LRESULT,
    wintypes.HWND,
    wintypes.UINT,
    WPARAM,
    LPARAM,
    ctypes.c_size_t,
    ctypes.c_size_t,
)


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _COMDLG_FILTERSPEC(ctypes.Structure):
    _fields_ = [
        ("pszName", wintypes.LPCWSTR),
        ("pszSpec", wintypes.LPCWSTR),
    ]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


def _bind_win32() -> tuple[
    ctypes.WinDLL | None,
    ctypes.WinDLL | None,
    ctypes.OleDLL | None,
    ctypes.OleDLL | None,
    ctypes.WinDLL | None,
]:
    if os.name != "nt":
        return None, None, None, None, None

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    ole32 = ctypes.OleDLL("ole32")
    shell32 = ctypes.OleDLL("shell32")
    comctl32 = ctypes.WinDLL("comctl32", use_last_error=True)

    user32.SetWindowsHookExW.argtypes = [
        ctypes.c_int,
        HOOKPROC,
        wintypes.HINSTANCE,
        wintypes.DWORD,
    ]
    user32.SetWindowsHookExW.restype = wintypes.HHOOK

    user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    user32.UnhookWindowsHookEx.restype = wintypes.BOOL

    user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, WPARAM, LPARAM]
    user32.CallNextHookEx.restype = LRESULT

    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int

    user32.GetDlgItem.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetDlgItem.restype = wintypes.HWND

    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL

    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL

    user32.SetTimer.argtypes = [
        wintypes.HWND,
        ctypes.c_size_t,
        wintypes.UINT,
        ctypes.c_void_p,
    ]
    user32.SetTimer.restype = ctypes.c_size_t

    user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
    user32.KillTimer.restype = wintypes.BOOL

    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL

    user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL

    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.GetCursorPos.restype = wintypes.BOOL

    user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    user32.MonitorFromPoint.restype = wintypes.HMONITOR

    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL

    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.MonitorFromWindow.restype = wintypes.HMONITOR

    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.HMENU,
        wintypes.HINSTANCE,
        ctypes.c_void_p,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND

    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL

    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL

    kernel32.GetCurrentThreadId.argtypes = []
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD

    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    ole32.CoInitializeEx.restype = ctypes.c_long

    ole32.CLSIDFromString.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(_GUID)]
    ole32.CLSIDFromString.restype = ctypes.HRESULT

    ole32.CoCreateInstance.argtypes = [
        ctypes.POINTER(_GUID),
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    ole32.CoCreateInstance.restype = ctypes.HRESULT

    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    ole32.CoTaskMemFree.restype = None

    shell32.SHCreateItemFromParsingName.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_void_p,
        ctypes.POINTER(_GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    shell32.SHCreateItemFromParsingName.restype = ctypes.c_long

    comctl32.SetWindowSubclass.argtypes = [
        wintypes.HWND,
        SUBCLASSPROC,
        ctypes.c_size_t,
        ctypes.c_size_t,
    ]
    comctl32.SetWindowSubclass.restype = wintypes.BOOL

    comctl32.DefSubclassProc.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        WPARAM,
        LPARAM,
    ]
    comctl32.DefSubclassProc.restype = LRESULT

    comctl32.RemoveWindowSubclass.argtypes = [
        wintypes.HWND,
        SUBCLASSPROC,
        ctypes.c_size_t,
    ]
    comctl32.RemoveWindowSubclass.restype = wintypes.BOOL

    return user32, kernel32, ole32, shell32, comctl32


_USER32, _KERNEL32, _OLE32, _SHELL32, _COMCTL32 = _bind_win32()


def _guid(text: str) -> _GUID:
    assert _OLE32 is not None
    g = _GUID()
    _OLE32.CLSIDFromString(text, ctypes.byref(g))
    return g


def _vtable_fn(
    obj_ptr: ctypes.c_void_p,
    index: int,
    restype: object,
    *argtypes: object,
):
    vtbl = ctypes.cast(
        ctypes.cast(obj_ptr, ctypes.POINTER(ctypes.c_void_p))[0],
        ctypes.POINTER(ctypes.c_void_p),
    )
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[index])


def _release_com(obj_ptr: ctypes.c_void_p) -> None:
    if obj_ptr and obj_ptr.value:
        try:
            _vtable_fn(obj_ptr, 2, wintypes.ULONG)(obj_ptr)
        except Exception:  # noqa: BLE001
            pass


def _shell_item_to_path(psi: ctypes.c_void_p) -> str | None:
    """Extract filesystem path from an ``IShellItem`` via ``GetDisplayName`` (vtable index 5)."""
    assert _OLE32 is not None
    if not psi or not psi.value:
        return None
    raw_ptr = ctypes.c_void_p()
    hr = _vtable_fn(
        psi,
        5,
        ctypes.c_long,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
    )(psi, SIGDN_FILESYSPATH, ctypes.byref(raw_ptr))
    if hr != S_OK or not raw_ptr.value:
        return None
    try:
        return ctypes.wstring_at(raw_ptr.value)
    finally:
        _OLE32.CoTaskMemFree(raw_ptr)


def _query_dialog_shell_item(dlg: ctypes.c_void_p, vtable_index: int) -> str | None:
    """Invoke a COM ``IFileDialog`` method returning an ``IShellItem**`` and read its path."""
    psi = ctypes.c_void_p()
    hr = _vtable_fn(dlg, vtable_index, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))(
        dlg, ctypes.byref(psi)
    )
    if hr != S_OK or not psi.value:
        return None
    try:
        return _shell_item_to_path(psi)
    finally:
        _release_com(psi)


def _query_open_dialog_selected_items(dlg: ctypes.c_void_p) -> list[str]:
    """Query ``IFileOpenDialog::GetSelectedItems`` (vtable index 28) for highlighted Shell View items."""
    arr_ptr = ctypes.c_void_p()
    hr = _vtable_fn(dlg, 28, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))(
        dlg, ctypes.byref(arr_ptr)
    )
    if hr != S_OK or not arr_ptr.value:
        return []
    paths: list[str] = []
    try:
        count = wintypes.DWORD(0)
        hr_cnt = _vtable_fn(arr_ptr, 7, ctypes.c_long, ctypes.POINTER(wintypes.DWORD))(
            arr_ptr, ctypes.byref(count)
        )
        if hr_cnt != S_OK or count.value == 0:
            return []
        for idx in range(int(count.value)):
            psi = ctypes.c_void_p()
            hr_item = _vtable_fn(
                arr_ptr,
                8,
                ctypes.c_long,
                wintypes.DWORD,
                ctypes.POINTER(ctypes.c_void_p),
            )(arr_ptr, idx, ctypes.byref(psi))
            if hr_item != S_OK or not psi.value:
                continue
            try:
                path = _shell_item_to_path(psi)
                if path:
                    paths.append(path)
            finally:
                _release_com(psi)
    finally:
        _release_com(arr_ptr)
    return paths


def _query_dialog_file_name(dlg: ctypes.c_void_p) -> str | None:
    """Read current text inside the native dialog's filename edit box via ``GetFileName`` (index 16)."""
    assert _OLE32 is not None
    raw_ptr = ctypes.c_void_p()
    hr = _vtable_fn(dlg, 16, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))(
        dlg, ctypes.byref(raw_ptr)
    )
    if hr != S_OK or not raw_ptr.value:
        return None
    try:
        return ctypes.wstring_at(raw_ptr.value).strip()
    finally:
        _OLE32.CoTaskMemFree(raw_ptr)


def compute_native_folder_dialog_options(current_flags: int) -> int:
    """Compute Windows 11 ``IFileOpenDialog`` flags showing ALL files & folders cleanly."""
    enabled = (
        FOS_NOVALIDATE | FOS_PATHMUSTEXIST | FOS_DONTADDTORECENT | FOS_FORCEFILESYSTEM
    )
    disabled = (
        FOS_OVERWRITEPROMPT | FOS_PICKFOLDERS | FOS_FILEMUSTEXIST | FOS_CREATEPROMPT
    )
    return (current_flags | enabled) & ~disabled


def resolve_ok_button_directory(
    *,
    selected_item_path: str | None,
    typed_name: str | None,
    current_folder_path: str | None,
    selected_items: list[str] | None = None,
) -> str | None:
    """Resolve the target directory when clicking ``Seleccionar carpeta`` in the native dialog.

    Priority order:
    1. A single-clicked/highlighted folder in the Shell View (no need to double-click/open it).
    2. An explicit existing directory typed in the edit box (absolute or relative to current folder).
    3. The currently opened directory (including when a file is clicked or nothing is selected).
    """
    candidates_from_view: list[str] = []
    if selected_items:
        candidates_from_view.extend(selected_items)
    if selected_item_path and selected_item_path not in candidates_from_view:
        candidates_from_view.append(selected_item_path)

    for raw_sel in candidates_from_view:
        sel = Path(raw_sel)
        try:
            if sel.exists() and sel.is_dir():
                return str(sel)
        except OSError:
            continue

    cleaned_typed = (typed_name or "").strip().strip('"')
    if cleaned_typed and cleaned_typed.lower() != FOLDER_SENTINEL_NAME.lower():
        typed_path = Path(cleaned_typed)
        candidates: list[Path] = [typed_path]
        if not typed_path.is_absolute() and current_folder_path:
            candidates.insert(0, Path(current_folder_path) / typed_path)
        for cand in candidates:
            try:
                if cand.exists() and cand.is_dir():
                    return str(cand)
            except OSError:
                continue

    if current_folder_path:
        cur = Path(current_folder_path)
        try:
            if cur.exists() and cur.is_dir():
                return str(cur)
        except OSError:
            pass

    for raw_sel in candidates_from_view:
        parent = Path(raw_sel).parent
        try:
            if parent.exists() and parent.is_dir():
                return str(parent)
        except OSError:
            continue

    return None


def resolve_picked_directory(
    result_path: str | None,
    fallback_folder: str | None = None,
) -> str | None:
    """Normalize a native ``IFileOpenDialog`` selection into its target directory path."""
    if result_path:
        chosen = Path(result_path)
        try:
            if chosen.exists() and chosen.is_dir():
                return str(chosen)
        except OSError:
            pass
        parent = chosen.parent
        try:
            if parent.exists() and parent.is_dir():
                return str(parent)
        except OSError:
            pass
    if fallback_folder:
        fb = Path(fallback_folder)
        try:
            if fb.exists() and fb.is_dir():
                return str(fb)
        except OSError:
            pass
    return None


def _get_hwnd_size(hwnd: int) -> tuple[int, int]:
    if _USER32 is None:
        return 0, 0
    rect = wintypes.RECT()
    if not _USER32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return 0, 0
    return int(rect.right - rect.left), int(rect.bottom - rect.top)


def _get_target_monitor_work_rect(owner_hwnd: int = 0) -> wintypes.RECT | None:
    """Return the work area ``RECT`` for ``owner_hwnd``'s monitor, or cursor monitor if unowned."""
    if _USER32 is None:
        return None
    hmon = None
    if owner_hwnd and _USER32.IsWindow(owner_hwnd):
        hmon = _USER32.MonitorFromWindow(owner_hwnd, MONITOR_DEFAULTTONEAREST)
    if not hmon:
        pt = wintypes.POINT()
        _USER32.GetCursorPos(ctypes.byref(pt))
        hmon = _USER32.MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST)
    if not hmon:
        return None
    mi = _MONITORINFO()
    mi.cbSize = ctypes.sizeof(_MONITORINFO)
    if not _USER32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        return None
    return mi.rcWork


@contextlib.contextmanager
def _active_monitor_owner_anchor(owner_hwnd: int) -> Iterator[int]:
    """Ensure ``IFileOpenDialog::Show`` receives an owner HWND already on the target monitor.

    On mixed-DPI multi-monitor Windows 11 setups (e.g. 100% + 200%), creating an unowned
    ``IFileDialog`` on Monitor 0 and later moving it to Monitor 1 triggers a cross-monitor
    ``WM_DPICHANGED`` that collapses ``DUIViewWndClassName`` to height 0. Providing an invisible
    ``WS_POPUP`` anchor on the target monitor creates the dialog directly at the target DPI.
    """
    if owner_hwnd and _USER32 is not None and _USER32.IsWindow(owner_hwnd):
        yield owner_hwnd
        return

    if _USER32 is None:
        yield 0
        return

    work = _get_target_monitor_work_rect(0)
    if work is None:
        yield 0
        return

    cx = (work.left + work.right) // 2
    cy = (work.top + work.bottom) // 2
    anchor = _USER32.CreateWindowExW(
        WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
        "STATIC",
        "",
        WS_POPUP,
        cx,
        cy,
        1,
        1,
        None,
        None,
        None,
        None,
    )
    anchor_int = int(anchor) if anchor else 0
    try:
        yield anchor_int
    finally:
        if anchor_int and _USER32.IsWindow(anchor_int):
            try:
                _USER32.DestroyWindow(anchor_int)
            except Exception:  # noqa: BLE001
                pass


def _center_hwnd_on_active_monitor(
    hwnd: int,
    *,
    topmost: bool,
    owner_hwnd: int = 0,
) -> bool:
    """Move Win32 window ``hwnd`` to the exact center of its target monitor (same-DPI safe)."""
    if _USER32 is None:
        return False
    width, height = _get_hwnd_size(hwnd)
    if width < 300 or height < 200:
        return False

    # Always stay on the dialog's own/owner monitor to never trigger cross-monitor WM_DPICHANGED.
    work = _get_target_monitor_work_rect(owner_hwnd or hwnd)
    if work is None:
        return False

    work_w = work.right - work.left
    work_h = work.bottom - work.top
    x = work.left + max(0, (work_w - width) // 2)
    y = work.top + max(0, (work_h - height) // 2)
    max_x = work.left + max(0, work_w - width)
    max_y = work.top + max(0, work_h - height)
    final_x = min(x, max_x)
    final_y = min(y, max_y)

    if topmost:
        flags = SWP_NOSIZE | SWP_NOACTIVATE
        insert_after = HWND_TOPMOST
    else:
        flags = SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE
        insert_after = None

    moved = bool(_USER32.SetWindowPos(hwnd, insert_after, final_x, final_y, 0, 0, flags))
    if moved and topmost:
        _USER32.SetForegroundWindow(hwnd)
    return moved


@contextlib.contextmanager
def center_native_win32_dialog(
    *,
    topmost: bool = False,
    owner_hwnd: int = 0,
    on_dialog_hwnd: Callable[[int], None] | None = None,
) -> Iterator[None]:
    """Install a thread-local ``WH_CBT`` hook that defers centering until DirectUI layout finishes.

    Calling ``SetWindowPos`` / ``SetForegroundWindow`` synchronously inside ``HCBT_ACTIVATE``
    can disrupt Windows 11 ``DirectUIHWND`` initial layout. Instead, we only detect the ``#32770``
    HWND in ``HCBT_ACTIVATE`` and post ``WM_APP_CENTER_DIALOG`` (+ a 1-shot timer for persisted
    ``CIDSizeMRU`` resize) on the dialog's normal message loop.
    """
    if _USER32 is None or _KERNEL32 is None or _COMCTL32 is None:
        yield
        return

    hook_handle_box: list[int] = [0]
    attached_hwnd: list[int] = [0]
    centered_size: list[tuple[int, int]] = [(0, 0)]
    cls_buf = ctypes.create_unicode_buffer(64)

    @SUBCLASSPROC
    def _center_subclass_proc(
        hwnd: int,
        u_msg: int,
        w_param: int,
        l_param: int,
        uid: int,
        _ref_data: int,
    ) -> int:
        assert _COMCTL32 is not None and _USER32 is not None
        if u_msg == WM_NCDESTROY:
            _USER32.KillTimer(hwnd, TIMER_ID_RECENTER)
            _COMCTL32.RemoveWindowSubclass(hwnd, _center_subclass_proc, uid)
            attached_hwnd[0] = 0
            return int(_COMCTL32.DefSubclassProc(hwnd, u_msg, w_param, l_param))

        if u_msg == WM_APP_CENTER_DIALOG:
            if _center_hwnd_on_active_monitor(hwnd, topmost=topmost, owner_hwnd=owner_hwnd):
                centered_size[0] = _get_hwnd_size(hwnd)
            return 0

        if u_msg == WM_TIMER and int(w_param) == TIMER_ID_RECENTER:
            _USER32.KillTimer(hwnd, TIMER_ID_RECENTER)
            cur_size = _get_hwnd_size(hwnd)
            if cur_size != centered_size[0] and _center_hwnd_on_active_monitor(
                hwnd, topmost=topmost, owner_hwnd=owner_hwnd
            ):
                centered_size[0] = cur_size
            return 0

        return int(_COMCTL32.DefSubclassProc(hwnd, u_msg, w_param, l_param))

    @HOOKPROC
    def _cbt_proc(n_code: int, w_param: int, l_param: int) -> int:
        if n_code == HCBT_ACTIVATE and not attached_hwnd[0] and w_param:
            n_chars = _USER32.GetClassNameW(w_param, cls_buf, 64)
            if n_chars > 0 and cls_buf.value == "#32770":
                hwnd_int = int(w_param)
                if _COMCTL32.SetWindowSubclass(
                    hwnd_int, _center_subclass_proc, CENTER_SUBCLASS_ID, 0
                ):
                    attached_hwnd[0] = hwnd_int
                    _USER32.PostMessageW(hwnd_int, WM_APP_CENTER_DIALOG, 0, 0)
                    _USER32.SetTimer(hwnd_int, TIMER_ID_RECENTER, 140, None)
                    if on_dialog_hwnd is not None:
                        try:
                            on_dialog_hwnd(hwnd_int)
                        except Exception as exc:  # noqa: BLE001
                            logger.debug("Dialog HWND hook callback failed: %s", exc)
        return int(_USER32.CallNextHookEx(hook_handle_box[0], n_code, w_param, l_param))

    tid = _KERNEL32.GetCurrentThreadId()
    hhook = _USER32.SetWindowsHookExW(WH_CBT, _cbt_proc, None, tid)
    hook_handle_box[0] = int(hhook) if hhook else 0
    try:
        yield
    finally:
        if hook_handle_box[0]:
            _USER32.UnhookWindowsHookEx(hook_handle_box[0])
        if attached_hwnd[0] and _USER32.IsWindow(attached_hwnd[0]):
            try:
                _USER32.KillTimer(attached_hwnd[0], TIMER_ID_RECENTER)
                _COMCTL32.RemoveWindowSubclass(
                    attached_hwnd[0], _center_subclass_proc, CENTER_SUBCLASS_ID
                )
            except Exception:  # noqa: BLE001
                pass


def pick_directory_native_win11(
    *,
    owner_hwnd: int,
    title: str,
    initial_dir: str,
    topmost: bool = False,
) -> str | None:
    """Open native Windows 11 ``IFileOpenDialog`` showing ALL files & folders with 1-click folder select.

    - Uses ``CLSID_FileOpenDialog`` (no legacy Save ``Hide Folders`` / ``Save as type:`` DirectUI pane).
    - Displays full Windows 11 File Explorer (Quick Access, Gallery, Search, New folder) and ALL files.
    - **Single-clicking a folder** and clicking **Seleccionar carpeta** immediately selects that folder
      without requiring opening it (reads ``IFileOpenDialog::GetSelectedItems`` on ``WM_COMMAND/IDOK``).
    - **Double-clicking a folder** (or pressing Enter in the file list) still navigates into it normally.
    - Clicking **Seleccionar carpeta** with nothing selected (or a file selected) picks the current folder.
    """
    if _OLE32 is None or _SHELL32 is None or _USER32 is None:
        raise RuntimeError("Native Windows 11 dialog is only available on Windows.")

    _OLE32.CoInitializeEx(None, COINIT_APARTMENTTHREADED)

    clsid = _guid(CLSID_FILE_OPEN_DIALOG)
    iid_fod = _guid(IID_IFILE_OPEN_DIALOG)
    iid_si = _guid(IID_ISHELL_ITEM)
    client_guid = _guid(FOLDER_DIALOG_CLIENT_GUID)

    dlg = ctypes.c_void_p()
    _OLE32.CoCreateInstance(
        ctypes.byref(clsid),
        None,
        CLSCTX_INPROC_SERVER,
        ctypes.byref(iid_fod),
        ctypes.byref(dlg),
    )

    captured_dir: list[str | None] = [None]
    subclassed_hwnd: list[int] = [0]

    @SUBCLASSPROC
    def _dlg_subclass_proc(
        hwnd: int,
        u_msg: int,
        w_param: int,
        l_param: int,
        uid: int,
        _ref_data: int,
    ) -> int:
        assert _COMCTL32 is not None and _USER32 is not None
        if u_msg == WM_NCDESTROY:
            _COMCTL32.RemoveWindowSubclass(hwnd, _dlg_subclass_proc, uid)
            subclassed_hwnd[0] = 0
            return int(_COMCTL32.DefSubclassProc(hwnd, u_msg, w_param, l_param))

        if u_msg == WM_COMMAND:
            ctrl_id = int(w_param) & 0xFFFF
            notify_code = (int(w_param) >> 16) & 0xFFFF
            ok_hwnd = int(_USER32.GetDlgItem(hwnd, IDOK) or 0)
            # Intercept clicks / activations on "Seleccionar carpeta" (IDOK) so:
            # - Inside a folder with nothing selected (e.g. Downloads) -> picks Downloads immediately.
            # - With a subfolder single-clicked (e.g. Books) -> picks Books without entering it.
            # Double-clicking or pressing Enter on a folder inside SHELLDLL_DefView is handled
            # by the shell view itself and still navigates into that folder normally.
            if (
                ctrl_id == IDOK
                and notify_code == BN_CLICKED
                and (ok_hwnd == 0 or int(l_param) in (0, ok_hwnd))
            ):
                try:
                    selected_items = _query_open_dialog_selected_items(dlg)
                    selected_item = _query_dialog_shell_item(dlg, 14)  # GetCurrentSelection
                    typed_name = _query_dialog_file_name(dlg)  # GetFileName
                    current_folder = _query_dialog_shell_item(dlg, 13)  # GetFolder
                    resolved = resolve_ok_button_directory(
                        selected_item_path=selected_item,
                        typed_name=typed_name,
                        current_folder_path=current_folder,
                        selected_items=selected_items,
                    )
                    if resolved:
                        captured_dir[0] = resolved
                        # IFileDialog::Close() is ignored outside IFileDialogEvents callbacks;
                        # posting WM_CLOSE closes the modal loop immediately while preserving
                        # captured_dir[0] as the authoritative selection.
                        _USER32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
                        return 0
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Single-click folder intercept fell back to default OK: %s", exc)

        return int(_COMCTL32.DefSubclassProc(hwnd, u_msg, w_param, l_param))

    def _attach_subclass(dialog_hwnd: int) -> None:
        if _COMCTL32 is None or subclassed_hwnd[0]:
            return
        if _COMCTL32.SetWindowSubclass(dialog_hwnd, _dlg_subclass_proc, OK_SUBCLASS_ID, 0):
            subclassed_hwnd[0] = dialog_hwnd

    try:
        # Isolate dialog state from any previously persisted Save dialog geometry/Hide Folders flags.
        try:
            _vtable_fn(dlg, 24, ctypes.HRESULT, ctypes.POINTER(_GUID))(
                dlg, ctypes.byref(client_guid)
            )
        except Exception:  # noqa: BLE001
            pass

        fos = wintypes.DWORD(0)
        _vtable_fn(dlg, 10, ctypes.HRESULT, ctypes.POINTER(wintypes.DWORD))(
            dlg, ctypes.byref(fos)
        )
        new_fos = compute_native_folder_dialog_options(int(fos.value))
        _vtable_fn(dlg, 9, ctypes.HRESULT, wintypes.DWORD)(dlg, new_fos)

        filter_spec = (_COMDLG_FILTERSPEC * 1)(
            _COMDLG_FILTERSPEC("Todos los archivos (*.*)", "*.*")
        )
        _vtable_fn(
            dlg, 4, ctypes.HRESULT, wintypes.UINT, ctypes.POINTER(_COMDLG_FILTERSPEC)
        )(dlg, 1, filter_spec)
        _vtable_fn(dlg, 5, ctypes.HRESULT, wintypes.UINT)(dlg, 1)

        _vtable_fn(dlg, 17, ctypes.HRESULT, wintypes.LPCWSTR)(dlg, title)
        _vtable_fn(dlg, 18, ctypes.HRESULT, wintypes.LPCWSTR)(dlg, "Seleccionar carpeta")
        _vtable_fn(dlg, 19, ctypes.HRESULT, wintypes.LPCWSTR)(dlg, "Carpeta:")

        if initial_dir and Path(initial_dir).is_dir():
            psi_start = ctypes.c_void_p()
            hr_item = _SHELL32.SHCreateItemFromParsingName(
                initial_dir,
                None,
                ctypes.byref(iid_si),
                ctypes.byref(psi_start),
            )
            if hr_item == S_OK and psi_start.value:
                try:
                    _vtable_fn(dlg, 12, ctypes.HRESULT, ctypes.c_void_p)(dlg, psi_start)
                finally:
                    _release_com(psi_start)

        with _active_monitor_owner_anchor(owner_hwnd) as effective_owner:
            with center_native_win32_dialog(
                topmost=topmost,
                owner_hwnd=effective_owner,
                on_dialog_hwnd=_attach_subclass,
            ):
                hr_show = _vtable_fn(dlg, 3, ctypes.c_long, wintypes.HWND)(
                    dlg, wintypes.HWND(effective_owner)
                )

        if captured_dir[0]:
            return captured_dir[0]

        if hr_show == HRESULT_CANCELLED or hr_show != S_OK:
            return None

        result_path = _query_dialog_shell_item(dlg, 20)  # GetResult
        folder_path = _query_dialog_shell_item(dlg, 13)  # GetFolder
        return resolve_picked_directory(result_path, fallback_folder=folder_path)
    finally:
        if subclassed_hwnd[0] and _COMCTL32 is not None and _USER32.IsWindow(subclassed_hwnd[0]):
            try:
                _COMCTL32.RemoveWindowSubclass(
                    subclassed_hwnd[0], _dlg_subclass_proc, OK_SUBCLASS_ID
                )
            except Exception:  # noqa: BLE001
                pass
        _release_com(dlg)


__all__ = [
    "CLSID_FILE_OPEN_DIALOG",
    "FOLDER_DIALOG_CLIENT_GUID",
    "FOLDER_SENTINEL_NAME",
    "FOS_CREATEPROMPT",
    "FOS_DONTADDTORECENT",
    "FOS_FILEMUSTEXIST",
    "FOS_FORCEFILESYSTEM",
    "FOS_NOVALIDATE",
    "FOS_OVERWRITEPROMPT",
    "FOS_PATHMUSTEXIST",
    "FOS_PICKFOLDERS",
    "IID_IFILE_OPEN_DIALOG",
    "center_native_win32_dialog",
    "compute_native_folder_dialog_options",
    "pick_directory_native_win11",
    "resolve_ok_button_directory",
    "resolve_picked_directory",
]
