from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QAction, QColor, QConicalGradient, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon


def create_halo_icon(size: int = 64) -> QIcon:
    """Paint a crisp luminous Circle-to-Search ring icon."""
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)

    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    center = QPointF(size / 2, size / 2)
    # True black obsidian badge backing for crisp contrast on light & dark taskbars
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#09090B"))
    p.drawEllipse(center, size * 0.46, size * 0.46)

    # Prismatic ring
    grad = QConicalGradient(center, 130)
    grad.setColorAt(0.00, QColor("#60A5FA"))
    grad.setColorAt(0.28, QColor("#818CF8"))
    grad.setColorAt(0.55, QColor("#C084FC"))
    grad.setColorAt(0.80, QColor("#38BDF8"))
    grad.setColorAt(1.00, QColor("#60A5FA"))

    pen = QPen(grad, size * 0.115)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(center, size * 0.27, size * 0.27)

    # Center sparkle dot
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#F8FAFC"))
    p.drawEllipse(center, size * 0.085, size * 0.085)

    p.end()
    return QIcon(pix)


class TrayManager(QSystemTrayIcon):
    def __init__(
        self,
        hotkey_label: str,
        on_search,
        on_settings,
        on_quit,
        parent=None,
    ) -> None:
        super().__init__(create_halo_icon(64), parent)
        self.setToolTip(f"Circle to Search ({hotkey_label})")

        menu = QMenu()
        menu.setStyleSheet(
            """
            QMenu {
                background-color: #0B0B0D;
                color: #F4F4F5;
                border: 1px solid #27272A;
                border-radius: 10px;
                padding: 6px;
                font-family: "Segoe UI Variable", "Segoe UI", sans-serif;
                font-size: 9.5pt;
            }
            QMenu::item {
                padding: 7px 18px 7px 12px;
                border-radius: 6px;
            }
            QMenu::item:selected {
                background-color: #27272A;
                color: #FFFFFF;
            }
            QMenu::separator {
                height: 1px;
                background: #1F1F23;
                margin: 5px 8px;
            }
            """
        )

        self._search_action = QAction(f"Search Screen  ({hotkey_label})", menu)
        self._search_action.triggered.connect(on_search)
        menu.addAction(self._search_action)

        settings_action = QAction("Settings…", menu)
        settings_action.triggered.connect(on_settings)
        menu.addAction(settings_action)

        menu.addSeparator()

        quit_action = QAction("Quit", menu)
        quit_action.triggered.connect(on_quit)
        menu.addAction(quit_action)

        self.setContextMenu(menu)
        self.activated.connect(self._on_activated)
        self._on_search = on_search

    def update_hotkey_label(self, hotkey_label: str) -> None:
        self._search_action.setText(f"Search Screen  ({hotkey_label})")
        self.setToolTip(f"Circle to Search ({hotkey_label})")

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._on_search()
