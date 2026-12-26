from __future__ import annotations

import html
import re
import urllib.parse
from pathlib import Path
from typing import Callable

from PIL import Image
from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    QThread,
    QTimer,
    QUrl,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QGuiApplication,
    QKeyEvent,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ai_client import AIResponse, Citation, analyze_selection
from capture import pil_to_qimage
from config import AppConfig
from glass import apply_frosted_glass
from ocr import run_windows_ocr


def _markdown_to_safe_html(text: str) -> str:
    """Convert basic Markdown (bold, inline code, code blocks, bullets, links) safely to HTML."""
    escaped = html.escape(text)

    def _code_block(match: re.Match[str]) -> str:
        code = match.group(1).strip("\n")
        return (
            '<pre style="background:rgba(255,255,255,0.06);border:1px solid rgba(255,255,255,0.12);'
            'border-radius:8px;padding:8px 10px;font-family:Consolas,monospace;'
            f'font-size:9pt;color:#FAFAFA;white-space:pre-wrap;">{code}</pre>'
        )

    escaped = re.sub(r"```[a-zA-Z0-9_-]*\n(.*?)```", _code_block, escaped, flags=re.DOTALL)
    escaped = re.sub(
        r"`([^`\n]+)`",
        r'<code style="background:rgba(255,255,255,0.12);color:#FFFFFF;padding:1px 5px;border-radius:4px;font-family:Consolas,monospace;">\1</code>',
        escaped,
    )
    escaped = re.sub(r"\*\*([^\*\n]+)\*\*", r'<b style="color:#FFFFFF;">\1</b>', escaped)
    escaped = re.sub(r"(?<!\*)\*([^\*\n]+)\*(?!\*)", r"<i>\1</i>", escaped)

    lines = escaped.splitlines()
    out: list[str] = []
    in_list = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(("• ", "- ", "* ")) and not stripped.startswith("**"):
            if not in_list:
                out.append('<ul style="margin:4px 0 6px 18px;padding:0;">')
                in_list = True
            out.append(f'<li style="margin:2px 0;">{stripped[2:]}</li>')
        elif re.match(r"^#{1,3}\s+", stripped):
            if in_list:
                out.append("</ul>")
                in_list = False
            heading = re.sub(r"^#{1,3}\s+", "", stripped)
            out.append(f'<div style="color:#FFFFFF;font-weight:600;margin:8px 0 3px 0;">{heading}</div>')
        else:
            if in_list:
                out.append("</ul>")
                in_list = False
            if stripped == "":
                out.append('<div style="height:6px;"></div>')
            else:
                out.append(f'<div style="margin:1px 0;">{line}</div>')
    if in_list:
        out.append("</ul>")
    return "".join(out)


