"""User-scoped autostart, single instance and native global hotkey."""
import ctypes as ct
from ctypes import wintypes as wt
import logging
import queue
import subprocess
import sys
import threading
import winreg
from pathlib import Path

from .core import parse_hotkey

user32 = ct.WinDLL("user32", use_last_error=True)
kernel32 = ct.WinDLL("kernel32", use_last_error=True)
kernel32.CreateMutexW.argtypes = [ct.c_void_p, wt.BOOL, wt.LPCWSTR]
kernel32.CreateMutexW.restype = wt.HANDLE
kernel32.CreateEventW.argtypes = [ct.c_void_p, wt.BOOL, wt.BOOL, wt.LPCWSTR]
kernel32.CreateEventW.restype = wt.HANDLE
kernel32.SetEvent.argtypes = [wt.HANDLE]
kernel32.SetEvent.restype = wt.BOOL
kernel32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
kernel32.WaitForSingleObject.restype = wt.DWORD
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.CloseHandle.restype = wt.BOOL
user32.RegisterHotKey.argtypes = [wt.HWND, ct.c_int, wt.UINT, wt.UINT]
user32.RegisterHotKey.restype = wt.BOOL
user32.UnregisterHotKey.argtypes = [wt.HWND, ct.c_int]
user32.UnregisterHotKey.restype = wt.BOOL
user32.PeekMessageW.argtypes = [ct.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
user32.PeekMessageW.restype = wt.BOOL

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "VoiceSwitcher"


class Instance:
    def __init__(self):
        self.mutex = kernel32.CreateMutexW(None, False, r"Local\VoiceSwitcher.Singleton.v1")
        duplicate = ct.get_last_error() == 183
        if not self.mutex:
            raise ct.WinError(ct.get_last_error())
        self.event = kernel32.CreateEventW(None, False, False, r"Local\VoiceSwitcher.Show.v1")
        if not self.event:
            kernel32.CloseHandle(self.mutex)
            raise ct.WinError(ct.get_last_error())
        self.primary = not duplicate
        if duplicate:
            kernel32.SetEvent(self.event)

    def requested(self):
        return kernel32.WaitForSingleObject(self.event, 0) == 0

    def close(self):
        kernel32.CloseHandle(self.event)
        kernel32.CloseHandle(self.mutex)


def startup_command() -> str:
    exe = Path(sys.executable).resolve()
    if getattr(sys, "frozen", False):
        args = [str(exe), "--background"]
    else:
        pythonw = exe.with_name("pythonw.exe")
        launcher = Path(__file__).resolve().parent.parent / "main.py"
        args = [str(pythonw if pythonw.exists() else exe), str(launcher), "--background"]
    return subprocess.list2cmdline(args)


def autostart_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, RUN_NAME)[0] == startup_command()
    except FileNotFoundError:
        return False


def set_autostart(enabled: bool):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if enabled:
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, startup_command())
        else:
            try:
                winreg.DeleteValue(key, RUN_NAME)
            except FileNotFoundError:
                pass


class Hotkey:
    """RegisterHotKey in a dedicated thread; only dispatch UI via a queue."""
    def __init__(self, events):
        self.events = events
        self.commands = queue.Queue()
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def change(self, shortcut):
        modifiers, key = parse_hotkey(shortcut)
        response = queue.Queue(maxsize=1)
        self.commands.put((modifiers, key, response))
        error = response.get(timeout=3)
        if error:
            raise RuntimeError(error)

    def _run(self):
        current = None
        msg = wt.MSG()
        try:
            while not self.stop_event.is_set():
                try:
                    mods, key, result = self.commands.get_nowait()
                except queue.Empty:
                    pass
                else:
                    if current and current[1:] == (mods, key):
                        result.put(None)
                    else:
                        next_id = 2 if current and current[0] == 1 else 1
                        if user32.RegisterHotKey(None, next_id, mods, key):
                            if current:
                                user32.UnregisterHotKey(None, current[0])
                            current = (next_id, mods, key)
                            result.put(None)
                        else:
                            result.put("快捷键注册失败，可能被其他软件占用。原快捷键未更改。")
                while user32.PeekMessageW(ct.byref(msg), None, 0x312, 0x312, 1):
                    if current and msg.wParam == current[0]:
                        self.events.put(("show", None))
                self.stop_event.wait(0.06)
        except Exception:
            logging.exception("Hotkey worker failed")
        finally:
            if current:
                user32.UnregisterHotKey(None, current[0])

    def close(self):
        self.stop_event.set()
        self.thread.join(timeout=2)


# Borderless Tk popup: resolve the wrapper HWND rather than the Tk child HWND.
user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
user32.GetAncestor.restype = wt.HWND
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wt.HWND
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.SetForegroundWindow.restype = wt.BOOL
user32.GetCursorPos.argtypes = [ct.POINTER(wt.POINT)]
user32.GetCursorPos.restype = wt.BOOL
user32.MonitorFromPoint.argtypes = [wt.POINT, wt.DWORD]
user32.MonitorFromPoint.restype = wt.HANDLE
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ct.c_int, ct.c_int,
                               ct.c_int, ct.c_int, wt.UINT]
user32.SetWindowPos.restype = wt.BOOL


class MonitorInfo(ct.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT),
                ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


user32.GetMonitorInfoW.argtypes = [wt.HANDLE, ct.POINTER(MonitorInfo)]
user32.GetMonitorInfoW.restype = wt.BOOL


def root_handle(widget):
    hwnd = widget.winfo_id()
    return user32.GetAncestor(hwnd, 2) or hwnd


def popup_active(widget):
    foreground = user32.GetForegroundWindow()
    return not foreground or foreground == root_handle(widget)


def position_popup(widget):
    cursor = wt.POINT()
    if not user32.GetCursorPos(ct.byref(cursor)):
        return
    monitor = user32.MonitorFromPoint(cursor, 2)
    info = MonitorInfo()
    info.cbSize = ct.sizeof(info)
    if not monitor or not user32.GetMonitorInfoW(monitor, ct.byref(info)):
        return
    work = info.rcWork
    width, height = widget.winfo_width(), widget.winfo_height()
    x = max(work.left + 6, min(cursor.x + 8, work.right - width - 6))
    y = max(work.top + 6, min(cursor.y + 8, work.bottom - height - 6))
    user32.SetWindowPos(root_handle(widget), wt.HWND(-1), x, y, 0, 0, 0x0011)


def activate_popup(widget):
    user32.SetForegroundWindow(root_handle(widget))
    widget.focus_force()
