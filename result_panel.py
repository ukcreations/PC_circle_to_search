from __future__ import annotations

import html
import re
import urllib.parse
from pathlib import Path
from typing import Callable

from PIL import Image
from PySide6.QtCore import QPoint, Qt, QThread, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QGuiApplication,
    QKeyEvent,
    QMouseEvent,
    QPixmap,
)
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ai_client import AIResponse, Citation, analyze_selection
from capture import pil_to_qimage
from config import AppConfig
from ocr import run_windows_ocr


def _markdown_to_safe_html(text: str) -> str:
    """Convert basic Markdown (bold, inline code, code blocks, bullets, links) safely to HTML."""
    escaped = html.escape(text)

    # Fenced code blocks
    def _code_block(match: re.Match[str]) -> str:
        code = match.group(1).strip("\n")
        return (
            '<pre style="background:#0B1120;border:1px solid #233046;'
            'border-radius:8px;padding:8px 10px;font-family:Consolas,monospace;'
            f'font-size:9pt;color:#E2E8F0;white-space:pre-wrap;">{code}</pre>'
        )

    escaped = re.sub(r"```[a-zA-Z0-9_-]*\n(.*?)```", _code_block, escaped, flags=re.DOTALL)
    # Inline code
    escaped = re.sub(
        r"`([^`\n]+)`",
        r'<code style="background:#1A2438;color:#93C5FD;padding:1px 4px;border-radius:4px;font-family:Consolas,monospace;">\1</code>',
        escaped,
    )
    # Bold
    escaped = re.sub(r"\*\*([^\*\n]+)\*\*", r'<b style="color:#F8FAFC;">\1</b>', escaped)
    # Italic (single asterisk not inside words)
    escaped = re.sub(r"(?<!\*)\*([^\*\n]+)\*(?!\*)", r"<i>\1</i>", escaped)

    # Line-by-line bullet & heading formatting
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
            out.append(f'<div style="color:#F8FAFC;font-weight:600;margin:8px 0 3px 0;">{heading}</div>')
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


