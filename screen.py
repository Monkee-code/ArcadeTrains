"""The screen's real size, and a game's window made to fill it, for ports that only open in a window."""
from __future__ import annotations

import ctypes

GWL_STYLE, FRAME = -16, 0x00CF0000  # WS_OVERLAPPEDWINDOW: title bar, borders and buttons


def size() -> tuple:
    """The main screen's real width and height in pixels, whatever Windows' scaling."""
    u32, g32 = ctypes.windll.user32, ctypes.windll.gdi32
    u32.GetDC.restype = ctypes.c_void_p
    dc = u32.GetDC(None)
    try:
        caps = [g32.GetDeviceCaps(ctypes.c_void_p(dc), i) for i in (118, 117)]  # DESKTOPHORZRES, DESKTOPVERTRES
        return (caps[0] or 1920, caps[1] or 1080)
    finally:
        u32.ReleaseDC(None, ctypes.c_void_p(dc))


def fill(hwnd) -> bool:
    """Take a window's frame away and put it over the whole main screen; False when it fills it already."""
    u32, h = ctypes.windll.user32, ctypes.c_void_p(hwnd)
    old = u32.SetThreadDpiAwarenessContext
    old.restype, old.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
    before = old(ctypes.c_void_p(-4))  # real pixels, for this thread and these calls only
    try:
        w, hgt = size()
        r = (ctypes.c_long * 4)()
        u32.GetClientRect(h, r)
        if (r[2], r[3]) == (w, hgt):
            return False
        u32.SetWindowLongW(h, GWL_STYLE, u32.GetWindowLongW(h, GWL_STYLE) & ~FRAME)
        u32.SetWindowPos(h, None, 0, 0, w, hgt, 0x0034)  # no z order change, not activated, frame changed
        return True
    finally:
        old(before)
