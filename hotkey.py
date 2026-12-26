from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter, QByteArray, QCoreApplication, QObject, Signal


WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_KEY_MAP: dict[str, int] = {
    "SPACE": 0x20,
    "RETURN": 0x0D,
    "ENTER": 0x0D,
    "TAB": 0x09,
    "ESCAPE": 0x1B,
    "ESC": 0x1B,
    "PAUSE": 0x13,
    "PRINTSCREEN": 0x2C,
    "HOME": 0x24,
    "END": 0x23,
    "PGUP": 0x21,
    "PGDN": 0x22,
    "INSERT": 0x2D,
    "DELETE": 0x2E,
    "LEFT": 0x25,
    "UP": 0x26,
    "RIGHT": 0x27,
    "DOWN": 0x28,
}
for _i in range(1, 25):
    _KEY_MAP[f"F{_i}"] = 0x6F + _i
for _ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
    _KEY_MAP[_ch] = ord(_ch)


def parse_hotkey(shortcut: str) -> tuple[int, int]:
    """Parse a human-readable hotkey like 'Ctrl+Shift+Space' into (modifiers, vk)."""
    if not shortcut or not shortcut.strip():
        raise ValueError("Hotkey cannot be empty.")

    parts = [p.strip().upper() for p in shortcut.split("+") if p.strip()]
    if not parts:
        raise ValueError("Invalid hotkey format.")

    mods = 0
    vk = 0
    for part in parts:
        if part in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif part == "SHIFT":
            mods |= MOD_SHIFT
        elif part in ("ALT", "MENU"):
            mods |= MOD_ALT
        elif part in ("WIN", "META", "SUPER"):
            mods |= MOD_WIN
        elif part in _KEY_MAP:
            if vk != 0:
                raise ValueError(f"Multiple non-modifier keys in hotkey: '{shortcut}'")
            vk = _KEY_MAP[part]
        else:
            raise ValueError(f"Unsupported key '{part}' in hotkey '{shortcut}'.")

    if vk == 0:
        raise ValueError(f"No primary key specified in hotkey '{shortcut}'.")
    if mods == 0:
        raise ValueError("Please include at least one modifier key (Ctrl, Alt, Shift, or Win).")

    return mods | MOD_NOREPEAT, vk


class _MsgFilter(QAbstractNativeEventFilter):
    def __init__(self, hotkey_id: int, callback: Callable[[], None]) -> None:
        super().__init__()
        self._hotkey_id = hotkey_id
        self._callback = callback

    def nativeEventFilter(self, eventType: QByteArray | bytes, message: int):  # noqa: N802
        if eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and msg.wParam == self._hotkey_id:
                    self._callback()
                    return True, 0
            except (TypeError, ValueError):
                pass
        return False, 0


class GlobalHotkey(QObject):
    """Lightweight native Windows RegisterHotKey wrapper (no admin required)."""

    activated = Signal()

    def __init__(self, hotkey_id: int = 1001, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._hotkey_id = hotkey_id
        self._registered = False
        self._current_shortcut = ""
        self._filter = _MsgFilter(hotkey_id, self.activated.emit)
        self._installed = False
        self._user32 = ctypes.windll.user32

    @property
    def current_shortcut(self) -> str:
        return self._current_shortcut

    @property
    def is_registered(self) -> bool:
        return self._registered

    def register(self, shortcut: str) -> tuple[bool, str]:
        mods, vk = parse_hotkey(shortcut)
        self.unregister()

        if not self._installed:
            app = QCoreApplication.instance()
            if app is not None:
                app.installNativeEventFilter(self._filter)
                self._installed = True

        ok = bool(self._user32.RegisterHotKey(None, self._hotkey_id, mods, vk))
        if not ok:
            return (
                False,
                f"Could not register '{shortcut}'. Another app may already be using it.",
            )

        self._registered = True
        self._current_shortcut = shortcut
        return True, ""

    def unregister(self) -> None:
        if self._registered:
            self._user32.UnregisterHotKey(None, self._hotkey_id)
            self._registered = False
            self._current_shortcut = ""

    def cleanup(self) -> None:
        self.unregister()
        if self._installed:
            app = QCoreApplication.instance()
            if app is not None:
                app.removeNativeEventFilter(self._filter)
            self._installed = False