class _WorkerThread(QThread):
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[[], object], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:
        try:
            res = self._fn()
            self.succeeded.emit(res)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class SlidingSegmentedSwitch(QWidget):
    """Frosted glass segmented switch with a smooth, sluggish sliding pill indicator."""

    tab_changed = Signal(int)

    def __init__(self, labels: tuple[str, str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._labels = labels
        self._index = 0
        self._pos = 0.0  # 0.0 -> first tab, 1.0 -> second tab
        self._hover_idx: int | None = None
        self.setFixedHeight(40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(520)  # Deliberately unhurried, silky-sluggish glide
        self._anim.setEasingCurve(QEasingCurve.Type.OutQuart)
        self._anim.valueChanged.connect(self._on_anim_value)

    def current_index(self) -> int:
        return self._index

    def set_index(self, index: int, animate: bool = True, emit_signal: bool = True) -> None:
        index = max(0, min(len(self._labels) - 1, index))
        changed = index != self._index
        self._index = index
        target = float(index)
        self._anim.stop()
        if animate:
            self._anim.setStartValue(self._pos)
            self._anim.setEndValue(target)
            self._anim.start()
        else:
            self._pos = target
            self.update()
        if changed and emit_signal:
            self.tab_changed.emit(index)

    def _on_anim_value(self, value: object) -> None:
        self._pos = float(value)
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        half = self.width() * 0.5
        idx = 0 if event.position().x() < half else 1
        if idx != self._hover_idx:
            self._hover_idx = idx
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover_idx = None
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            idx = 0 if event.position().x() < (self.width() * 0.5) else 1
            self.set_index(idx, animate=True, emit_signal=True)
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Space):
            self.set_index(1 - self._index, animate=True, emit_signal=True)
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        # Outer frosted glass track
        track_grad = QLinearGradient(0, 0, 0, rect.height())
        track_grad.setColorAt(0.0, QColor(0, 0, 0, 128))
        track_grad.setColorAt(1.0, QColor(18, 18, 22, 110))
        p.setBrush(track_grad)
        p.setPen(QPen(QColor(255, 255, 255, 34), 1))
        p.drawRoundedRect(rect, 12, 12)

        # Hover wash on inactive side
        pad = 4.0
        inner_w = self.width() - pad * 2.0
        seg_w = inner_w * 0.5
        seg_h = self.height() - pad * 2.0

        if self._hover_idx is not None and self._hover_idx != self._index:
            hx = pad + seg_w * self._hover_idx
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 18))
            p.drawRoundedRect(QRectF(hx, pad, seg_w, seg_h), 9, 9)

        # Sliding luminous alabaster glass pill
        thumb_x = pad + seg_w * self._pos
        thumb_rect = QRectF(thumb_x, pad, seg_w, seg_h)
        thumb_grad = QLinearGradient(thumb_rect.topLeft(), thumb_rect.bottomLeft())
        thumb_grad.setColorAt(0.0, QColor(255, 255, 255, 248))
        thumb_grad.setColorAt(1.0, QColor(228, 228, 232, 236))
        p.setBrush(thumb_grad)
        p.setPen(QPen(QColor(255, 255, 255, 255), 0.8))
        p.drawRoundedRect(thumb_rect, 9, 9)

        # Tab labels (smooth ink transition as thumb passes underneath)
        font = QFont("Segoe UI Variable", 9, QFont.Weight.DemiBold)
        if not font.exactMatch():
            font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
        p.setFont(font)

        for i, label in enumerate(self._labels):
            dist = min(1.0, abs(self._pos - float(i)))
            # Blend #09090B (active on white thumb) -> #D4D4D8 (inactive on dark glass)
            r = int(9 + (212 - 9) * dist)
            g = int(9 + (212 - 9) * dist)
            b = int(11 + (216 - 11) * dist)
            p.setPen(QColor(r, g, b))
            seg_rect = QRectF(pad + seg_w * i, pad, seg_w, seg_h)
            p.drawText(seg_rect, Qt.AlignmentFlag.AlignCenter, label)


