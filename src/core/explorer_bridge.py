"""Universal Windows file explorer bridge for reading active file selections.

Supports:
1. Native Windows File Explorer (``CabinetWClass`` / ``ExploreWClass``, Win10 & Win11 tabs)
   via COM ``Shell.Application`` without touching the clipboard.
2. Windows Desktop (``Progman`` / ``WorkerW`` hosting ``SHELLDLL_DefView``) via COM
   ``Shell.Application`` (``SWC_DESKTOP``) without touching the clipboard.
3. Voidtools Everything (1.4.x / 1.5a, 64-bit & 32-bit) via direct Win32 ``SysListView32``
   memory inspection (zero clipboard usage, language- and column-order-independent), with
   automatic safe-clipboard fallback when the Path column is hidden.
4. Any third-party Windows file explorer (Files App, Directory Opus, Total Commander,
   OneCommander, FreeCommander, XYplorer, Q-Dir, Double Commander, Multi Commander,
   Explorer++, Tablacus, 7-Zip FM, UltraSearch, Agent Ransack, WizFile, Open/Save dialogs,
   and unknown future file managers) via sequence-verified ``CF_HDROP`` clipboard capture
   with full clipboard snapshot/restore and hotkey modifier neutralization.
5. Explicit Windows UIPI / elevation mismatch detection when a file explorer (such as
   Everything with ``run_as_admin=1``) runs elevated while QuickMove Shortcuts is standard.
"""

from __future__ import annotations

import ctypes
import os
import threading
import time
from contextlib import contextmanager
from ctypes import wintypes
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Iterator

import pythoncom
import pywintypes
import win32clipboard
import win32com.client
import win32con
import win32gui
import win32process
from win32com.shell import shell as win32_shell

from src.utils.logger import get_logger

logger = get_logger("core.explorer_bridge")

# Native Windows File Explorer & shell window classes
EXPLORER_WINDOW_CLASS = "CabinetWClass"
EXPLORER_LEGACY_WINDOW_CLASS = "ExploreWClass"
NATIVE_EXPLORER_CLASSES: frozenset[str] = frozenset(
    {EXPLORER_WINDOW_CLASS, EXPLORER_LEGACY_WINDOW_CLASS}
)
ACTIVE_TAB_WINDOW_CLASS = "ShellTabWindowClass"
DESKTOP_WINDOW_CLASSES: frozenset[str] = frozenset({"Progman", "WorkerW"})
SHELL_DEFVIEW_CLASS = "SHELLDLL_DefView"
COMMON_DIALOG_CLASS = "#32770"

# ShellWindows.FindWindowSW constants for Desktop lookup
SWC_DESKTOP = 0x08
SWFO_NEEDDISPATCH = 0x01

# Voidtools Everything identifiers
EVERYTHING_CLASS_PREFIX = "EVERYTHING"
EVERYTHING_EXES: frozenset[str] = frozenset(
    {"everything.exe", "everything64.exe", "everything32.exe"}
)
EVERYTHING_LISTVIEW_CLASSES: frozenset[str] = frozenset(
    {"SysListView32", "EVERYTHING_LISTVIEW"}
)

# Known third-party Windows file managers and desktop search file explorers
KNOWN_FILE_EXPLORER_EXES: frozenset[str] = frozenset(
    {
        "everything.exe",
        "everything64.exe",
        "everything32.exe",
        "everythingtoolbar.exe",
        "files.exe",
        "dopus.exe",
        "totalcmd.exe",
        "totalcmd64.exe",
        "onecommander.exe",
        "freecommander.exe",
        "xyplorer.exe",
        "q-dir.exe",
        "q-dir_x64.exe",
        "doublecmd.exe",
        "multicommander.exe",
        "explorer++.exe",
        "te64.exe",
        "te32.exe",
        "salamand.exe",
        "uncom.exe",
        "speedcommander.exe",
        "xplorer2_64.exe",
        "xplorer2.exe",
        "xplorer2_uc.exe",
        "xplorer2_lite.exe",
        "cubicexplorer.exe",
        "filevoyager.exe",
        "nexusfile.exe",
        "justmanager.exe",
        "nomad.exe",
        "betterexplorer.exe",
        "clover.exe",
        "rx-explorer.exe",
        "rx_explorer.exe",
        "shresthafiles.exe",
        "tagspaces.exe",
        "spacedrive.exe",
        "fman.exe",
        "sigma file manager.exe",
        "7zfm.exe",
        "ultrasearch.exe",
        "agentransack.exe",
        "filelocatorpro.exe",
        "filelocatorlite.exe",
        "wizfile.exe",
        "wizfile64.exe",
        "swiftsearch.exe",
        "masterseeker.exe",
        "searchmyfiles.exe",
    }
)

KNOWN_FILE_EXPLORER_CLASSES: frozenset[str] = frozenset(
    {
        "EVERYTHING",
        "dopus.lister",
        "TTOTAL_CMD",
        "FreeCommanderXE.SingleInst.1",
        "Clover_WidgetWin_0",
        "ATL:ExplorerFrame",
        "FM",
    }
)

KNOWN_FILE_EXPLORER_CLASS_PREFIXES: tuple[str, ...] = (
    "EVERYTHING",
    "dopus.",
    "FreeCommander",
)

# Protected Windows shell chrome that must never be probed with synthetic input
IGNORED_SHELL_CLASSES: frozenset[str] = frozenset(
    {
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "NotifyIconOverflowWindow",
        "Windows.UI.Core.CoreWindow",
        "TaskListThumbnailWnd",
        "MultitaskingViewFrame",
        "Shell_InputSwitchTopLevelWindow",
    }
)

# Terminal/console window classes where sending Ctrl+C would emit SIGINT
TERMINAL_WINDOW_CLASSES: frozenset[str] = frozenset(
    {
        "ConsoleWindowClass",
        "CASCADIA_HOSTING_WINDOW_CLASS",
        "mintty",
        "VirtualConsoleClass",
        "PuTTY",
    }
)

