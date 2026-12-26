from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from config import AppConfig, DEFAULT_MODEL_BY_PROVIDER, save_config
from hotkey import parse_hotkey
from tray import create_halo_icon


_DIALOG_STYLE = """
QDialog {
    background-color: #0D111A;
    color: #E2E8F0;
    font-family: "Segoe UI Variable", "Segoe UI", sans-serif;
}
QLabel {
    color: #CBD5E1;
    font-size: 9.2pt;
}
QLabel#HeaderTitle {
    color: #F8FAFC;
    font-size: 13pt;
    font-weight: 600;
}
QLabel#MutedNote {
    color: #94A3B8;
    font-size: 8.3pt;
}
QLineEdit, QComboBox {
    background-color: #141B29;
    color: #F8FAFC;
    border: 1px solid #27344A;
    border-radius: 8px;
    padding: 6px 10px;
    font-size: 9.2pt;
}
QLineEdit:focus, QComboBox:focus {
    border: 1px solid #60A5FA;
}
QComboBox QAbstractItemView {
    background-color: #141B29;
    color: #F8FAFC;
    border: 1px solid #27344A;
    selection-background-color: #2563EB;
}
QCheckBox {
    color: #E2E8F0;
    spacing: 8px;
    font-size: 9.2pt;
}
QPushButton#PrimaryBtn {
    background-color: #2563EB;
    color: #FFFFFF;
    border: 1px solid #3B82F6;
    border-radius: 8px;
    padding: 7px 18px;
    font-weight: 600;
}
QPushButton#PrimaryBtn:hover {
    background-color: #3B82F6;
}
QPushButton#SecondaryBtn {
    background-color: #161F30;
    color: #E2E8F0;
    border: 1px solid #27344A;
    border-radius: 8px;
    padding: 7px 16px;
}
QPushButton#SecondaryBtn:hover {
    background-color: #1F2B42;
}
"""


def _startup_shortcut_path() -> Path:
    appdata = os.environ.get("APPDATA", "")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "CircleToSearch.vbs"


def is_startup_enabled() -> bool:
    return _startup_shortcut_path().exists()


def set_startup_enabled(enabled: bool) -> None:
    link = _startup_shortcut_path()
    if enabled:
        app_dir = Path(__file__).resolve().parent
        escaped_dir = str(app_dir).replace('"', '""')
        vbs = (
            'Set fso = CreateObject("Scripting.FileSystemObject")\n'
            f'appDir = "{escaped_dir}"\n'
            'pythonw = appDir & "\\.venv\\Scripts\\pythonw.exe"\n'
            'script = appDir & "\\main.py"\n'
            'If fso.FileExists(pythonw) Then\n'
            '    CreateObject("WScript.Shell").Run """" & pythonw & """ """ & script & """", 0, False\n'
            'Else\n'
            '    CreateObject("WScript.Shell").Run "pythonw """ & script & """", 0, False\n'
            'End If\n'
        )
        link.parent.mkdir(parents=True, exist_ok=True)
        link.write_text(vbs, encoding="utf-8")
    else:
        if link.exists():
            try:
                link.unlink()
            except OSError:
                pass