_SHEET_STYLESHEET = """
QWidget#RootContainer {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(20, 20, 24, 148),
        stop:0.12 rgba(8, 8, 10, 144),
        stop:1 rgba(4, 4, 6, 158)
    );
    border: 1px solid rgba(255, 255, 255, 0.16);
    border-radius: 8px;
}
QWidget#TabPage {
    background: transparent;
}
QLabel {
    color: #F4F4F5;
    font-family: "Segoe UI Variable", "Segoe UI", sans-serif;
    background: transparent;
}
QLabel#TitleLabel {
    color: #FFFFFF;
    font-size: 10.5pt;
    font-weight: 600;
}
QLabel#MetaPill {
    background-color: rgba(255, 255, 255, 0.08);
    color: #D4D4D8;
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 7px;
    padding: 2px 8px;
    font-size: 8pt;
}
QLabel#StatusLine {
    background-color: rgba(0, 0, 0, 0.30);
    color: #D4D4D8;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 7px;
    padding: 3px 9px;
    font-size: 8.2pt;
    min-height: 22px;
}
QLabel#StatusLine[tone="info"] {
    background-color: rgba(255, 255, 255, 0.10);
    color: #FFFFFF;
    border: 1px solid rgba(255, 255, 255, 0.20);
}
QLabel#StatusLine[tone="success"] {
    background-color: rgba(16, 185, 129, 0.18);
    color: #A7F3D0;
    border: 1px solid rgba(16, 185, 129, 0.42);
}
QLabel#StatusLine[tone="error"] {
    background-color: rgba(239, 68, 68, 0.18);
    color: #FECACA;
    border: 1px solid rgba(239, 68, 68, 0.42);
}
QLabel#ErrorBanner {
    background-color: rgba(239, 68, 68, 0.16);
    color: #FECACA;
    border: 1px solid rgba(239, 68, 68, 0.38);
    border-radius: 8px;
    padding: 8px 10px;
    font-size: 8.6pt;
}
QFrame#PreviewFrame {
    background-color: rgba(0, 0, 0, 0.42);
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: 10px;
}
QPushButton#IconBtn {
    background-color: transparent;
    color: #D4D4D8;
    border: 1px solid transparent;
    border-radius: 7px;
    font-size: 10.5pt;
    min-width: 28px;
    max-width: 28px;
    min-height: 28px;
    max-height: 28px;
}
QPushButton#IconBtn:hover {
    background-color: rgba(255, 255, 255, 0.14);
    color: #FFFFFF;
}
QPushButton#IconBtn:checked {
    background-color: rgba(255, 255, 255, 0.20);
    border: 1px solid rgba(255, 255, 255, 0.36);
    color: #FFFFFF;
}
QPushButton#IconBtn:focus {
    border: 1px solid rgba(255, 255, 255, 0.55);
}
QPushButton#ActionPrimary {
    background-color: #F4F4F5;
    color: #09090B;
    border: 1px solid #FFFFFF;
    border-radius: 9px;
    padding: 7px 14px;
    font-size: 8.8pt;
    font-weight: 600;
}
QPushButton#ActionPrimary:hover {
    background-color: #FFFFFF;
}
QPushButton#ActionPrimary:pressed {
    background-color: #D4D4D8;
}
QPushButton#ActionPrimary:disabled {
    background-color: rgba(255, 255, 255, 0.28);
    color: rgba(9, 9, 11, 0.60);
    border-color: transparent;
}
QPushButton#ActionBtn {
    background-color: rgba(255, 255, 255, 0.08);
    color: #F4F4F5;
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 9px;
    padding: 6px 11px;
    font-size: 8.5pt;
    font-weight: 500;
}
QPushButton#ActionBtn:hover {
    background-color: rgba(255, 255, 255, 0.15);
    border-color: rgba(255, 255, 255, 0.28);
    color: #FFFFFF;
}
QPushButton#ActionBtn:pressed {
    background-color: rgba(255, 255, 255, 0.05);
}
QPushButton#ActionBtn:focus, QPushButton#ActionPrimary:focus, QPushButton#ChipBtn:focus {
    border: 1px solid rgba(255, 255, 255, 0.58);
}
QPushButton#ChipBtn {
    background-color: rgba(255, 255, 255, 0.07);
    color: #E4E4E7;
    border: 1px solid rgba(255, 255, 255, 0.13);
    border-radius: 12px;
    padding: 4px 11px;
    font-size: 8.2pt;
    font-weight: 500;
}
QPushButton#ChipBtn:hover {
    background-color: rgba(255, 255, 255, 0.16);
    color: #FFFFFF;
    border-color: rgba(255, 255, 255, 0.28);
}
QTextBrowser#AnswerView {
    background-color: rgba(0, 0, 0, 0.38);
    color: #FAFAFA;
    border: 1px solid rgba(255, 255, 255, 0.11);
    border-radius: 10px;
    padding: 10px;
    font-family: "Segoe UI Variable", "Segoe UI", sans-serif;
    font-size: 9.1pt;
    selection-background-color: rgba(255, 255, 255, 0.24);
}
QLineEdit#AskInput {
    background-color: rgba(0, 0, 0, 0.34);
    color: #FFFFFF;
    border: 1px solid rgba(255, 255, 255, 0.15);
    border-radius: 10px;
    padding: 7px 11px;
    font-size: 9pt;
    font-family: "Segoe UI Variable", "Segoe UI", sans-serif;
    selection-background-color: rgba(255, 255, 255, 0.24);
}
QLineEdit#AskInput:hover {
    border-color: rgba(255, 255, 255, 0.26);
}
QLineEdit#AskInput:focus {
    background-color: rgba(0, 0, 0, 0.48);
    border: 1px solid rgba(255, 255, 255, 0.56);
}
QScrollBar:horizontal {
    background: transparent;
    height: 6px;
    margin: 0 4px;
}
QScrollBar::handle:horizontal {
    background: rgba(255, 255, 255, 0.24);
    border-radius: 3px;
    min-width: 24px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0;
}
QScrollBar:vertical {
    background: transparent;
    width: 6px;
    margin: 4px 0;
}
QScrollBar::handle:vertical {
    background: rgba(255, 255, 255, 0.24);
    border-radius: 3px;
    min-height: 24px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
"""


