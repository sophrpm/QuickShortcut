"""Native Windows 11 File Explorer dialogs (IFileSaveDialog) with all-files visibility and screen centering."""

from __future__ import annotations

import contextlib
import ctypes
import os
from ctypes import wintypes
from pathlib import Path
from typing import Iterator

from src.utils.logger import get_logger

logger = get_logger("ui.components.native_file_dialog")

# --- COM CLSIDs / IIDs ---
CLSID_FILE_SAVE_DIALOG = "{C0B4E2F3-BA21-4773-8DBA-335EC946EB8B}"
IID_IFILE_SAVE_DIALOG = "{84BCCD23-5FDE-4CDB-AEA4-AF64B83D78AB}"
IID_ISHELL_ITEM = "{43826D1E-E718-42EE-BC55-A1E261C37BFE}"

# --- FILEOPENDIALOGOPTIONS (FOS_*) ---
FOS_OVERWRITEPROMPT = 0x00000002
FOS_PICKFOLDERS = 0x00000020
FOS_FORCEFILESYSTEM = 0x00000040
FOS_NOVALIDATE = 0x00000100
FOS_PATHMUSTEXIST = 0x00000800
FOS_CREATEPROMPT = 0x00002000
FOS_DONTADDTORECENT = 0x02000000

# --- IShellItem::GetDisplayName ---
SIGDN_FILESYSPATH = 0x80058000

# --- HRESULT constants ---
S_OK = 0
COINIT_APARTMENTTHREADED = 0x2
CLSCTX_INPROC_SERVER = 0x1
HRESULT_CANCELLED = -2147023673  # 0x800704C7 (ERROR_CANCELLED)

# --- Win32 CBT hook & window positioning ---
WH_CBT = 5
HCBT_ACTIVATE = 5
MONITOR_DEFAULTTONEAREST = 2
HWND_TOPMOST = ctypes.c_void_p(-1)
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010

FOLDER_SENTINEL_NAME = "Seleccionar esta carpeta"

LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, WPARAM, LPARAM)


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
]:
    if os.name != "nt":
        return None, None, None, None

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    ole32 = ctypes.OleDLL("ole32")
    shell32 = ctypes.OleDLL("shell32")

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

    return user32, kernel32, ole32, shell32


_USER32, _KERNEL32, _OLE32, _SHELL32 = _bind_win32()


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


def compute_native_folder_dialog_options(current_flags: int) -> int:
    """Compute Windows 11 ``IFileSaveDialog`` flags that show ALL files without overwrite prompts."""
    enabled = (
        FOS_NOVALIDATE | FOS_PATHMUSTEXIST | FOS_DONTADDTORECENT | FOS_FORCEFILESYSTEM
    )
    disabled = FOS_OVERWRITEPROMPT | FOS_PICKFOLDERS | FOS_CREATEPROMPT
    return (current_flags | enabled) & ~disabled


def resolve_picked_directory(result_path: str | None, fallback_folder: str | None = None) -> str | None:
    """Normalize a native ``IFileSaveDialog`` selection into its target directory path."""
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