class SettingsDialog(QDialog):
    config_saved = Signal(object)

    def __init__(self, cfg: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self._cfg = AppConfig(**cfg.to_dict())
        self.setWindowTitle("Circle to Search — Settings")
        self.setWindowIcon(create_halo_icon(64))
        self.setMinimumWidth(450)
        self.setStyleSheet(_DIALOG_STYLE)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(14)

        header = QLabel("Circle to Search Settings")
        header.setObjectName("HeaderTitle")
        root.addWidget(header)

        subtitle = QLabel("Configure your global hotkey, AI visual model, and overlay defaults.")
        subtitle.setObjectName("MutedNote")
        root.addWidget(subtitle)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(11)

        self._hotkey_edit = QLineEdit(self._cfg.hotkey)
        self._hotkey_edit.setPlaceholderText("e.g. Ctrl+Shift+Space or Alt+Shift+S")
        form.addRow("Global hotkey:", self._hotkey_edit)

        self._mode_combo = QComboBox()
        self._mode_combo.addItem("Freehand Circle (Shift for Box)", "circle")
        self._mode_combo.addItem("Box Drag (Shift for Circle)", "box")
        idx = self._mode_combo.findData(self._cfg.default_mode)
        if idx >= 0:
            self._mode_combo.setCurrentIndex(idx)
        form.addRow("Default mode:", self._mode_combo)

        self._provider_combo = QComboBox()
        self._provider_combo.addItem("Gemini (Google Search Grounding)", "gemini")
        self._provider_combo.addItem("OpenAI Vision", "openai")
        self._provider_combo.addItem("Custom / Ollama (OpenAI-compatible)", "custom")
        self._provider_combo.addItem("Disabled (Lens + Offline OCR only)", "disabled")
        p_idx = self._provider_combo.findData(self._cfg.provider)
        if p_idx >= 0:
            self._provider_combo.setCurrentIndex(p_idx)
        self._provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        form.addRow("AI provider:", self._provider_combo)

        self._base_url_edit = QLineEdit(self._cfg.custom_base_url)
        self._base_url_edit.setPlaceholderText("http://localhost:11434/v1")
        self._base_url_label = QLabel("Base URL:")
        form.addRow(self._base_url_label, self._base_url_edit)

        self._api_key_edit = QLineEdit()
        self._api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._api_key_edit.setPlaceholderText("Paste API key (stored locally in AppData)")
        self._api_key_label = QLabel("API key:")
        form.addRow(self._api_key_label, self._api_key_edit)

        self._model_edit = QLineEdit(self._cfg.model)
        self._model_label = QLabel("Model:")
        form.addRow(self._model_label, self._model_edit)

        root.addLayout(form)

        self._grounding_chk = QCheckBox("Enable Google Search grounding && source links (Gemini)")
        self._grounding_chk.setChecked(self._cfg.use_grounding)
        root.addWidget(self._grounding_chk)

        self._auto_chk = QCheckBox("Automatically analyze selection when popup opens")
        self._auto_chk.setChecked(self._cfg.auto_analyze)
        root.addWidget(self._auto_chk)

        self._hint_chk = QCheckBox("Show mode hint pill on screen overlay")
        self._hint_chk.setChecked(self._cfg.show_overlay_hint)
        root.addWidget(self._hint_chk)

        self._startup_chk = QCheckBox("Launch silently when Windows starts")
        self._startup_chk.setChecked(is_startup_enabled())
        root.addWidget(self._startup_chk)

        note = QLabel(
            "Privacy: screenshots are never uploaded to third-party file hosts. "
            "Google Lens copies the image to your clipboard so you paste it yourself. "
            "API keys are also read from GEMINI_API_KEY / OPENAI_API_KEY env vars if blank."
        )
        note.setObjectName("MutedNote")
        note.setWordWrap(True)
        root.addWidget(note)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.setObjectName("SecondaryBtn")
        cancel_btn.clicked.connect(self.reject)
        btns.addWidget(cancel_btn)

        save_btn = QPushButton("Save Settings")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self._save)
        btns.addWidget(save_btn)
        root.addLayout(btns)

        self._sync_provider_fields(initial=True)

    def _on_provider_changed(self) -> None:
        self._sync_provider_fields(initial=False)

    def _sync_provider_fields(self, initial: bool) -> None:
        provider = self._provider_combo.currentData()
        is_gemini = provider == "gemini"
        is_openai = provider == "openai"
        is_custom = provider == "custom"
        is_disabled = provider == "disabled"

        self._base_url_label.setVisible(is_custom)
        self._base_url_edit.setVisible(is_custom)
        self._api_key_label.setVisible(not is_disabled)
        self._api_key_edit.setVisible(not is_disabled)
        self._model_label.setVisible(not is_disabled)
        self._model_edit.setVisible(not is_disabled)
        self._grounding_chk.setVisible(is_gemini)

        if is_gemini:
            self._api_key_edit.setText(self._cfg.gemini_api_key)
        elif is_openai:
            self._api_key_edit.setText(self._cfg.openai_api_key)
        elif is_custom:
            self._api_key_edit.setText(self._cfg.custom_api_key)

        if not initial:
            self._model_edit.setText(DEFAULT_MODEL_BY_PROVIDER.get(provider, ""))

    def _save(self) -> None:
        hotkey = self._hotkey_edit.text().strip()
        try:
            parse_hotkey(hotkey)
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid Hotkey", str(exc))
            return

        provider = self._provider_combo.currentData()
        key_val = self._api_key_edit.text().strip()

        self._cfg.hotkey = hotkey
        self._cfg.default_mode = self._mode_combo.currentData()
        self._cfg.provider = provider
        if provider == "gemini":
            self._cfg.gemini_api_key = key_val
        elif provider == "openai":
            self._cfg.openai_api_key = key_val
        elif provider == "custom":
            self._cfg.custom_api_key = key_val
        self._cfg.custom_base_url = self._base_url_edit.text().strip() or "http://localhost:11434/v1"
        self._cfg.model = self._model_edit.text().strip()
        self._cfg.use_grounding = self._grounding_chk.isChecked()
        self._cfg.auto_analyze = self._auto_chk.isChecked()
        self._cfg.show_overlay_hint = self._hint_chk.isChecked()

        save_config(self._cfg)
        set_startup_enabled(self._startup_chk.isChecked())

        self.config_saved.emit(self._cfg)
        self.accept()