_SHEET_STYLESHEET = """
QWidget#RootContainer {
    background-color: rgba(12, 16, 25, 246);
    border: 1px solid #26334A;
    border-radius: 16px;
}
QLabel {
    color: #E2E8F0;
    font-family: "Segoe UI Variable", "Segoe UI", sans-serif;
    background: transparent;
}
QLabel#TitleLabel {
    color: #F8FAFC;
    font-size: 10.5pt;
    font-weight: 600;
}
QLabel#MetaPill {
    background-color: #161F30;
    color: #94A3B8;
    border: 1px solid #243248;
    border-radius: 8px;
    padding: 2px 8px;
    font-size: 8pt;
}
QLabel#StatusLine {
    background-color: transparent;
    color: #64748B;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 3px 8px;
    font-size: 8.2pt;
    min-height: 22px;
}
QLabel#StatusLine[tone="info"] {
    background-color: #13253B;
    color: #93C5FD;
    border: 1px solid #254B75;
}
QLabel#StatusLine[tone="success"] {
    background-color: #0F2922;
    color: #6EE7B7;
    border: 1px solid #1E5A49;
}
QLabel#StatusLine[tone="error"] {
    background-color: #2A161A;
    color: #FCA5A5;
    border: 1px solid #5B232C;
}
QLabel#ErrorBanner {
    background-color: #2A161A;
    color: #FCA5A5;
    border: 1px solid #5B232C;
    border-radius: 8px;
    padding: 8px 10px;
    font-size: 8.8pt;
}
QFrame#PreviewFrame {
    background-color: #080B12;
    border: 1px solid #1E293B;
    border-radius: 10px;
}
QPushButton#IconBtn {
    background: transparent;
    color: #94A3B8;
    border: 1px solid transparent;
    border-radius: 7px;
    font-size: 11pt;
    min-width: 28px;
    max-width: 28px;
    min-height: 28px;
    max-height: 28px;
}
QPushButton#IconBtn:hover {
    background-color: #1E293B;
    color: #F8FAFC;
}
QPushButton#IconBtn:focus {
    border: 1px solid #60A5FA;
}
QPushButton#ActionPrimary {
    background-color: #2563EB;
    color: #FFFFFF;
    border: 1px solid #3B82F6;
    border-radius: 9px;
    padding: 6px 12px;
    font-size: 8.8pt;
    font-weight: 600;
}
QPushButton#ActionPrimary:hover {
    background-color: #3B82F6;
}
QPushButton#ActionPrimary:pressed {
    background-color: #1D4ED8;
}
QPushButton#ActionBtn {
    background-color: #161E2E;
    color: #E2E8F0;
    border: 1px solid #26334A;
    border-radius: 9px;
    padding: 6px 10px;
    font-size: 8.6pt;
    font-weight: 500;
}
QPushButton#ActionBtn:hover {
    background-color: #1E293E;
    border-color: #3B4F72;
    color: #FFFFFF;
}
QPushButton#ActionBtn:pressed {
    background-color: #0F172A;
}
QPushButton#ActionBtn:focus, QPushButton#ActionPrimary:focus, QPushButton#ChipBtn:focus {
    border: 1px solid #60A5FA;
}
QPushButton#ChipBtn {
    background-color: #111827;
    color: #CBD5E1;
    border: 1px solid #243044;
    border-radius: 12px;
    padding: 4px 10px;
    font-size: 8.2pt;
    font-weight: 500;
}
QPushButton#ChipBtn:hover {
    background-color: #1E293B;
    color: #F8FAFC;
    border-color: #475569;
}
QTextBrowser#AnswerView {
    background-color: #101623;
    color: #E2E8F0;
    border: 1px solid #1F2B40;
    border-radius: 10px;
    padding: 10px;
    font-family: "Segoe UI Variable", "Segoe UI", sans-serif;
    font-size: 9.2pt;
    selection-background-color: #2563EB;
}
QLineEdit#AskInput {
    background-color: #0F1522;
    color: #F8FAFC;
    border: 1px solid #26334A;
    border-radius: 10px;
    padding: 7px 10px;
    font-size: 9pt;
    font-family: "Segoe UI Variable", "Segoe UI", sans-serif;
}
QLineEdit#AskInput:focus {
    border: 1px solid #60A5FA;
}
QScrollBar:horizontal {
    background: transparent;
    height: 6px;
    margin: 0 4px;
}
QScrollBar::handle:horizontal {
    background: #334155;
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
    background: #334155;
    border-radius: 3px;
    min-height: 24px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
"""