# Non-file-explorer apps excluded from universal clipboard probing for safety
EXCLUDED_UNIVERSAL_EXES: frozenset[str] = frozenset(
    {
        # Terminals / shells (Ctrl+C sends SIGINT!)
        "cmd.exe",
        "powershell.exe",
        "pwsh.exe",
        "windowsterminal.exe",
        "wt.exe",
        "conhost.exe",
        "mintty.exe",
        "wezterm-gui.exe",
        "alacritty.exe",
        "kitty.exe",
        "hyper.exe",
        "tabby.exe",
        "cmder.exe",
        "conemu.exe",
        "conemu64.exe",
        "putty.exe",
        "mobaxterm.exe",
        # Web browsers
        "chrome.exe",
        "msedge.exe",
        "firefox.exe",
        "brave.exe",
        "opera.exe",
        "vivaldi.exe",
        "arc.exe",
        "waterfox.exe",
        "librewolf.exe",
        "tor.exe",
        # Text editors, IDEs, Office, chat & media
        "notepad.exe",
        "notepad++.exe",
        "code.exe",
        "devenv.exe",
        "winword.exe",
        "excel.exe",
        "powerpnt.exe",
        "outlook.exe",
        "discord.exe",
        "slack.exe",
        "teams.exe",
        "ms-teams.exe",
        "telegram.exe",
        "whatsapp.exe",
        "spotify.exe",
        "vlc.exe",
    }
)

TEXT_INPUT_CLASS_PREFIXES: tuple[str, ...] = (
    "Edit",
    "RichEdit",
    "RICHEDIT",
    "Scintilla",
    "TEdit",
    "TMemo",
)

# Win32 Process / Memory / ListView / Token constants
PROCESS_VM_OPERATION = 0x0008
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
MEM_COMMIT = 0x1000
MEM_RESERVE = 0x2000
MEM_RELEASE = 0x8000
PAGE_READWRITE = 0x04

TOKEN_QUERY = 0x0008
TOKEN_ELEVATION = 20

LVM_GETNEXTITEM = 0x100C
LVM_GETHEADER = 0x101F
LVM_GETSELECTEDCOUNT = 0x1032
LVM_GETITEMTEXTW = 0x1073
LVNI_SELECTED = 0x0002
LVIF_TEXT = 0x0001
HDM_GETITEMCOUNT = 0x1200

SMTO_ABORTIFHUNG = 0x0002
SEND_MESSAGE_TIMEOUT_MS = 1000

# Win32 SendInput constants
INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
MAPVK_VK_TO_VSC = 0

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_C = 0x43

# Win32 Clipboard / Global memory constants
GMEM_MOVEABLE = 0x0002
MAX_CLIPBOARD_FORMAT_BYTES = 16 * 1024 * 1024  # 16 MB safety cap per format
CLIPBOARD_OPEN_RETRIES = 10
CLIPBOARD_OPEN_RETRY_DELAY_SEC = 0.015
CLIPBOARD_WAIT_TIMEOUT_SEC = 0.35
CLIPBOARD_POLL_INTERVAL_SEC = 0.015
MODIFIER_RELEASE_WAIT_SEC = 0.14
MODIFIER_POLL_INTERVAL_SEC = 0.015

# Standard clipboard formats backed by HGLOBAL memory blocks (safe to snapshot/restore)
_SAFE_STANDARD_CLIPBOARD_FORMATS: frozenset[int] = frozenset(
    {
        win32con.CF_TEXT,
        win32con.CF_OEMTEXT,
        win32con.CF_DIB,
        win32con.CF_UNICODETEXT,
        win32con.CF_HDROP,
        win32con.CF_LOCALE,
        17,  # CF_DIBV5
    }
)

_SKIPPED_REGISTERED_FORMAT_NAMES: frozenset[str] = frozenset(
    {
        "ExcludeClipboardContentFromMonitorProcessing",
        "CanIncludeInClipboardHistory",
        "CanUploadToCloudClipboard",
        "Clipboard Viewer Ignore",
    }
)


class _LVITEMW_64(ctypes.Structure):
    """Exact 64-bit Win32 ``LVITEMW`` layout (88 bytes)."""

    _fields_ = [
        ("mask", ctypes.c_uint32),
        ("iItem", ctypes.c_int32),
        ("iSubItem", ctypes.c_int32),
        ("state", ctypes.c_uint32),
        ("stateMask", ctypes.c_uint32),
        ("_pad1", ctypes.c_uint32),
        ("pszText", ctypes.c_uint64),
        ("cchTextMax", ctypes.c_int32),
        ("iImage", ctypes.c_int32),
        ("lParam", ctypes.c_int64),
        ("iIndent", ctypes.c_int32),
        ("iGroupId", ctypes.c_int32),
        ("cColumns", ctypes.c_uint32),
        ("_pad2", ctypes.c_uint32),
        ("puColumns", ctypes.c_uint64),
        ("piColFmt", ctypes.c_uint64),
        ("iGroup", ctypes.c_int32),
        ("_pad3", ctypes.c_uint32),
    ]


class _LVITEMW_32(ctypes.Structure):
    """Exact 32-bit (WOW64) Win32 ``LVITEMW`` layout (60 bytes)."""

    _fields_ = [
        ("mask", ctypes.c_uint32),
        ("iItem", ctypes.c_int32),
        ("iSubItem", ctypes.c_int32),
        ("state", ctypes.c_uint32),
        ("stateMask", ctypes.c_uint32),
        ("pszText", ctypes.c_uint32),
        ("cchTextMax", ctypes.c_int32),
        ("iImage", ctypes.c_int32),
        ("lParam", ctypes.c_int32),
        ("iIndent", ctypes.c_int32),
        ("iGroupId", ctypes.c_int32),
        ("cColumns", ctypes.c_uint32),
        ("puColumns", ctypes.c_uint32),
        ("piColFmt", ctypes.c_uint32),
        ("iGroup", ctypes.c_int32),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("u", _INPUT_UNION),
    ]


class _GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    ]


class _TOKEN_ELEVATION(ctypes.Structure):
    _fields_ = [("TokenIsElevated", wintypes.DWORD)]


class ExplorerKind(str, Enum):
    """Classification of the active foreground window for selection extraction."""

    NATIVE_EXPLORER = "native_explorer"
    DESKTOP = "desktop"
    EVERYTHING = "everything"
    SHELL_DIALOG = "shell_dialog"
    KNOWN_THIRD_PARTY = "known_third_party"
    UNKNOWN = "unknown"
    IGNORED = "ignored"


@dataclass(slots=True)
class ForegroundWindowContext:
    """Metadata describing the current Windows foreground window."""

    hwnd: int
    class_name: str
    process_name: str
    pid: int
    thread_id: int
    title: str
    kind: ExplorerKind

    @property
    def display_app_name(self) -> str:
        """Return a clean human-readable name for notifications and error messages."""
        if self.kind is ExplorerKind.EVERYTHING:
            return "Everything"
        if self.kind is ExplorerKind.NATIVE_EXPLORER:
            return "Explorador de Windows"
        if self.kind is ExplorerKind.DESKTOP:
            return "Escritorio de Windows"
        if self.process_name:
            return Path(self.process_name).stem
        return self.title or self.class_name or "la aplicación activa"


class ExplorerBridgeError(RuntimeError):
    """Raised when reading the active file explorer selection fails."""


class ElevationMismatchError(ExplorerBridgeError):
    """Raised when the target explorer runs elevated (Admin) and QuickMove does not (UIPI)."""


@contextmanager
def _com_apartment() -> Iterator[None]:
    """Initialize and uninitialize COM safely on the current worker thread."""
    pythoncom.CoInitialize()
    try:
        yield
    finally:
        pythoncom.CoUninitialize()


