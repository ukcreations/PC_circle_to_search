from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


APP_NAME = "Circle to Search"
CONFIG_DIR = Path(os.environ.get("APPDATA", Path.home())) / "CircleToSearch"
CONFIG_PATH = CONFIG_DIR / "config.json"

DEFAULT_MODEL_BY_PROVIDER = {
    "gemini": "gemini-flash-lite-latest",
    "openai": "gpt-4o-mini",
    "custom": "llava",
    "disabled": "",
}


@dataclass
class AppConfig:
    hotkey: str = "Ctrl+Shift+Space"
    provider: str = "gemini"  # "gemini" | "openai" | "custom" | "disabled"
    gemini_api_key: str = ""
    openai_api_key: str = ""
    custom_api_key: str = ""
    custom_base_url: str = "http://localhost:11434/v1"
    model: str = "gemini-flash-lite-latest"
    use_grounding: bool = False
    auto_analyze: bool = True
    default_mode: str = "circle"  # "circle" | "box"
    show_overlay_hint: bool = True

    def effective_api_key(self) -> str:
        if self.provider == "gemini":
            return self.gemini_api_key.strip() or os.environ.get("GEMINI_API_KEY", "").strip()
        if self.provider == "openai":
            return self.openai_api_key.strip() or os.environ.get("OPENAI_API_KEY", "").strip()
        if self.provider == "custom":
            return self.custom_api_key.strip()
        return ""

    def has_ai_ready(self) -> bool:
        if self.provider == "disabled":
            return False
        if self.provider == "custom":
            return bool(self.custom_base_url.strip() and self.model.strip())
        return bool(self.effective_api_key())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_config(path: Path = CONFIG_PATH) -> AppConfig:
    if not path.exists():
        return AppConfig()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return AppConfig()
        valid_fields = set(AppConfig.__dataclass_fields__.keys())
        filtered = {k: v for k, v in raw.items() if k in valid_fields}
        return AppConfig(**filtered)
    except (OSError, json.JSONDecodeError, TypeError):
        return AppConfig()


def save_config(cfg: AppConfig, path: Path = CONFIG_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg.to_dict(), indent=2), encoding="utf-8")
    tmp.replace(path)