class ResultPanel(QWidget):
    """Floating draggable Circle-to-Search answer sheet anchored near the selection."""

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
        self._history: list[tuple[str, str]] = []
        self._pending_prompt: str | None = None
        self._workers: set[_WorkerThread] = set()
        self._closed = False
        self._drag_offset: QPoint | None = None
        self._dots = 0

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setFixedWidth(460)
        self.setStyleSheet(_SHEET_STYLESHEET)

        self._loading_timer = QTimer(self)
        self._loading_timer.timeout.connect(self._tick_loading)
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self._hide_toast)

        self._build_ui()
        self.adjustSize()
        self._position_near(anchor_global)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)

        root = QWidget()
        root.setObjectName("RootContainer")
        shadow = QGraphicsDropShadowEffect(root)
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 10)
        shadow.setColor(QColor(0, 0, 0, 150))
        root.setGraphicsEffect(shadow)
        outer.addWidget(root)

        layout = QVBoxLayout(root)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(10)

        # Header (draggable)
        header = QHBoxLayout()
        header.setSpacing(8)
        ring = QLabel("◉")
        ring.setStyleSheet("color: #818CF8; font-size: 13pt; font-weight: bold;")
        header.addWidget(ring)

        title = QLabel("Circle to Search")
        title.setObjectName("TitleLabel")
        header.addWidget(title)

        header.addStretch(1)

        dim_pill = QLabel(f"{self._image.width} × {self._image.height}")
        dim_pill.setObjectName("MetaPill")
        header.addWidget(dim_pill)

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
        scaled = pix.scaled(364, 140, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        thumb.setPixmap(scaled)
        thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pf_layout.addWidget(thumb)
        layout.addWidget(preview_frame)

        # Primary Action Strip
        actions = QHBoxLayout()
        actions.setSpacing(6)

        self._lens_btn = QPushButton("Google Lens")
        self._lens_btn.setObjectName("ActionPrimary")
        self._lens_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._lens_btn.setToolTip("Copy image to clipboard and open Google Lens")
        self._lens_btn.clicked.connect(self._open_google_lens)
        actions.addWidget(self._lens_btn)

        self._ocr_btn = QPushButton("Copy Text")
        self._ocr_btn.setObjectName("ActionBtn")
        self._ocr_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._ocr_btn.setToolTip("Offline Windows OCR — extract and copy text")
        self._ocr_btn.clicked.connect(lambda: self._run_ocr(open_search=False))
        actions.addWidget(self._ocr_btn)

        self._search_btn = QPushButton("Search")
        self._search_btn.setObjectName("ActionBtn")
        self._search_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._search_btn.setToolTip("Extract text and search on Google")
        self._search_btn.clicked.connect(lambda: self._run_ocr(open_search=True))
        actions.addWidget(self._search_btn)

        save_btn = QPushButton("Save")
        save_btn.setObjectName("ActionBtn")
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setToolTip("Save cropped image as PNG")
        save_btn.clicked.connect(self._save_image)
        actions.addWidget(save_btn)

        copy_img_btn = QPushButton("Copy Img")
        copy_img_btn.setObjectName("ActionBtn")
        copy_img_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        copy_img_btn.setToolTip("Copy cropped image to clipboard")
        copy_img_btn.clicked.connect(self._copy_image_only)
        actions.addWidget(copy_img_btn)

        layout.addLayout(actions)

        # Reserved slim status bar (never overlaps or shifts layout)
        self._toast = QLabel("Tip: Click Copy Text (offline OCR) or Google Lens.")
        self._toast.setObjectName("StatusLine")
        self._toast.setProperty("tone", "idle")
        self._toast.setWordWrap(False)
        self._toast.setFixedHeight(26)
        layout.addWidget(self._toast)

        # AI Quick Chips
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
        layout.addLayout(chips)

        # Answer / OCR area
        self._answer_view = QTextBrowser()
        self._answer_view.setObjectName("AnswerView")
        self._answer_view.setOpenExternalLinks(True)
        self._answer_view.setMinimumHeight(110)
        self._answer_view.setMaximumHeight(260)
        self._answer_view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout.addWidget(self._answer_view)

        # Error / Settings recovery row (stacked cleanly so long URLs never clip buttons)
        self._error_box = QWidget()
        self._error_box.setObjectName("ErrorBox")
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
        layout.addWidget(self._error_box)

        # Sources row (Gemini Search Grounding citations)
        self._sources_scroll = QScrollArea()
        self._sources_scroll.setWidgetResizable(True)
        self._sources_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._sources_scroll.setFixedHeight(34)
        self._sources_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._sources_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._sources_scroll.setStyleSheet("background: transparent;")
        self._sources_inner = QWidget()
        self._sources_inner.setStyleSheet("background: transparent;")
        self._sources_layout = QHBoxLayout(self._sources_inner)
        self._sources_layout.setContentsMargins(0, 0, 0, 0)
        self._sources_layout.setSpacing(6)
        self._sources_scroll.setWidget(self._sources_inner)
        self._sources_scroll.hide()
        layout.addWidget(self._sources_scroll)

        # Follow-up input row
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
        layout.addLayout(ask_row)

        # Initial content state
        if self._cfg.has_ai_ready() and self._cfg.auto_analyze:
            self._ask_ai(
                "Identify and explain what is in this selection concisely.",
                reset_history=True,
            )
        elif not self._cfg.has_ai_ready():
            self._answer_view.setHtml(
                '<div style="color:#94A3B8;line-height:1.45;">'
                '<b style="color:#E2E8F0;">Ready to search.</b> '
                'Click <b>Google Lens</b>, <b>Copy Text</b> (offline OCR), or <b>Save</b> right now.<br><br>'
                'Want instant AI answers inside this popup? Open <b>Settings</b> (⚙) and add a '
                'free <b>Gemini API key</b> (or OpenAI / Ollama endpoint).'
                '</div>'
            )
        else:
            self._answer_view.setHtml(
                '<div style="color:#94A3B8;">Pick a chip above or ask a question below to analyze this selection.</div>'
            )

    def update_config(self, cfg: AppConfig) -> None:
        self._cfg = cfg
        if cfg.has_ai_ready() and self._error_box.isVisible():
            self._error_box.hide()

    def _position_near(self, anchor_global: QPoint) -> None:
        screen = QGuiApplication.screenAt(anchor_global) or QGuiApplication.primaryScreen()
        if screen is None:
            self.move(anchor_global)
            return
        avail = screen.availableGeometry()
        w = self.width()
        h = max(self.sizeHint().height(), 420)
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
        self._toast.setText("Tip: Click Copy Text (offline OCR) or Google Lens.")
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
            self._show_toast(f"Saved to {Path(file_path).name}")
        except OSError as exc:
            self._show_toast(f"Could not save file: {exc}", 4500)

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
        if self._ocr_text is not None:
            self._handle_ocr_result(self._ocr_text, open_search)
            return

        self._ocr_btn.setEnabled(False)
        self._search_btn.setEnabled(False)
        self._show_toast("Reading text with offline Windows OCR…", 10000)

        def _done(text_obj: object) -> None:
            self._ocr_btn.setEnabled(True)
            self._search_btn.setEnabled(True)
            text = str(text_obj or "").strip()
            self._ocr_text = text
            self._handle_ocr_result(text, open_search)

        def _fail(msg: str) -> None:
            self._ocr_btn.setEnabled(True)
            self._search_btn.setEnabled(True)
            self._show_toast(f"OCR failed: {msg}", 4500, tone="error")

        self._start_worker(lambda: run_windows_ocr(self._image), _done, _fail)

    def _handle_ocr_result(self, text: str, open_search: bool) -> None:
        if not text:
            self._show_toast("No readable text found in this selection.")
            return
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(text)
        if not self._history:
            self._answer_view.setLineWrapMode(QTextBrowser.LineWrapMode.NoWrap)
            self._answer_view.setHtml(
                '<div style="color:#94A3B8;font-size:8pt;margin-bottom:6px;">Extracted text (copied with indentation):</div>'
                '<pre style="color:#F1F5F9;font-family:Consolas,\'Cascadia Mono\',monospace;'
                'font-size:8.8pt;margin:0;">'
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
                    '<div style="color:#94A3B8;">Could not get an AI response. You can still use <b>Google Lens</b> or <b>Copy Text</b> above.</div>'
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
            f'<div style="color:#93C5FD;font-weight:500;">Analyzing selection{dots}</div>'
        )

    def _render_conversation(self, citations: list[Citation]) -> None:
        self._answer_view.setLineWrapMode(QTextBrowser.LineWrapMode.WidgetWidth)
        if len(self._history) == 1:
            html_body = _markdown_to_safe_html(self._history[0][1])
        else:
            blocks: list[str] = []
            for idx, (q, a) in enumerate(self._history):
                if idx > 0:
                    blocks.append(
                        f'<div style="color:#93C5FD;font-weight:600;margin-top:10px;padding-top:8px;'
                        f'border-top:1px solid #1E293B;">You: {html.escape(q)}</div>'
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

    def closeEvent(self, event) -> None:  # noqa: N802
        self._closed = True
        self._loading_timer.stop()
        self._toast_timer.stop()
        super().closeEvent(event)