def _init_win32_apis() -> tuple[ctypes.WinDLL, ctypes.WinDLL, ctypes.WinDLL]:
    """Configure ctypes Win32 function prototypes with 64-bit-safe pointer types."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE

    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE

    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL

    kernel32.IsWow64Process.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
    kernel32.IsWow64Process.restype = wintypes.BOOL

    kernel32.VirtualAllocEx.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        ctypes.c_size_t,
        wintypes.DWORD,
        wintypes.DWORD,
    ]
    kernel32.VirtualAllocEx.restype = ctypes.c_void_p

    kernel32.VirtualFreeEx.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        ctypes.c_size_t,
        wintypes.DWORD,
    ]
    kernel32.VirtualFreeEx.restype = wintypes.BOOL

    kernel32.WriteProcessMemory.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    kernel32.WriteProcessMemory.restype = wintypes.BOOL

    kernel32.ReadProcessMemory.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    kernel32.ReadProcessMemory.restype = wintypes.BOOL

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p

    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p

    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p

    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = wintypes.BOOL

    kernel32.GlobalSize.argtypes = [ctypes.c_void_p]
    kernel32.GlobalSize.restype = ctypes.c_size_t

    user32.SendMessageTimeoutW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        ctypes.c_size_t,
        ctypes.c_ssize_t,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t

    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT

    user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
    user32.MapVirtualKeyW.restype = wintypes.UINT

    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short

    user32.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(_GUITHREADINFO)]
    user32.GetGUIThreadInfo.restype = wintypes.BOOL

    user32.GetClipboardSequenceNumber.argtypes = []
    user32.GetClipboardSequenceNumber.restype = wintypes.DWORD

    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = ctypes.c_void_p

    user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p

    user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterClipboardFormatW.restype = wintypes.UINT

    advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.OpenProcessToken.restype = wintypes.BOOL

    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.GetTokenInformation.restype = wintypes.BOOL

    return kernel32, user32, advapi32


_KERNEL32, _USER32, _ADVAPI32 = _init_win32_apis()


def is_absolute_windows_path(raw: str) -> bool:
    """Return True if ``raw`` is an absolute Windows drive or UNC path."""
    cleaned = raw.strip()
    if len(cleaned) >= 3 and cleaned[0].isalpha() and cleaned[1] == ":" and cleaned[2] in ("\\", "/"):
        return True
    if cleaned.startswith("\\\\") and len(cleaned) > 4:
        return True
    return False


def normalize_directory_cell(raw: str) -> str | None:
    """Normalize a ListView directory cell (including bare drive roots like ``'C:'``)."""
    cleaned = raw.strip()
    if not cleaned:
        return None
    if len(cleaned) == 2 and cleaned[0].isalpha() and cleaned[1] == ":":
        return f"{cleaned}\\"
    if is_absolute_windows_path(cleaned):
        return cleaned
    return None


def resolve_listview_row_path(
    cells: list[str],
    hint: tuple[int, int | None] | None = None,
    exists_fn=os.path.exists,
    isdir_fn=os.path.isdir,
) -> tuple[str | None, tuple[int, int | None] | None]:
    """Reconstruct a full existing filesystem path from a ListView row's column values.

    Handles:
    - Full-path-in-one-column mode (e.g. Everything ``display_full_path_name=1``).
    - Separate Name + Path columns in any order and any UI language.
    - Bare drive roots in the Path column (e.g. ``'C:'`` + ``'Windows'`` -> ``'C:\\Windows'``).

    Args:
        cells: Column text values for a single selected ListView row.
        hint: Optional ``(primary_idx, secondary_idx)`` learned from an earlier row.
            When ``secondary_idx is None``, ``primary_idx`` holds a full absolute path.
            Otherwise ``primary_idx`` is the directory column and ``secondary_idx`` is the name.
        exists_fn: Path existence predicate (injectable for testing).
        isdir_fn: Directory existence predicate (injectable for testing).

    Returns:
        Tuple ``(resolved_path, updated_hint)`` or ``(None, hint)`` if unresolved.
    """
    cleaned_cells = [cell.strip() for cell in cells]

    # Fast path using column indices discovered on row 0
    if hint is not None:
        primary_idx, secondary_idx = hint
        if secondary_idx is None:
            if 0 <= primary_idx < len(cleaned_cells):
                candidate = cleaned_cells[primary_idx]
                if is_absolute_windows_path(candidate) and exists_fn(candidate):
                    return candidate, hint
        else:
            if 0 <= primary_idx < len(cleaned_cells) and 0 <= secondary_idx < len(cleaned_cells):
                dir_part = normalize_directory_cell(cleaned_cells[primary_idx])
                name_part = cleaned_cells[secondary_idx]
                if dir_part and name_part:
                    candidate = os.path.join(dir_part, name_part)
                    if is_absolute_windows_path(candidate) and exists_fn(candidate):
                        return candidate, hint

    # Step 1: Check for a pair of (directory column, filename column) first.
    # Checking dir+name before single-cell absolute path avoids mistakenly returning
    # the parent folder itself when both "Name" and "Path" columns exist!
    for dir_idx, raw_dir in enumerate(cleaned_cells):
        norm_dir = normalize_directory_cell(raw_dir)
        if not norm_dir or not isdir_fn(norm_dir):
            continue
        for name_idx, name_val in enumerate(cleaned_cells):
            if name_idx == dir_idx or not name_val:
                continue
            # Avoid joining another absolute path or size/date metadata when a real name matches
            if is_absolute_windows_path(name_val):
                continue
            candidate = os.path.join(norm_dir, name_val)
            if is_absolute_windows_path(candidate) and exists_fn(candidate):
                return candidate, (dir_idx, name_idx)

    # Step 2: Check for a single column holding a full absolute path (e.g. display_full_path_name=1)
    for col_idx, cell in enumerate(cleaned_cells):
        if is_absolute_windows_path(cell) and exists_fn(cell):
            return cell, (col_idx, None)

    return None, hint


def parse_clipboard_text_paths(text: str, exists_fn=os.path.exists) -> list[str]:
    """Parse newline-separated absolute paths from clipboard text strictly.

    Returns an empty list if *any* non-empty line is not an existing absolute
    Windows path, preventing ordinary copied text from being mistaken for files.
    """
    lines = [line.strip().strip('"').strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return []

    paths: list[str] = []
    for line in lines:
        if not is_absolute_windows_path(line) or not exists_fn(line):
            return []
        paths.append(line)
    return deduplicate_existing_paths(paths, exists_fn=exists_fn)


def deduplicate_existing_paths(paths: list[str], exists_fn=os.path.exists) -> list[str]:
    """Filter to existing absolute paths and deduplicate case-insensitively on Windows."""
    seen: set[str] = set()
    result: list[str] = []
    for raw in paths:
        cleaned = str(raw).strip()
        if not cleaned or not is_absolute_windows_path(cleaned):
            continue
        if not exists_fn(cleaned):
            continue
        key = os.path.normcase(os.path.normpath(cleaned))
        if key not in seen:
            seen.add(key)
            result.append(cleaned)
    return result


def classify_foreground_window(
    class_name: str,
    process_name: str,
    pid: int,
    *,
    current_pid: int | None = None,
    has_shell_defview: bool = False,
) -> ExplorerKind:
    """Classify a foreground window into a concrete extraction strategy."""
    own_pid = os.getpid() if current_pid is None else current_pid
    if pid and pid == own_pid:
        return ExplorerKind.IGNORED

    if class_name in IGNORED_SHELL_CLASSES or class_name in TERMINAL_WINDOW_CLASSES:
        return ExplorerKind.IGNORED

    proc_lower = process_name.lower().strip()

    if class_name in NATIVE_EXPLORER_CLASSES:
        return ExplorerKind.NATIVE_EXPLORER

    if class_name in DESKTOP_WINDOW_CLASSES:
        return ExplorerKind.DESKTOP if has_shell_defview else ExplorerKind.IGNORED

    if class_name.upper().startswith(EVERYTHING_CLASS_PREFIX) or proc_lower in EVERYTHING_EXES:
        return ExplorerKind.EVERYTHING

    if class_name == COMMON_DIALOG_CLASS and has_shell_defview:
        return ExplorerKind.SHELL_DIALOG

    if (
        proc_lower in KNOWN_FILE_EXPLORER_EXES
        or class_name in KNOWN_FILE_EXPLORER_CLASSES
        or any(class_name.startswith(prefix) for prefix in KNOWN_FILE_EXPLORER_CLASS_PREFIXES)
    ):
        return ExplorerKind.KNOWN_THIRD_PARTY

    if has_shell_defview:
        return ExplorerKind.SHELL_DIALOG

    if proc_lower in EXCLUDED_UNIVERSAL_EXES:
        return ExplorerKind.IGNORED

    return ExplorerKind.UNKNOWN


def _send_message_timeout(hwnd: int, msg: int, wparam: int, lparam: int) -> tuple[bool, int]:
    """Send a Win32 message with a hang-safe timeout."""
    result = ctypes.c_size_t(0)
    ok = _USER32.SendMessageTimeoutW(
        hwnd,
        msg,
        wparam,
        lparam,
        SMTO_ABORTIFHUNG,
        SEND_MESSAGE_TIMEOUT_MS,
        ctypes.byref(result),
    )
    return bool(ok), int(result.value)


def _is_current_process_elevated() -> bool:
    """Return True if the current QuickMove Shortcuts process runs elevated (Admin)."""
    token = wintypes.HANDLE()
    if not _ADVAPI32.OpenProcessToken(
        _KERNEL32.GetCurrentProcess(),
        TOKEN_QUERY,
        ctypes.byref(token),
    ):
        return False
    try:
        elevation = _TOKEN_ELEVATION()
        ret_len = wintypes.DWORD(0)
        ok = _ADVAPI32.GetTokenInformation(
            token,
            TOKEN_ELEVATION,
            ctypes.byref(elevation),
            ctypes.sizeof(elevation),
            ctypes.byref(ret_len),
        )
        return bool(ok and elevation.TokenIsElevated)
    finally:
        _KERNEL32.CloseHandle(token)


def _is_target_process_elevated_mismatch(pid: int) -> bool:
    """Detect whether ``pid`` is running at a higher integrity level than us (UIPI)."""
    if not pid or _is_current_process_elevated():
        return False

    # If PROCESS_QUERY_INFORMATION fails with ACCESS_DENIED while
    # PROCESS_QUERY_LIMITED_INFORMATION succeeds, the target is elevated (UIPI boundary).
    ctypes.set_last_error(0)
    full_handle = _KERNEL32.OpenProcess(PROCESS_QUERY_INFORMATION, False, pid)
    if full_handle:
        _KERNEL32.CloseHandle(full_handle)
        return False

    err = ctypes.get_last_error()
    if err != 5:  # ERROR_ACCESS_DENIED
        return False

    limited_handle = _KERNEL32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if limited_handle:
        _KERNEL32.CloseHandle(limited_handle)
        return True
    return False


def _get_process_executable_name(pid: int) -> str:
    """Resolve the lowercase basename of ``pid`` (works even across elevation via LIMITED query)."""
    if not pid:
        return ""
    handle = _KERNEL32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf_len = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(buf_len.value)
        if _KERNEL32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(buf_len)):
            return os.path.basename(buf.value).lower()
        return ""
    finally:
        _KERNEL32.CloseHandle(handle)


def _is_target_process_32bit(process_handle: int) -> bool:
    """Determine whether an opened target process uses 32-bit pointer sizes."""
    if ctypes.sizeof(ctypes.c_void_p) == 4:
        return True
    is_wow64 = wintypes.BOOL(False)
    if _KERNEL32.IsWow64Process(process_handle, ctypes.byref(is_wow64)):
        return bool(is_wow64.value)
    return False


def _find_child_window_by_classes(parent_hwnd: int, class_names: frozenset[str]) -> int | None:
    """Search direct and nested child windows of ``parent_hwnd`` for matching class names."""
    for cls_name in class_names:
        try:
            direct = int(win32gui.FindWindowEx(parent_hwnd, 0, cls_name, None))
            if direct:
                return direct
        except pywintypes.error:
            pass

    found: list[int] = []

    def _enum_cb(child_hwnd: int, _extra: object) -> bool:
        try:
            child_cls = win32gui.GetClassName(child_hwnd)
        except pywintypes.error:
            return True
        if child_cls in class_names:
            found.append(int(child_hwnd))
            return False
        return True

    try:
        win32gui.EnumChildWindows(parent_hwnd, _enum_cb, None)
    except pywintypes.error:
        pass

    return found[0] if found else None


def _get_focused_control_class(thread_id: int) -> str:
    """Return the Win32 class name of the focused child control in ``thread_id``."""
    if not thread_id:
        return ""
    info = _GUITHREADINFO()
    info.cbSize = ctypes.sizeof(_GUITHREADINFO)
    if not _USER32.GetGUIThreadInfo(thread_id, ctypes.byref(info)):
        return ""
    focused_hwnd = int(info.hwndFocus or 0)
    if not focused_hwnd:
        return ""
    try:
        return str(win32gui.GetClassName(focused_hwnd) or "")
    except pywintypes.error:
        return ""


def _make_key_input(vk: int, key_up: bool = False, extended: bool = False) -> _INPUT:
    """Build a Win32 ``INPUT`` keyboard event with scan code populated."""
    flags = 0
    if key_up:
        flags |= KEYEVENTF_KEYUP
    if extended:
        flags |= KEYEVENTF_EXTENDEDKEY
    scan = int(_USER32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC))
    return _INPUT(
        type=INPUT_KEYBOARD,
        u=_INPUT_UNION(
            ki=_KEYBDINPUT(
                wVk=vk,
                wScan=scan,
                dwFlags=flags,
                time=0,
                dwExtraInfo=0,
            )
        ),
    )


def _is_vk_down(vk: int) -> bool:
    """Return True if virtual key ``vk`` is currently pressed down."""
    return bool(_USER32.GetAsyncKeyState(vk) & 0x8000)


def _send_clean_ctrl_c() -> None:
    """Send ``Ctrl+C`` to the active window while neutralizing lingering hotkey modifiers.

    Presses ``VK_CONTROL`` *before* releasing any held ``Alt`` key so Windows
    does not activate the foreground window's menu bar (``SC_KEYMENU``).
    """
    # Give the user a brief window to lift Alt/Shift/Win naturally after pressing the hotkey.
    deadline = time.monotonic() + MODIFIER_RELEASE_WAIT_SEC
    interfering_vks = (
        (VK_LMENU, False),
        (VK_RMENU, True),
        (VK_LSHIFT, False),
        (VK_RSHIFT, False),
        (VK_LWIN, True),
        (VK_RWIN, True),
    )
    while time.monotonic() < deadline:
        if not any(_is_vk_down(vk) for vk, _ext in interfering_vks):
            break
        time.sleep(MODIFIER_POLL_INTERVAL_SEC)

    events: list[_INPUT] = []
    # Press Ctrl first so releasing Alt cannot activate the window menu bar.
    events.append(_make_key_input(VK_CONTROL, key_up=False))

    for vk, extended in interfering_vks:
        if _is_vk_down(vk):
            events.append(_make_key_input(vk, key_up=True, extended=extended))

    events.append(_make_key_input(VK_C, key_up=False))
    events.append(_make_key_input(VK_C, key_up=True))
    events.append(_make_key_input(VK_CONTROL, key_up=True))

    arr = (_INPUT * len(events))(*events)
    _USER32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))


@contextmanager
def _open_clipboard_with_retry() -> Iterator[bool]:
    """Open the Windows clipboard safely with retries and guaranteed close."""
    opened = False
    for _ in range(CLIPBOARD_OPEN_RETRIES):
        try:
            win32clipboard.OpenClipboard()
            opened = True
            break
        except pywintypes.error:
            time.sleep(CLIPBOARD_OPEN_RETRY_DELAY_SEC)
    try:
        yield opened
    finally:
        if opened:
            try:
                win32clipboard.CloseClipboard()
            except pywintypes.error:
                pass


def _should_snapshot_clipboard_format(fmt: int) -> bool:
    """Return True if ``fmt`` is an HGLOBAL-backed clipboard format safe to copy/restore."""
    if fmt in _SAFE_STANDARD_CLIPBOARD_FORMATS:
        return True
    if fmt >= 0xC000:
        try:
            name = win32clipboard.GetClipboardFormatName(fmt)
        except pywintypes.error:
            return False
        return name not in _SKIPPED_REGISTERED_FORMAT_NAMES
    return False


def _snapshot_clipboard() -> list[tuple[int, bytes]]:
    """Capture all safe HGLOBAL-backed formats currently on the Windows clipboard."""
    snapshot: list[tuple[int, bytes]] = []
    with _open_clipboard_with_retry() as opened:
        if not opened:
            return snapshot
        fmt = 0
        while True:
            try:
                fmt = win32clipboard.EnumClipboardFormats(fmt)
            except pywintypes.error:
                break
            if not fmt:
                break
            if not _should_snapshot_clipboard_format(fmt):
                continue

            h_data = _USER32.GetClipboardData(fmt)
            if not h_data:
                continue
            size = int(_KERNEL32.GlobalSize(h_data))
            if size <= 0 or size > MAX_CLIPBOARD_FORMAT_BYTES:
                continue
            ptr = _KERNEL32.GlobalLock(h_data)
            if not ptr:
                continue
            try:
                raw_bytes = ctypes.string_at(ptr, size)
                snapshot.append((fmt, raw_bytes))
            finally:
                _KERNEL32.GlobalUnlock(h_data)
    return snapshot


def _restore_clipboard(snapshot: list[tuple[int, bytes]]) -> None:
    """Restore a previously captured clipboard snapshot without polluting Win+V history."""
    with _open_clipboard_with_retry() as opened:
        if not opened:
            logger.debug("Could not reopen clipboard to restore snapshot.")
            return
        try:
            win32clipboard.EmptyClipboard()
        except pywintypes.error:
            return

        if not snapshot:
            return

        for fmt, raw_bytes in snapshot:
            if not raw_bytes:
                continue
            h_mem = _KERNEL32.GlobalAlloc(GMEM_MOVEABLE, len(raw_bytes))
            if not h_mem:
                continue
            ptr = _KERNEL32.GlobalLock(h_mem)
            if not ptr:
                _KERNEL32.GlobalFree(h_mem)
                continue
            try:
                ctypes.memmove(ptr, raw_bytes, len(raw_bytes))
            finally:
                _KERNEL32.GlobalUnlock(h_mem)

            if not _USER32.SetClipboardData(fmt, h_mem):
                _KERNEL32.GlobalFree(h_mem)

        # Mark restored payload so Windows Clipboard History (Win+V) does not duplicate it.
        zero_dword = (0).to_bytes(4, "little")
        for flag_name in (
            "ExcludeClipboardContentFromMonitorProcessing",
            "CanIncludeInClipboardHistory",
        ):
            flag_fmt = int(_USER32.RegisterClipboardFormatW(flag_name))
            if not flag_fmt:
                continue
            h_flag = _KERNEL32.GlobalAlloc(GMEM_MOVEABLE, len(zero_dword))
            if not h_flag:
                continue
            ptr = _KERNEL32.GlobalLock(h_flag)
            if not ptr:
                _KERNEL32.GlobalFree(h_flag)
                continue
            try:
                ctypes.memmove(ptr, zero_dword, len(zero_dword))
            finally:
                _KERNEL32.GlobalUnlock(h_flag)
            if not _USER32.SetClipboardData(flag_fmt, h_flag):
                _KERNEL32.GlobalFree(h_flag)


def _read_paths_from_clipboard(allow_text_paths: bool) -> list[str]:
    """Read file paths from the current clipboard (``CF_HDROP`` primary, text optional)."""
    with _open_clipboard_with_retry() as opened:
        if not opened:
            return []

        if win32clipboard.IsClipboardFormatAvailable(win32con.CF_HDROP):
            try:
                raw_drop = win32clipboard.GetClipboardData(win32con.CF_HDROP)
                if isinstance(raw_drop, (tuple, list)):
                    return deduplicate_existing_paths([str(p) for p in raw_drop])
            except pywintypes.error as exc:
                logger.debug("Failed reading CF_HDROP from clipboard: %s", exc)

        if allow_text_paths and win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
            try:
                raw_text = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
                if isinstance(raw_text, str):
                    return parse_clipboard_text_paths(raw_text)
            except pywintypes.error as exc:
                logger.debug("Failed reading CF_UNICODETEXT from clipboard: %s", exc)

    return []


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
        """Retrieve selected filesystem paths from the active file explorer window.

        Supports Windows File Explorer (Win10/11 tabs), Windows Desktop, Voidtools
        Everything (direct ListView + fallback), 45+ third-party file managers,
        Open/Save dialogs, and any other file explorer supporting ``CF_HDROP``.

        Args:
            allow_universal_fallback: When ``True`` (default), enables third-party
                explorers (Everything, Files, Total Commander, Directory Opus, and
                any other file manager). When ``False``, restricts file shortcuts to
                native Windows File Explorer and Desktop only.

        Returns:
            - ``None`` if the foreground window is not a file explorer (silently ignored).
            - A list of existing absolute paths (empty if the active file explorer has
              nothing selected).

        Raises:
            ExplorerBridgeError: If reading the active file explorer fails (for example,
                COM failure or UIPI elevation mismatch with an elevated Everything window).
        """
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
            return self._get_native_explorer_selection(ctx.hwnd)

        if ctx.kind is ExplorerKind.DESKTOP:
            return self._get_desktop_selection(ctx)

        if not allow_universal_fallback:
            return None

        if ctx.kind is ExplorerKind.EVERYTHING:
            return self._get_everything_selection(ctx)

        if ctx.kind in (ExplorerKind.KNOWN_THIRD_PARTY, ExplorerKind.SHELL_DIALOG):
            return self._get_third_party_selection(ctx, strict_hdrop_only=False)

        # ExplorerKind.UNKNOWN: probe safely only when focus is not in a text input,
        # accepting strictly CF_HDROP so non-explorer apps are silently ignored (None).
        focused_class = _get_focused_control_class(ctx.thread_id)
        if any(focused_class.startswith(prefix) for prefix in TEXT_INPUT_CLASS_PREFIXES):
            logger.debug(
                "Skipping unknown window (%s) because focused control is text input (%s).",
                ctx.process_name or ctx.class_name,
                focused_class,
            )
            return None

        if _is_target_process_elevated_mismatch(ctx.pid):
            # Do not show elevation error popups for random elevated non-explorer apps.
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

    def _get_native_explorer_selection(self, foreground_hwnd: int) -> list[str]:
        """Read selection from native Windows File Explorer via Shell.Application COM."""
        active_tab_hwnd = self._get_active_tab_hwnd(foreground_hwnd)

        try:
            with _com_apartment():
                shell_app = win32com.client.Dispatch("Shell.Application")
                windows = shell_app.Windows()
                target_window = self._find_matching_window(
                    windows=windows,
                    foreground_hwnd=foreground_hwnd,
                    active_tab_hwnd=active_tab_hwnd,
                )
                if target_window is None:
                    logger.warning(
                        "Foreground %s (hwnd=%s) was not found in Shell.Application; "
                        "falling back to safe clipboard extraction.",
                        EXPLORER_WINDOW_CLASS,
                        foreground_hwnd,
                    )
                    return self._extract_via_safe_clipboard(allow_text_paths=False)

                return self._extract_selected_paths(target_window)
        except pywintypes.com_error as exc:
            logger.error("COM failure reading File Explorer selection: %s", exc)
            raise ExplorerBridgeError(
                "No se pudo comunicar con el Explorador de Windows mediante COM."
            ) from exc
        except Exception as exc:  # noqa: BLE001
            logger.exception("Unexpected error querying File Explorer selection.")
            raise ExplorerBridgeError(
                f"Error inesperado al leer la selección del Explorador: {exc}"
            ) from exc

    def _get_desktop_selection(self, ctx: ForegroundWindowContext) -> list[str]:
        """Read selected Desktop items via ``ShellWindows.FindWindowSW(SWC_DESKTOP)``."""
        try:
            with _com_apartment():
                shell_app = win32com.client.Dispatch("Shell.Application")
                windows = shell_app.Windows()
                desktop_window = windows.FindWindowSW(0, None, SWC_DESKTOP, 0, SWFO_NEEDDISPATCH)
                if desktop_window is not None:
                    return self._extract_selected_paths(desktop_window)
        except Exception as exc:  # noqa: BLE001
            logger.debug("Desktop COM lookup failed, falling back to clipboard: %s", exc)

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

        # Fallback (e.g. Path column hidden or lvm=0 in Everything.ini)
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
        """Read selected rows directly from Everything's ``SysListView32`` via Win32 IPC.

        Returns:
            - ``[]`` if Everything's ListView reports 0 selected items.
            - Non-empty ``list[str]`` of resolved existing paths if successful.
            - ``None`` if ListView inspection is unavailable or lacks path columns (caller
              should fall back to safe clipboard extraction).
        """
        lv_hwnd = _find_child_window_by_classes(ctx.hwnd, EVERYTHING_LISTVIEW_CLASSES)
        if not lv_hwnd:
            return None

        ok_count, raw_selected = _send_message_timeout(lv_hwnd, LVM_GETSELECTEDCOUNT, 0, 0)
        if not ok_count:
            return None
        selected_count = ctypes.c_int32(raw_selected & 0xFFFFFFFF).value
        if selected_count <= 0:
            return []

        ok_hdr, header_hwnd = _send_message_timeout(lv_hwnd, LVM_GETHEADER, 0, 0)
        col_count = 2
        if ok_hdr and header_hwnd:
            ok_cols, raw_cols = _send_message_timeout(header_hwnd, HDM_GETITEMCOUNT, 0, 0)
            signed_cols = ctypes.c_int32(raw_cols & 0xFFFFFFFF).value
            if ok_cols and signed_cols > 0:
                col_count = min(signed_cols, 8)

        access = PROCESS_VM_OPERATION | PROCESS_VM_READ | PROCESS_VM_WRITE | PROCESS_QUERY_INFORMATION
        h_proc = _KERNEL32.OpenProcess(access, False, ctx.pid)
        if not h_proc:
            if _is_target_process_elevated_mismatch(ctx.pid):
                raise self._build_elevation_error(ctx)
            logger.debug("OpenProcess failed for Everything pid=%d (err=%d).", ctx.pid, ctypes.get_last_error())
            return None

        remote_buf = None
        try:
            is_32bit = _is_target_process_32bit(h_proc)
            lvitem_cls = _LVITEMW_32 if is_32bit else _LVITEMW_64
            text_offset = 128
            max_chars = 4096
            total_size = text_offset + (max_chars * 2)

            remote_buf = _KERNEL32.VirtualAllocEx(
                h_proc,
                None,
                total_size,
                MEM_COMMIT | MEM_RESERVE,
                PAGE_READWRITE,
            )
            if not remote_buf:
                return None

            remote_text_addr = int(remote_buf) + text_offset
            paths: list[str] = []
            col_hint: tuple[int, int | None] | None = None
            item_idx = -1

            # Safety guard against unexpected infinite loops from virtual list views
            max_items = min(int(selected_count) + 16, 10_000)
            for _ in range(max_items):
                ok_next, next_idx = _send_message_timeout(
                    lv_hwnd,
                    LVM_GETNEXTITEM,
                    ctypes.c_size_t(item_idx).value,
                    LVNI_SELECTED,
                )
                if not ok_next:
                    break
                # Convert unsigned LRESULT to signed 32-bit index (-1 signals end)
                signed_idx = ctypes.c_int32(next_idx & 0xFFFFFFFF).value
                if signed_idx < 0 or signed_idx == item_idx:
                    break
                item_idx = signed_idx

                row_cells: list[str] = [""] * col_count
                if col_hint is not None:
                    # Fast path: only read the 1 or 2 columns needed for path reconstruction
                    cols_to_read = (
                        [col_hint[0]]
                        if col_hint[1] is None
                        else [col_hint[0], col_hint[1]]
                    )
                else:
                    cols_to_read = list(range(col_count))

                for sub_idx in cols_to_read:
                    if 0 <= sub_idx < col_count:
                        row_cells[sub_idx] = self._read_remote_listview_cell(
                            h_proc=h_proc,
                            lv_hwnd=lv_hwnd,
                            lvitem_cls=lvitem_cls,
                            remote_buf=int(remote_buf),
                            remote_text_addr=remote_text_addr,
                            max_chars=max_chars,
                            item_idx=item_idx,
                            subitem_idx=sub_idx,
                        )

                resolved, col_hint = resolve_listview_row_path(row_cells, hint=col_hint)
                if resolved is None and col_hint is not None:
                    # Row didn't match cached columns; read remaining columns for this row once
                    for sub_idx in range(col_count):
                        if sub_idx not in cols_to_read:
                            row_cells[sub_idx] = self._read_remote_listview_cell(
                                h_proc=h_proc,
                                lv_hwnd=lv_hwnd,
                                lvitem_cls=lvitem_cls,
                                remote_buf=int(remote_buf),
                                remote_text_addr=remote_text_addr,
                                max_chars=max_chars,
                                item_idx=item_idx,
                                subitem_idx=sub_idx,
                            )
                    resolved, col_hint = resolve_listview_row_path(row_cells, hint=None)

                if resolved is not None:
                    paths.append(resolved)

            if not paths:
                # Items were selected, but columns didn't contain full paths (e.g. Path hidden)
                return None

            return deduplicate_existing_paths(paths)
        finally:
            if remote_buf:
                _KERNEL32.VirtualFreeEx(h_proc, remote_buf, 0, MEM_RELEASE)
            _KERNEL32.CloseHandle(h_proc)

    @staticmethod
    def _read_remote_listview_cell(
        *,
        h_proc: int,
        lv_hwnd: int,
        lvitem_cls: type[_LVITEMW_64] | type[_LVITEMW_32],
        remote_buf: int,
        remote_text_addr: int,
        max_chars: int,
        item_idx: int,
        subitem_idx: int,
    ) -> str:
        """Read a single Unicode text cell from a remote ``SysListView32`` control."""
        lvitem = lvitem_cls()
        lvitem.mask = LVIF_TEXT
        lvitem.iItem = item_idx
        lvitem.iSubItem = subitem_idx
        lvitem.pszText = remote_text_addr
        lvitem.cchTextMax = max_chars

        written = ctypes.c_size_t(0)
        if not _KERNEL32.WriteProcessMemory(
            h_proc,
            ctypes.c_void_p(remote_buf),
            ctypes.byref(lvitem),
            ctypes.sizeof(lvitem),
            ctypes.byref(written),
        ):
            return ""

        # Zero the first UTF-16 code unit so stale text is never returned
        zero_wchar = ctypes.c_uint16(0)
        _KERNEL32.WriteProcessMemory(
            h_proc,
            ctypes.c_void_p(remote_text_addr),
            ctypes.byref(zero_wchar),
            2,
            ctypes.byref(written),
        )

        ok_msg, raw_chars = _send_message_timeout(
            lv_hwnd,
            LVM_GETITEMTEXTW,
            item_idx,
            remote_buf,
        )
        char_count = ctypes.c_int32(raw_chars & 0xFFFFFFFF).value
        if not ok_msg or char_count <= 0:
            return ""

        read_chars = min(char_count + 1, max_chars)
        local_buf = ctypes.create_string_buffer(read_chars * 2)
        bytes_read = ctypes.c_size_t(0)
        if not _KERNEL32.ReadProcessMemory(
            h_proc,
            ctypes.c_void_p(remote_text_addr),
            local_buf,
            read_chars * 2,
            ctypes.byref(bytes_read),
        ):
            return ""

        decoded = local_buf.raw[: bytes_read.value].decode("utf-16-le", errors="ignore")
        return decoded.split("\x00", 1)[0].strip()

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

                # Allow a tiny settle time for multi-format clipboard writes to finish.
                time.sleep(0.015)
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
    def _get_active_tab_hwnd(foreground_hwnd: int) -> int | None:
        """Locate the active ``ShellTabWindowClass`` child handle on Windows 11."""
        try:
            tab_hwnd = int(
                win32gui.FindWindowEx(foreground_hwnd, 0, ACTIVE_TAB_WINDOW_CLASS, None)
            )
            return tab_hwnd if tab_hwnd else None
        except pywintypes.error:
            return None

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
