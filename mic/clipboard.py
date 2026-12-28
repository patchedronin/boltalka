"""Native 64-bit-safe Windows UTF-16LE clipboard helper via ctypes."""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL

kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p

kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.restype = wintypes.BOOL

kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalFree.restype = wintypes.HGLOBAL

user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.OpenClipboard.restype = wintypes.BOOL

user32.EmptyClipboard.argtypes = []
user32.EmptyClipboard.restype = wintypes.BOOL

user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE

user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE

user32.CloseClipboard.argtypes = []
user32.CloseClipboard.restype = wintypes.BOOL


def _open_clipboard(retries: int = 10, delay_s: float = 0.02) -> None:
    for attempt in range(retries):
        if user32.OpenClipboard(None):
            return
        if attempt + 1 < retries:
            time.sleep(delay_s)
    err = ctypes.get_last_error()
    raise OSError(err, f"OpenClipboard failed after {retries} retries (err={err})")


def set_clipboard_text(text: str) -> None:
    """Copy UTF-16LE text to the Windows clipboard."""
    data = (text + "\0").encode("utf-16-le")
    _open_clipboard()
    try:
        if not user32.EmptyClipboard():
            err = ctypes.get_last_error()
            raise OSError(err, f"EmptyClipboard failed (err={err})")

        hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not hmem:
            err = ctypes.get_last_error()
            raise OSError(err, f"GlobalAlloc failed (err={err})")

        ptr = kernel32.GlobalLock(hmem)
        if not ptr:
            err = ctypes.get_last_error()
            kernel32.GlobalFree(hmem)
            raise OSError(err, f"GlobalLock failed (err={err})")

        try:
            ctypes.memmove(ptr, data, len(data))
        finally:
            kernel32.GlobalUnlock(hmem)

        # Once SetClipboardData succeeds, Windows owns hmem; only free on failure.
        if not user32.SetClipboardData(CF_UNICODETEXT, hmem):
            err = ctypes.get_last_error()
            kernel32.GlobalFree(hmem)
            raise OSError(err, f"SetClipboardData failed (err={err})")
    finally:
        user32.CloseClipboard()


def get_clipboard_text() -> str:
    """Read UTF-16LE text from the Windows clipboard, or '' if unavailable."""
    _open_clipboard()
    try:
        hmem = user32.GetClipboardData(CF_UNICODETEXT)
        if not hmem:
            return ""
        ptr = kernel32.GlobalLock(hmem)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(hmem)
    finally:
        user32.CloseClipboard()
