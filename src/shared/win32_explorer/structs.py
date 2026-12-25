"""Win32 ctypes ABI structures and constants for the universal Explorer bridge."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

import win32con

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

TERMINAL_WINDOW_CLASSES: frozenset[str] = frozenset(
    {
        "ConsoleWindowClass",
        "CASCADIA_HOSTING_WINDOW_CLASS",
        "mintty",
        "VirtualConsoleClass",
        "PuTTY",
    }
)

EXCLUDED_UNIVERSAL_EXES: frozenset[str] = frozenset(
    {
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
MAX_CLIPBOARD_FORMAT_BYTES = 16 * 1024 * 1024
CLIPBOARD_OPEN_RETRIES = 12
CLIPBOARD_OPEN_RETRY_DELAY_SEC = 0.005
CLIPBOARD_WAIT_TIMEOUT_SEC = 0.35
CLIPBOARD_POLL_INTERVAL_SEC = 0.004
MODIFIER_RELEASE_WAIT_SEC = 0.14
MODIFIER_POLL_INTERVAL_SEC = 0.004

SAFE_STANDARD_CLIPBOARD_FORMATS: frozenset[int] = frozenset(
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

SKIPPED_REGISTERED_FORMAT_NAMES: frozenset[str] = frozenset(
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
    """Raised when the target explorer runs elevated (Admin) and QuickShortcut does not (UIPI)."""