def _center_hwnd_on_active_monitor(hwnd: int, *, topmost: bool) -> bool:
    """Move Win32 window ``hwnd`` to the exact center of the monitor under the cursor."""
    if _USER32 is None:
        return False
    rect = wintypes.RECT()
    if not _USER32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return False
    width = rect.right - rect.left
    height = rect.bottom - rect.top
    if width < 300 or height < 200:
        return False

    pt = wintypes.POINT()
    _USER32.GetCursorPos(ctypes.byref(pt))
    hmon = _USER32.MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST)
    if not hmon:
        return False

    mi = _MONITORINFO()
    mi.cbSize = ctypes.sizeof(_MONITORINFO)
    if not _USER32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        return False

    work = mi.rcWork
    work_w = work.right - work.left
    work_h = work.bottom - work.top
    x = work.left + max(0, (work_w - width) // 2)
    y = work.top + max(0, (work_h - height) // 2)
    max_x = work.left + max(0, work_w - width)
    max_y = work.top + max(0, work_h - height)
    final_x = min(x, max_x)
    final_y = min(y, max_y)

    if topmost:
        flags = SWP_NOSIZE
        insert_after = HWND_TOPMOST
    else:
        flags = SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE
        insert_after = None

    moved = bool(_USER32.SetWindowPos(hwnd, insert_after, final_x, final_y, 0, 0, flags))
    if moved and topmost:
        _USER32.SetForegroundWindow(hwnd)
    return moved


@contextlib.contextmanager
def center_native_win32_dialog(*, topmost: bool = False) -> Iterator[None]:
    """Install a thread-local ``WH_CBT`` hook to center the next native Windows File Explorer dialog."""
    if _USER32 is None or _KERNEL32 is None:
        yield
        return

    hook_handle_box: list[int] = [0]
    centered_flag: list[bool] = [False]
    cls_buf = ctypes.create_unicode_buffer(64)

    @HOOKPROC
    def _cbt_proc(n_code: int, w_param: int, l_param: int) -> int:
        if n_code == HCBT_ACTIVATE and not centered_flag[0] and w_param:
            n_chars = _USER32.GetClassNameW(w_param, cls_buf, 64)
            if n_chars > 0 and cls_buf.value == "#32770":
                if _center_hwnd_on_active_monitor(int(w_param), topmost=topmost):
                    centered_flag[0] = True
        return int(_USER32.CallNextHookEx(hook_handle_box[0], n_code, w_param, l_param))

    tid = _KERNEL32.GetCurrentThreadId()
    hhook = _USER32.SetWindowsHookExW(WH_CBT, _cbt_proc, None, tid)
    hook_handle_box[0] = int(hhook) if hhook else 0
    try:
        yield
    finally:
        if hook_handle_box[0]:
            _USER32.UnhookWindowsHookEx(hook_handle_box[0])


def pick_directory_native_win11(
    *,
    owner_hwnd: int,
    title: str,
    initial_dir: str,
    topmost: bool = False,
) -> str | None:
    """Open the native Windows 11 File Explorer dialog showing ALL files & folders to pick a directory.

    Uses ``CLSID_FileSaveDialog`` without ``FOS_PICKFOLDERS`` or ``FOS_OVERWRITEPROMPT``,
    labeled with ``Seleccionar carpeta``, so the user sees the full native Windows 11 Explorer
    (Quick Access, Gallery, pinned folders, Search, and all files inside each folder) centered
    on the active screen.
    """
    if _OLE32 is None or _SHELL32 is None:
        raise RuntimeError("Native Windows 11 dialog is only available on Windows.")

    _OLE32.CoInitializeEx(None, COINIT_APARTMENTTHREADED)

    clsid = _guid(CLSID_FILE_SAVE_DIALOG)
    iid_fsd = _guid(IID_IFILE_SAVE_DIALOG)
    iid_si = _guid(IID_ISHELL_ITEM)

    dlg = ctypes.c_void_p()
    _OLE32.CoCreateInstance(
        ctypes.byref(clsid),
        None,
        CLSCTX_INPROC_SERVER,
        ctypes.byref(iid_fsd),
        ctypes.byref(dlg),
    )

    try:
        # Configure flags: show all files + folders, no overwrite prompt, no pick-folders filter
        fos = wintypes.DWORD(0)
        _vtable_fn(dlg, 10, ctypes.HRESULT, ctypes.POINTER(wintypes.DWORD))(
            dlg, ctypes.byref(fos)
        )
        new_fos = compute_native_folder_dialog_options(int(fos.value))
        _vtable_fn(dlg, 9, ctypes.HRESULT, wintypes.DWORD)(dlg, new_fos)

        # Show ALL files (*.*) alongside folders
        filter_spec = (_COMDLG_FILTERSPEC * 1)(
            _COMDLG_FILTERSPEC("Todos los archivos (*.*)", "*.*")
        )
        _vtable_fn(
            dlg, 4, ctypes.HRESULT, wintypes.UINT, ctypes.POINTER(_COMDLG_FILTERSPEC)
        )(dlg, 1, filter_spec)
        _vtable_fn(dlg, 5, ctypes.HRESULT, wintypes.UINT)(dlg, 1)

        # Spanish labels & sentinel filename so clicking "Seleccionar carpeta" works immediately
        _vtable_fn(dlg, 17, ctypes.HRESULT, wintypes.LPCWSTR)(dlg, title)
        _vtable_fn(dlg, 18, ctypes.HRESULT, wintypes.LPCWSTR)(dlg, "Seleccionar carpeta")
        _vtable_fn(dlg, 19, ctypes.HRESULT, wintypes.LPCWSTR)(dlg, "Carpeta:")
        _vtable_fn(dlg, 15, ctypes.HRESULT, wintypes.LPCWSTR)(dlg, FOLDER_SENTINEL_NAME)

        # Set starting folder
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

        # Display native Windows 11 dialog centered on the active monitor
        with center_native_win32_dialog(topmost=topmost):
            hr_show = _vtable_fn(dlg, 3, ctypes.c_long, wintypes.HWND)(
                dlg, wintypes.HWND(owner_hwnd)
            )

        if hr_show == HRESULT_CANCELLED or hr_show != S_OK:
            return None

        result_path: str | None = None
        psi_result = ctypes.c_void_p()
        if (
            _vtable_fn(dlg, 20, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))(
                dlg, ctypes.byref(psi_result)
            )
            == S_OK
            and psi_result.value
        ):
            try:
                result_path = _shell_item_to_path(psi_result)
            finally:
                _release_com(psi_result)

        folder_path: str | None = None
        psi_folder = ctypes.c_void_p()
        if (
            _vtable_fn(dlg, 13, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))(
                dlg, ctypes.byref(psi_folder)
            )
            == S_OK
            and psi_folder.value
        ):
            try:
                folder_path = _shell_item_to_path(psi_folder)
            finally:
                _release_com(psi_folder)

        return resolve_picked_directory(result_path, fallback_folder=folder_path)
    finally:
        _release_com(dlg)


__all__ = [
    "FOLDER_SENTINEL_NAME",
    "FOS_CREATEPROMPT",
    "FOS_DONTADDTORECENT",
    "FOS_FORCEFILESYSTEM",
    "FOS_NOVALIDATE",
    "FOS_OVERWRITEPROMPT",
    "FOS_PATHMUSTEXIST",
    "FOS_PICKFOLDERS",
    "center_native_win32_dialog",
    "compute_native_folder_dialog_options",
    "pick_directory_native_win11",
    "resolve_picked_directory",
]
