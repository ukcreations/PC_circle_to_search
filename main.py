from __future__ import annotations

import ctypes
import sys

from PySide6.QtCore import QObject, QPoint, QRectF, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

from capture import ScreenCapture, capture_virtual_desktop, crop_capture
from config import AppConfig, load_config
from hotkey import GlobalHotkey
from overlay import CircleOverlay
from result_panel import ResultPanel
from settings_dialog import SettingsDialog
from tray import TrayManager, create_halo_icon


class CircleToSearchApp(QObject):
    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self._app = app
        self._cfg: AppConfig = load_config()
        self._overlay: CircleOverlay | None = None
        self._capture: ScreenCapture | None = None
        self._panel: ResultPanel | None = None
        self._settings_dlg: SettingsDialog | None = None

        self._hotkey = GlobalHotkey(hotkey_id=1001, parent=self)
        self._hotkey.activated.connect(self.trigger_search)

        self._tray = TrayManager(
            hotkey_label=self._cfg.hotkey,
            on_search=self.trigger_search,
            on_settings=self.open_settings,
            on_quit=self.quit,
            parent=self,
        )
        self._tray.show()

        self._register_hotkey_with_fallback()

        self._tray.showMessage(
            "Circle to Search is running",
            f"Press {self._cfg.hotkey} (or click this tray icon) to circle anything on screen.",
            QSystemTrayIcon.MessageIcon.Information,
            4200,
        )

    def _register_hotkey_with_fallback(self) -> None:
        ok, err = self._hotkey.register(self._cfg.hotkey)
        if ok:
            self._tray.update_hotkey_label(self._cfg.hotkey)
            return

        # Try sensible alternate shortcuts if default is claimed by another app
        for fallback in ("Alt+Shift+S", "Ctrl+Alt+C", "Ctrl+Shift+X"):
            if fallback.lower() == self._cfg.hotkey.lower():
                continue
            f_ok, _ = self._hotkey.register(fallback)
            if f_ok:
                self._tray.update_hotkey_label(fallback)
                self._tray.showMessage(
                    "Hotkey changed automatically",
                    f"{self._cfg.hotkey} was busy, so {fallback} is active. Change it in Settings anytime.",
                    QSystemTrayIcon.MessageIcon.Warning,
                    5000,
                )
                return

        self._tray.showMessage(
            "Hotkey registration failed",
            err + " Click the tray icon or choose another hotkey in Settings.",
            QSystemTrayIcon.MessageIcon.Warning,
            6000,
        )

    def trigger_search(self) -> None:
        # Avoid opening duplicate overlays
        if self._overlay is not None:
            self._overlay.activateWindow()
            return

        # Hide active result panel briefly so it doesn't photobomb the screenshot
        if self._panel is not None:
            self._panel.close()
            self._panel = None

        # Short delay lets tray menu / panel vanish before grabbing pixels
        QTimer.singleShot(90, self._open_overlay)

    def _open_overlay(self) -> None:
        try:
            self._capture = capture_virtual_desktop()
        except Exception as exc:  # noqa: BLE001
            self._tray.showMessage(
                "Screen capture failed",
                str(exc),
                QSystemTrayIcon.MessageIcon.Critical,
                4000,
            )
            return

        overlay = CircleOverlay(
            capture=self._capture,
            default_mode=self._cfg.default_mode,
            show_hint=self._cfg.show_overlay_hint,
        )
        overlay.selection_completed.connect(self._on_selection_completed)
        overlay.cancelled.connect(self._on_overlay_cancelled)
        overlay.destroyed.connect(lambda _=None, o=overlay: self._clear_overlay(o))
        self._overlay = overlay
        overlay.show_and_grab()

    def _clear_overlay(self, overlay: CircleOverlay) -> None:
        if self._overlay is overlay:
            self._overlay = None

    def _clear_panel(self, panel: ResultPanel) -> None:
        if self._panel is panel:
            self._panel = None

    def _clear_settings(self, dlg: SettingsDialog) -> None:
        if self._settings_dlg is dlg:
            self._settings_dlg = None

    def _on_overlay_cancelled(self) -> None:
        self._capture = None

    def _on_selection_completed(self, local_rect: QRectF, anchor_global: QPoint) -> None:
        if self._capture is None:
            return
        cropped = crop_capture(self._capture, local_rect)
        self._capture = None

        panel = ResultPanel(cropped, anchor_global, self._cfg)
        panel.open_settings_requested.connect(self.open_settings)
        panel.destroyed.connect(lambda _=None, p=panel: self._clear_panel(p))
        self._panel = panel
        panel.show()
        panel.raise_()
        panel.activateWindow()

    def open_settings(self) -> None:
        if self._settings_dlg is not None:
            self._settings_dlg.raise_()
            self._settings_dlg.activateWindow()
            return
        dlg = SettingsDialog(self._cfg)
        dlg.config_saved.connect(self._on_config_saved)
        dlg.finished.connect(lambda _code, d=dlg: self._clear_settings(d))
        self._settings_dlg = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _on_config_saved(self, new_cfg: AppConfig) -> None:
        old_hotkey = self._cfg.hotkey
        self._cfg = new_cfg
        if new_cfg.hotkey != old_hotkey or not self._hotkey.is_registered:
            ok, err = self._hotkey.register(new_cfg.hotkey)
            if ok:
                self._tray.update_hotkey_label(new_cfg.hotkey)
            else:
                QMessageBox.warning(None, "Hotkey Unavailable", err)
        if self._panel is not None:
            self._panel.update_config(new_cfg)

    def quit(self) -> None:
        self._hotkey.cleanup()
        if self._panel is not None:
            self._panel.close()
        if self._overlay is not None:
            self._overlay.close()
        self._tray.hide()
        self._app.quit()


def _acquire_single_instance_mutex():
    kernel32 = ctypes.windll.kernel32
    mutex = kernel32.CreateMutexW(None, False, "Local\\CircleToSearchWindowsAppMutex")
    already_exists = kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS
    return mutex, already_exists


def main() -> int:
    _mutex, already_exists = _acquire_single_instance_mutex()
    if already_exists:
        return 0

    app = QApplication(sys.argv)
    app.setApplicationName("Circle to Search")
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(create_halo_icon(64))

    controller = CircleToSearchApp(app)
    app.aboutToQuit.connect(controller._hotkey.cleanup)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
