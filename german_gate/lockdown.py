"""Windows-only lock helpers: keyboard hook, Task Manager toggle, focus keeping, single instance.

What this can and cannot block:
  * Blocked: Win key (and all Win+X shortcuts), Alt+Tab, Alt+Esc, Alt+F4, Ctrl+Esc, Ctrl+Shift+Esc,
    Task Manager (via the per-user DisableTaskMgr policy while the gate is open).
  * Not blockable by any normal app: Ctrl+Alt+Del. From that screen you can still lock, switch user,
    sign out or shut down - none of those get you to the desktop without coming back to the gate.
"""
from __future__ import annotations

import ctypes
import logging
import threading
import winreg
from ctypes import wintypes

from .config import DATA_DIR

log = logging.getLogger(__name__)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WH_KEYBOARD_LL = 13
WM_KEYDOWN, WM_SYSKEYDOWN, WM_QUIT = 0x0100, 0x0104, 0x0012
LLKHF_ALTDOWN = 0x20
VK_TAB, VK_ESCAPE, VK_F4, VK_LWIN, VK_RWIN, VK_CONTROL, VK_SPACE = 0x09, 0x1B, 0x73, 0x5B, 0x5C, 0x11, 0x20
LRESULT = ctypes.c_ssize_t


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.GetAsyncKeyState.restype = ctypes.c_short
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]


class KeyboardBlocker:
    def __init__(self):
        self._thread: threading.Thread | None = None
        self._tid = 0
        self._proc = HOOKPROC(self._callback)  # keep a reference so it isn't garbage-collected

    def _callback(self, n_code, w_param, l_param):
        if n_code == 0 and w_param in (WM_KEYDOWN, WM_SYSKEYDOWN, 0x0101, 0x0105):
            kb = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            vk, alt = kb.vkCode, bool(kb.flags & LLKHF_ALTDOWN)
            ctrl = bool(user32.GetAsyncKeyState(VK_CONTROL) & 0x8000)
            if (
                vk in (VK_LWIN, VK_RWIN)
                or (alt and vk in (VK_TAB, VK_ESCAPE, VK_F4, VK_SPACE))
                or (ctrl and vk == VK_ESCAPE)
            ):
                return 1
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    def _run(self):
        self._tid = kernel32.GetCurrentThreadId()
        hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc, kernel32.GetModuleHandleW(None), 0)
        if not hook:
            log.error("SetWindowsHookExW failed: %s", ctypes.get_last_error())
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass
        user32.UnhookWindowsHookEx(hook)

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        if self._tid:
            user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)


# ---- Task Manager policy -------------------------------------------------------------------------
_POLICY_KEY = r"Software\Microsoft\Windows\CurrentVersion\Policies\System"
_MARKER = DATA_DIR / "taskmgr_disabled_by_gate"


_RW = winreg.KEY_READ | winreg.KEY_SET_VALUE


def task_manager_lock_available() -> bool:
    """True once setup has granted this user write access to the policy key (one-time UAC step)."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _POLICY_KEY, 0, _RW):
            return True
    except OSError:
        return False


def disable_task_manager():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _POLICY_KEY, 0, _RW) as k:
            try:
                existing, _ = winreg.QueryValueEx(k, "DisableTaskMgr")
            except FileNotFoundError:
                existing = None
            if existing == 1 and not _MARKER.exists():
                return  # someone else disabled it on purpose; leave it alone
            _MARKER.write_text("" if existing is None else str(existing))
            winreg.SetValueEx(k, "DisableTaskMgr", 0, winreg.REG_DWORD, 1)
    except OSError:
        log.warning("Task Manager lock unavailable (run setup_gate.py and accept the admin prompt)")


def restore_task_manager():
    """Undo disable_task_manager. Safe to call any time (also on startup after a crash)."""
    if not _MARKER.exists():
        return
    previous = _MARKER.read_text().strip()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _POLICY_KEY, 0, _RW) as k:
            if previous:
                winreg.SetValueEx(k, "DisableTaskMgr", 0, winreg.REG_DWORD, int(previous))
            else:
                try:
                    winreg.DeleteValue(k, "DisableTaskMgr")
                except FileNotFoundError:
                    pass
    except OSError:
        log.exception("Could not restore Task Manager")
    _MARKER.unlink(missing_ok=True)


# ---- Window helpers ------------------------------------------------------------------------------
def set_dpi_aware():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def virtual_screen() -> tuple[int, int, int, int]:
    """(x, y, w, h) covering all monitors."""
    return tuple(user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))  # type: ignore[return-value]


def primary_size() -> tuple[int, int]:
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    """(x, y, w, h) of a window as Windows really has it (it may have moved it after a display change)."""
    rc = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rc))
    return rc.left, rc.top, rc.right - rc.left, rc.bottom - rc.top


HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOMOVE, SWP_NOSIZE, SWP_SHOWWINDOW = 0x2, 0x1, 0x40


def force_foreground(hwnd: int):
    """Keep our window above everything, including apps that pop up at login."""
    user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
    if user32.GetForegroundWindow() != hwnd:
        # Windows only lets the process that received the last input steal focus; a synthetic
        # Alt tap satisfies that rule. Alt alone is harmless (and Alt+Tab is blocked anyway).
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
        user32.SetForegroundWindow(hwnd)


_mutex = None


def acquire_single_instance() -> bool:
    global _mutex
    _mutex = kernel32.CreateMutexW(None, False, "Local\\GermanGateSingleInstance")
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS
