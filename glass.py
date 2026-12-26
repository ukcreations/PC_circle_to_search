from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import sys

from PySide6.QtWidgets import QWidget


# Windows DWM constants
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWA_SYSTEMBACKDROP_TYPE = 38

DWMWCP_ROUND = 2
DWMSBT_MAINWINDOW = 2       # Mica
DWMSBT_TRANSIENTWINDOW = 3  # Acrylic

WCA_ACCENT_POLICY = 19
ACCENT_ENABLE_BLURBEHIND = 3
ACCENT_ENABLE_ACRYLICBLURBEHIND = 4


class _MARGINS(ctypes.Structure):
    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]


class _ACCENT_POLICY(ctypes.Structure):
    _fields_ = [
        ("AccentState", ctypes.c_int),
        ("AccentFlags", ctypes.c_int),
        ("GradientColor", ctypes.c_uint32),
        ("AnimationId", ctypes.c_int),
    ]


class _WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
    _fields_ = [
        ("Attribute", ctypes.c_int),
        ("Data", ctypes.POINTER(_ACCENT_POLICY)),
        ("SizeOfData", ctypes.c_size_t),
    ]


def apply_frosted_glass(
    widget: QWidget,
    backdrop: str = "acrylic",
    tint_aabbggrr: int = 0x8C08080A,
    border_hex: str = "#38383D",
) -> bool:
    """Apply real translucent frosted acrylic blur behind a frameless Qt widget on Windows 10/11.

    Uses DWM native rounded corners + dark chrome + SetWindowCompositionAttribute
    ACCENT_ENABLE_ACRYLICBLURBEHIND (which reliably blurs Qt WA_TranslucentBackground
    surfaces), with automatic fallback to DWMWA_SYSTEMBACKDROP_TYPE and BLURBEHIND.
    """
    if sys.platform != "win32":
        return False
    try:
        hwnd = int(widget.winId())
        if not hwnd:
            return False

        dwmapi = ctypes.windll.dwmapi
        user32 = ctypes.windll.user32

        # 1. Dark mode chrome
        dark = ctypes.c_int(1)
        dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd),
            DWMWA_USE_IMMERSIVE_DARK_MODE,
            ctypes.byref(dark),
            ctypes.sizeof(dark),
        )

        # 2. Hardware anti-aliased rounded corners (Windows 11)
        corner = ctypes.c_int(DWMWCP_ROUND)
        dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd),
            DWMWA_WINDOW_CORNER_PREFERENCE,
            ctypes.byref(corner),
            ctypes.sizeof(corner),
        )

        # 3. Subtle specular border rim (COLORREF = 0x00BBGGRR)
        h = border_hex.lstrip("#")
        if len(h) == 6:
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            colorref = ctypes.c_uint32((b << 16) | (g << 8) | r)
            dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(hwnd),
                DWMWA_BORDER_COLOR,
                ctypes.byref(colorref),
                ctypes.sizeof(colorref),
            )

        # 4. Extend DWM glass frame across full client area
        margins = _MARGINS(-1, -1, -1, -1)
        dwmapi.DwmExtendFrameIntoClientArea(wintypes.HWND(hwnd), ctypes.byref(margins))

        # 5. Primary: real live Acrylic blur behind WA_TranslucentBackground Qt surfaces
        if hasattr(user32, "SetWindowCompositionAttribute"):
            accent = _ACCENT_POLICY()
            accent.AccentState = (
                ACCENT_ENABLE_ACRYLICBLURBEHIND
                if backdrop == "acrylic"
                else ACCENT_ENABLE_BLURBEHIND
            )
            accent.AccentFlags = 2  # Draw all borders cleanly
            accent.GradientColor = ctypes.c_uint32(tint_aabbggrr).value
            data = _WINDOWCOMPOSITIONATTRIBDATA()
            data.Attribute = WCA_ACCENT_POLICY
            data.Data = ctypes.pointer(accent)
            data.SizeOfData = ctypes.sizeof(accent)
            if user32.SetWindowCompositionAttribute(wintypes.HWND(hwnd), ctypes.byref(data)):
                return True

        # 6. Fallback: Windows 11 DWMWA_SYSTEMBACKDROP_TYPE
        sb_value = DWMSBT_TRANSIENTWINDOW if backdrop == "acrylic" else DWMSBT_MAINWINDOW
        sb_type = ctypes.c_int(sb_value)
        hr = dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd),
            DWMWA_SYSTEMBACKDROP_TYPE,
            ctypes.byref(sb_type),
            ctypes.sizeof(sb_type),
        )
        return hr == 0
    except Exception:
        return False