class ResultPanel(QWidget):
    """True-black frosted glass popup defaulting to Copy Text, with sluggish sliding Lens tab."""

    open_settings_requested = Signal()

    def __init__(
        self,
        image: Image.Image,
        anchor_global: QPoint,
        cfg: AppConfig,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._image = image
        self._qimage = pil_to_qimage(image)
        self._cfg = cfg
        self._ocr_text: str | None = None
        self._ocr_running = False
        self._lens_ai_started = False
        self._history: list[tuple[str, str]] = []
        self._pending_prompt: str | None = None
        self._workers: set[_WorkerThread] = set()
        self._closed = False
        self._drag_offset: QPoint | None = None
        self._dots = 0
        self._pinned = False
        self._fade_anim: QPropertyAnimation | None = None

        self.setWindowTitle("Circle to Search")
        # Normal window Z-order so clicking other apps cleanly moves this behind them.
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setFixedWidth(468)
        self.setStyleSheet(_SHEET_STYLESHEET)

        self._loading_timer = QTimer(self)
        self._loading_timer.timeout.connect(self._tick_loading)
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self._hide_toast)

        self._build_ui()
        self.adjustSize()
        self._position_near(anchor_global)
        self._glass_applied = apply_frosted_glass(
            self, backdrop="acrylic", tint_aabbggrr=0x78060608
        )

        # Default behavior: stay on Copy Text and immediately extract & copy text
        self._init_ocr_timer = QTimer(self)
        self._init_ocr_timer.setSingleShot(True)
        self._init_ocr_timer.timeout.connect(lambda: self._run_ocr(open_search=False))
        self._init_ocr_timer.start(80)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        root = QWidget()
        root.setObjectName("RootContainer")
        outer.addWidget(root)

        layout = QVBoxLayout(root)
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(10)

        # Header (draggable)
        header = QHBoxLayout()
        header.setSpacing(8)
        ring = QLabel("◉")
        ring.setStyleSheet("color: #FFFFFF; font-size: 12.5pt; font-weight: bold;")
        header.addWidget(ring)

        title = QLabel("Circle to Search")
        title.setObjectName("TitleLabel")
        header.addWidget(title)

        header.addStretch(1)

        dim_pill = QLabel(f"{self._image.width} × {self._image.height}")
        dim_pill.setObjectName("MetaPill")
        header.addWidget(dim_pill)

        self._pin_btn = QPushButton("⌖")
        self._pin_btn.setObjectName("IconBtn")
        self._pin_btn.setCheckable(True)
        self._pin_btn.setChecked(False)
        self._pin_btn.setToolTip("Pin on top (off by default)")
        self._pin_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pin_btn.toggled.connect(self._toggle_pin)
        header.addWidget(self._pin_btn)

        gear_btn = QPushButton("⚙")
        gear_btn.setObjectName("IconBtn")
        gear_btn.setToolTip("Settings")
        gear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        gear_btn.clicked.connect(self.open_settings_requested.emit)
        header.addWidget(gear_btn)

        close_btn = QPushButton("✕")
        close_btn.setObjectName("IconBtn")
        close_btn.setToolTip("Close (Esc)")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.close)
        header.addWidget(close_btn)
        layout.addLayout(header)

        # Cropped preview thumbnail
        preview_frame = QFrame()
        preview_frame.setObjectName("PreviewFrame")
        pf_layout = QHBoxLayout(preview_frame)
        pf_layout.setContentsMargins(6, 6, 6, 6)
        pf_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        thumb = QLabel()
        pix = QPixmap.fromImage(self._qimage)
        scaled = pix.scaled(412, 132, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        thumb.setPixmap(scaled)
        thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pf_layout.addWidget(thumb)
        layout.addWidget(preview_frame)

        # Sliding mode switcher: Copy Text (default) | Lens
        self._mode_switch = SlidingSegmentedSwitch(("Copy Text", "Lens"))
        self._mode_switch.tab_changed.connect(self._on_tab_changed)
        layout.addWidget(self._mode_switch)

        # Fixed non-overlapping status strip
        self._toast = QLabel("Extracting text with exact indentation…")
        self._toast.setObjectName("StatusLine")
        self._toast.setProperty("tone", "info")
        self._toast.setWordWrap(False)
        self._toast.setFixedHeight(26)
        layout.addWidget(self._toast)

        # Stacked content (opacity effect attached only during tab transitions so buttons stay crisp)
        self._stack = QStackedWidget()
        layout.addWidget(self._stack)

        # === Page 0: Copy Text (default) ===
        copy_page = QWidget()
        copy_page.setObjectName("TabPage")
        copy_layout = QVBoxLayout(copy_page)
        copy_layout.setContentsMargins(0, 0, 0, 0)
        copy_layout.setSpacing(8)

        self._ocr_view = QTextBrowser()
        self._ocr_view.setObjectName("AnswerView")
        self._ocr_view.setLineWrapMode(QTextBrowser.LineWrapMode.NoWrap)
        self._ocr_view.setMinimumHeight(148)
        self._ocr_view.setMaximumHeight(240)
        self._ocr_view.setHtml('<div style="color:#D4D4D8;">Reading text…</div>')
        copy_layout.addWidget(self._ocr_view)

        copy_actions = QHBoxLayout()
        copy_actions.setSpacing(7)

        self._ocr_btn = QPushButton("Copy Again")
        self._ocr_btn.setObjectName("ActionPrimary")
        self._ocr_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._ocr_btn.clicked.connect(lambda: self._run_ocr(open_search=False))
        copy_actions.addWidget(self._ocr_btn)

        self._search_btn = QPushButton("Search Text")
        self._search_btn.setObjectName("ActionBtn")
        self._search_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._search_btn.clicked.connect(lambda: self._run_ocr(open_search=True))
        copy_actions.addWidget(self._search_btn)

        copy_img_btn = QPushButton("Copy Img")
        copy_img_btn.setObjectName("ActionBtn")
        copy_img_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        copy_img_btn.clicked.connect(self._copy_image_only)
        copy_actions.addWidget(copy_img_btn)

        save_btn = QPushButton("Save")
        save_btn.setObjectName("ActionBtn")
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.clicked.connect(self._save_image)
        copy_actions.addWidget(save_btn)

        copy_layout.addLayout(copy_actions)
        self._stack.addWidget(copy_page)

        # === Page 1: Lens & AI Search (only shown when switching to Lens) ===
        lens_page = QWidget()
        lens_page.setObjectName("TabPage")
        lens_layout = QVBoxLayout(lens_page)
        lens_layout.setContentsMargins(0, 0, 0, 0)
        lens_layout.setSpacing(8)

        lens_top = QHBoxLayout()
        lens_top.setSpacing(7)

        self._lens_btn = QPushButton("Open in Google Lens")
        self._lens_btn.setObjectName("ActionPrimary")
        self._lens_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._lens_btn.setToolTip("Copy image to clipboard and open Google Lens")
        self._lens_btn.clicked.connect(self._open_google_lens)
        lens_top.addWidget(self._lens_btn, 1)

        lens_save = QPushButton("Save")
        lens_save.setObjectName("ActionBtn")
        lens_save.setCursor(Qt.CursorShape.PointingHandCursor)
        lens_save.clicked.connect(self._save_image)
        lens_top.addWidget(lens_save)
        lens_layout.addLayout(lens_top)

        chips = QHBoxLayout()
        chips.setSpacing(6)
        for label, prompt in (
            ("Identify", "Identify what is shown in this image concisely."),
            ("Explain", "Explain clearly what is shown in this image."),
            ("Translate", "Transcribe and translate any text in this image into English."),
            ("Summarize", "Summarize the key points visible in this image."),
        ):
            chip = QPushButton(label)
            chip.setObjectName("ChipBtn")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _checked=False, p=prompt: self._ask_ai(p, reset_history=True))
            chips.addWidget(chip)
        chips.addStretch(1)
        lens_layout.addLayout(chips)

        self._answer_view = QTextBrowser()
        self._answer_view.setObjectName("AnswerView")
        self._answer_view.setOpenExternalLinks(True)
        self._answer_view.setMinimumHeight(108)
        self._answer_view.setMaximumHeight(220)
        self._answer_view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        if self._cfg.has_ai_ready():
            self._answer_view.setHtml(
                '<div style="color:#D4D4D8;line-height:1.45;">'
                'Click <b style="color:#FFFFFF;">Open in Google Lens</b>, pick a quick chip above, or ask anything below.'
                '</div>'
            )
        else:
            self._answer_view.setHtml(
                '<div style="color:#D4D4D8;line-height:1.45;">'
                'Click <b style="color:#FFFFFF;">Open in Google Lens</b> to search visually.<br><br>'
                'Want instant AI answers here? Open <b style="color:#FFFFFF;">Settings</b> (⚙) and add a free Gemini API key.'
                '</div>'
            )
        lens_layout.addWidget(self._answer_view)

        # Error / Settings recovery box (stacked cleanly so long URLs never clip)
        self._error_box = QWidget()
        err_layout = QVBoxLayout(self._error_box)
        err_layout.setContentsMargins(0, 0, 0, 0)
        err_layout.setSpacing(6)
        self._error_label = QLabel("")
        self._error_label.setObjectName("ErrorBanner")
        self._error_label.setWordWrap(True)
        self._error_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._error_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        err_layout.addWidget(self._error_label)
        err_btn_row = QHBoxLayout()
        err_btn_row.setContentsMargins(0, 0, 0, 0)
        err_btn_row.addStretch(1)
        fix_btn = QPushButton("Open Settings")
        fix_btn.setObjectName("ActionBtn")
        fix_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        fix_btn.clicked.connect(self.open_settings_requested.emit)
        err_btn_row.addWidget(fix_btn)
        err_layout.addLayout(err_btn_row)
        self._error_box.hide()
        lens_layout.addWidget(self._error_box)

        # Sources row (Gemini Search Grounding citations)
        self._sources_scroll = QScrollArea()
        self._sources_scroll.setWidgetResizable(True)
        self._sources_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._sources_scroll.setFixedHeight(32)
        self._sources_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._sources_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._sources_scroll.setObjectName("TabPage")
        self._sources_inner = QWidget()
        self._sources_inner.setObjectName("TabPage")
        self._sources_layout = QHBoxLayout(self._sources_inner)
        self._sources_layout.setContentsMargins(0, 0, 0, 0)
        self._sources_layout.setSpacing(6)
        self._sources_scroll.setWidget(self._sources_inner)
        self._sources_scroll.hide()
        lens_layout.addWidget(self._sources_scroll)

        ask_row = QHBoxLayout()
        ask_row.setSpacing(6)
        self._ask_input = QLineEdit()
        self._ask_input.setObjectName("AskInput")
        self._ask_input.setPlaceholderText("Ask anything about this selection…")
        self._ask_input.returnPressed.connect(self._on_ask_submitted)
        ask_row.addWidget(self._ask_input, 1)

        self._send_btn = QPushButton("Ask")
        self._send_btn.setObjectName("ActionPrimary")
        self._send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._send_btn.clicked.connect(self._on_ask_submitted)
        ask_row.addWidget(self._send_btn)
        lens_layout.addLayout(ask_row)

        self._stack.addWidget(lens_page)
        self._stack.setCurrentIndex(0)

    def _on_tab_changed(self, index: int) -> None:
        # Smooth, sluggish opacity cross-fade into the new tab; remove effect on settle
        # so child buttons keep crisp opaque QSS rendering on translucent Acrylic glass.
        if self._fade_anim is not None:
            self._fade_anim.stop()

        fx = QGraphicsOpacityEffect(self._stack)
        fx.setOpacity(1.0)
        self._stack.setGraphicsEffect(fx)

        fade_out = QPropertyAnimation(fx, b"opacity", self)
        fade_out.setDuration(190)
        fade_out.setStartValue(1.0)
        fade_out.setEndValue(0.12)
        fade_out.setEasingCurve(QEasingCurve.Type.InCubic)

        def _swap_and_fade_in() -> None:
            if self._closed:
                return
            self._stack.setCurrentIndex(index)
            self.adjustSize()

            fade_in = QPropertyAnimation(fx, b"opacity", self)
            fade_in.setDuration(460)
            fade_in.setStartValue(0.12)
            fade_in.setEndValue(1.0)
            fade_in.setEasingCurve(QEasingCurve.Type.OutCubic)
            fade_in.finished.connect(lambda: self._stack.setGraphicsEffect(None) if not self._closed else None)
            self._fade_anim = fade_in
            fade_in.start()

            if index == 0:
                self._run_ocr(open_search=False)
            elif index == 1:
                if self._cfg.has_ai_ready() and self._cfg.auto_analyze and not self._lens_ai_started:
                    self._lens_ai_started = True
                    self._show_toast("Analyzing selection with AI…", 8000, tone="info")
                    self._ask_ai(
                        "Identify and explain what is in this selection concisely.",
                        reset_history=True,
                    )
                else:
                    self._show_toast("Lens ready — click Open in Google Lens or ask AI.", 2600, tone="info")

        fade_out.finished.connect(_swap_and_fade_in)
        self._fade_anim = fade_out
        fade_out.start()

    def update_config(self, cfg: AppConfig) -> None:
        self._cfg = cfg
        if cfg.has_ai_ready() and self._error_box.isVisible():
            self._error_box.hide()
            self.adjustSize()

    def _toggle_pin(self, pinned: bool) -> None:
        self._pinned = pinned
        try:
            import ctypes
            import ctypes.wintypes as wintypes

            HWND_TOPMOST = -1
            HWND_NOTOPMOST = -2
            SWP_NOMOVE = 0x0002
            SWP_NOSIZE = 0x0001
            SWP_NOACTIVATE = 0x0010
            hwnd = int(self.winId())
            ctypes.windll.user32.SetWindowPos(
                wintypes.HWND(hwnd),
                wintypes.HWND(HWND_TOPMOST if pinned else HWND_NOTOPMOST),
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
            )
        except Exception:
            pass
        if pinned:
            self._show_toast("Pinned above other windows.", 2200, tone="info")
        else:
            self._show_toast("Unpinned — clicking other apps moves this behind.", 2400, tone="info")

    def _position_near(self, anchor_global: QPoint) -> None:
        screen = QGuiApplication.screenAt(anchor_global) or QGuiApplication.primaryScreen()
        if screen is None:
            self.move(anchor_global)
            return
        avail = screen.availableGeometry()
        w = self.width()
        h = max(self.sizeHint().height(), 450)
        x = anchor_global.x() + 14
        y = anchor_global.y() - 24
        if x + w > avail.right() - 8:
            x = avail.right() - w - 12
        if x < avail.left() + 8:
            x = avail.left() + 12
        if y + h > avail.bottom() - 8:
            y = avail.bottom() - h - 12
        if y < avail.top() + 8:
            y = avail.top() + 12
        self.move(x, y)

    def _show_toast(self, message: str, duration_ms: int = 3400, tone: str = "info") -> None:
        self._toast.setText(message)
        self._toast.setProperty("tone", tone)
        self._toast.style().unpolish(self._toast)
        self._toast.style().polish(self._toast)
        if duration_ms > 0:
            self._toast_timer.start(duration_ms)

    def _hide_toast(self) -> None:
        default_msg = (
            "Copy Text active — switch to Lens for visual or AI search."
            if self._mode_switch.current_index() == 0
            else "Lens ready — click Open in Google Lens or ask AI."
        )
        self._toast.setText(default_msg)
        self._toast.setProperty("tone", "idle")
        self._toast.style().unpolish(self._toast)
        self._toast.style().polish(self._toast)

    def _copy_image_to_clipboard(self) -> None:
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setImage(self._qimage)

    def _copy_image_only(self) -> None:
        self._copy_image_to_clipboard()
        self._show_toast("Cropped image copied to clipboard.", tone="success")

    def _open_google_lens(self) -> None:
        self._copy_image_to_clipboard()
        QDesktopServices.openUrl(QUrl("https://lens.google.com/"))
        self._show_toast("Image copied — press Ctrl+V in Google Lens.", 5000, tone="success")

    def _save_image(self) -> None:
        default_name = str(Path.home() / "Pictures" / "circle-to-search.png")
        file_path, _ = QFileDialog.getSaveFileName(
            self, "Save Selection", default_name, "PNG Image (*.png)"
        )
        if not file_path:
            return
        try:
            self._image.save(file_path, format="PNG")
            self._show_toast(f"Saved to {Path(file_path).name}", tone="success")
        except OSError as exc:
            self._show_toast(f"Could not save file: {exc}", 4500, tone="error")

    def _start_worker(
        self,
        fn: Callable[[], object],
        on_success: Callable[[object], None],
        on_error: Callable[[str], None],
    ) -> None:
        worker = _WorkerThread(fn, self)
        self._workers.add(worker)

        def _cleanup() -> None:
            self._workers.discard(worker)
            worker.deleteLater()

        def _ok(res: object) -> None:
            if not self._closed:
                on_success(res)

        def _err(msg: str) -> None:
            if not self._closed:
                on_error(msg)

        worker.succeeded.connect(_ok)
        worker.failed.connect(_err)
        worker.finished.connect(_cleanup)
        worker.start()

    def _run_ocr(self, open_search: bool) -> None:
        if self._closed:
            return
        if self._ocr_text is not None:
            self._handle_ocr_result(self._ocr_text, open_search)
            return
        if self._ocr_running:
            return

        self._ocr_running = True
        self._ocr_btn.setEnabled(False)
        self._search_btn.setEnabled(False)
        self._show_toast("Reading text with offline OCR…", 10000, tone="info")

        def _done(text_obj: object) -> None:
            self._ocr_running = False
            self._ocr_btn.setEnabled(True)
            self._search_btn.setEnabled(True)
            text = str(text_obj or "").strip()
            self._ocr_text = text
            self._handle_ocr_result(text, open_search)

        def _fail(msg: str) -> None:
            self._ocr_running = False
            self._ocr_btn.setEnabled(True)
            self._search_btn.setEnabled(True)
            self._ocr_view.setHtml(f'<div style="color:#FECACA;">OCR failed: {html.escape(msg)}</div>')
            self._show_toast("OCR failed — try Lens tab.", 4500, tone="error")

        self._start_worker(lambda: run_windows_ocr(self._image), _done, _fail)

    def _handle_ocr_result(self, text: str, open_search: bool) -> None:
        if not text:
            self._ocr_view.setHtml(
                '<div style="color:#D4D4D8;">No readable text found in this crop. '
                'Switch to <b style="color:#FFFFFF;">Lens</b> for visual search.</div>'
            )
            self._show_toast("No text detected — try Lens tab.", tone="info")
            return
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(text)
        self._ocr_view.setHtml(
            '<pre style="color:#FFFFFF;font-family:Consolas,\'Cascadia Mono\',monospace;'
            'font-size:8.9pt;margin:0;line-height:1.45;">'
            f'{html.escape(text)}</pre>'
        )
        if open_search:
            compact_query = " ".join(text.split())[:300]
            query = urllib.parse.quote_plus(compact_query)
            QDesktopServices.openUrl(QUrl(f"https://www.google.com/search?q={query}"))
            self._show_toast("Opening Google Search for extracted text.", tone="success")
        else:
            self._show_toast("Text copied with exact indentation!", tone="success")

    def _on_ask_submitted(self) -> None:
        prompt = self._ask_input.text().strip()
        if not prompt:
            return
        self._ask_input.clear()
        self._ask_ai(prompt, reset_history=False)

    def _ask_ai(self, prompt: str, reset_history: bool = False) -> None:
        if not self._cfg.has_ai_ready():
            self._error_label.setText(
                "Add a Gemini or OpenAI API key (or Ollama URL) in Settings to use AI answers."
            )
            self._error_box.show()
            self.adjustSize()
            return

        if reset_history:
            self._history.clear()

        self._error_box.hide()
        self._clear_sources()
        self._pending_prompt = prompt
        self._send_btn.setEnabled(False)
        self._dots = 0
        self._tick_loading()
        self._loading_timer.start(350)

        history_snapshot = list(self._history)
        cfg_snapshot = AppConfig(**self._cfg.to_dict())

        def _done(resp_obj: object) -> None:
            self._loading_timer.stop()
            self._send_btn.setEnabled(True)
            resp = resp_obj
            if not isinstance(resp, AIResponse):
                return
            if self._pending_prompt:
                self._history.append((self._pending_prompt, resp.text))
            self._pending_prompt = None
            self._render_conversation(resp.citations)
            if self._mode_switch.current_index() == 1:
                self._show_toast("AI answer ready.", 2200, tone="success")

        def _fail(msg: str) -> None:
            self._loading_timer.stop()
            self._send_btn.setEnabled(True)
            self._pending_prompt = None
            self._error_label.setText(msg)
            self._error_box.show()
            if self._history:
                self._render_conversation([])
            else:
                self._answer_view.setHtml(
                    '<div style="color:#D4D4D8;">Could not get an AI response. '
                    'You can still click <b style="color:#FFFFFF;">Open in Google Lens</b> above.</div>'
                )
            self.adjustSize()

        self._start_worker(
            lambda: analyze_selection(cfg_snapshot, self._image, prompt, history_snapshot),
            _done,
            _fail,
        )

    def _tick_loading(self) -> None:
        self._dots = (self._dots + 1) % 4
        dots = "." * self._dots
        self._answer_view.setHtml(
            f'<div style="color:#E4E4E7;font-weight:500;">Analyzing selection{dots}</div>'
        )

    def _render_conversation(self, citations: list[Citation]) -> None:
        if len(self._history) == 1:
            html_body = _markdown_to_safe_html(self._history[0][1])
        else:
            blocks: list[str] = []
            for idx, (q, a) in enumerate(self._history):
                if idx > 0:
                    blocks.append(
                        f'<div style="color:#FFFFFF;font-weight:600;margin-top:10px;padding-top:8px;'
                        f'border-top:1px solid rgba(255,255,255,0.12);">You: {html.escape(q)}</div>'
                    )
                blocks.append(f'<div style="margin-top:4px;">{_markdown_to_safe_html(a)}</div>')
            html_body = "".join(blocks)

        self._answer_view.setHtml(f'<div style="line-height:1.45;">{html_body}</div>')
        self._populate_sources(citations)
        self.adjustSize()

    def _clear_sources(self) -> None:
        while self._sources_layout.count():
            item = self._sources_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._sources_scroll.hide()

    def _populate_sources(self, citations: list[Citation]) -> None:
        self._clear_sources()
        if not citations:
            return
        for c in citations:
            label = c.title if len(c.title) <= 28 else c.title[:26] + "…"
            btn = QPushButton(f"↗ {label}")
            btn.setObjectName("ChipBtn")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(c.url)
            btn.clicked.connect(lambda _=False, u=c.url: QDesktopServices.openUrl(QUrl(u)))
            self._sources_layout.addWidget(btn)
        self._sources_layout.addStretch(1)
        self._sources_scroll.show()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() <= 48:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = None
        super().mouseReleaseEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._glass_applied = apply_frosted_glass(
            self, backdrop="acrylic", tint_aabbggrr=0x78060608
        )

    def closeEvent(self, event) -> None:  # noqa: N802
        self._closed = True
        self._init_ocr_timer.stop()
        self._loading_timer.stop()
        self._toast_timer.stop()
        super().closeEvent(event)
