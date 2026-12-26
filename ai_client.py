from __future__ import annotations

import base64
import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from PIL import Image

from capture import pil_to_png_bytes
from config import AppConfig


SYSTEM_INSTRUCTION = (
    "You are Circle to Search, an ultra-fast visual assistant on a user's laptop. "
    "Examine the cropped screen region carefully. Identify objects, products, UI elements, "
    "people, landmarks, code, equations, or text clearly and concisely. "
    "Lead with the direct answer in 1-2 short sentences, then use brief bullet points if helpful. "
    "If the user asks to translate, preserve formatting and give the translation cleanly. "
    "Avoid filler introductions."
)


@dataclass
class Citation:
    title: str
    url: str


@dataclass
class AIResponse:
    text: str
    citations: list[Citation] = field(default_factory=list)


def _prepare_png_b64(image: Image.Image, max_side: int = 1600) -> str:
    work = image.convert("RGB")
    if max(work.width, work.height) > max_side:
        ratio = max_side / float(max(work.width, work.height))
        work = work.resize(
            (max(1, int(work.width * ratio)), max(1, int(work.height * ratio))),
            Image.Resampling.LANCZOS,
        )
    return base64.b64encode(pil_to_png_bytes(work)).decode("ascii")


def _http_post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: int = 45) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        detail = _extract_error_message(body) or f"HTTP {exc.code}: {exc.reason}"
        raise RuntimeError(detail) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Network error: {exc.reason}") from exc


def _extract_error_message(body: str) -> str:
    if not body:
        return ""
    try:
        parsed = json.loads(body)
        err = parsed.get("error")
        if isinstance(err, dict):
            return str(err.get("message") or "").strip()
        if isinstance(err, str):
            return err.strip()
    except json.JSONDecodeError:
        pass
    return body[:260].strip()


def parse_gemini_response(data: dict[str, Any]) -> AIResponse:
    candidates = data.get("candidates") or []
    if not candidates:
        raise RuntimeError("No response returned by Gemini. The image may have been blocked or empty.")

    cand = candidates[0]
    parts = (cand.get("content") or {}).get("parts") or []
    texts = [p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text")]
    full_text = "\n".join(texts).strip()
    if not full_text:
        reason = cand.get("finishReason", "EMPTY")
        raise RuntimeError(f"Gemini returned an empty answer (reason: {reason}).")

    citations: list[Citation] = []
    seen_urls: set[str] = set()
    grounding = cand.get("groundingMetadata") or {}
    for chunk in grounding.get("groundingChunks") or []:
        web = chunk.get("web") if isinstance(chunk, dict) else None
        if not isinstance(web, dict):
            continue
        url = str(web.get("uri") or "").strip()
        if not url or url in seen_urls or not url.startswith(("http://", "https://")):
            continue
        seen_urls.add(url)
        title = str(web.get("title") or urllib.parse.urlparse(url).netloc or url).strip()
        citations.append(Citation(title=title, url=url))

    return AIResponse(text=full_text, citations=citations[:6])


def parse_openai_response(data: dict[str, Any]) -> AIResponse:
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError("No choices returned by the AI endpoint.")
    msg = choices[0].get("message") or {}
    content = msg.get("content")
    if isinstance(content, list):
        text = "\n".join(str(item.get("text", "")) for item in content if isinstance(item, dict)).strip()
    else:
        text = str(content or "").strip()
    if not text:
        raise RuntimeError("The AI model returned an empty answer.")
    return AIResponse(text=text, citations=[])


def analyze_selection(
    cfg: AppConfig,
    image: Image.Image,
    prompt: str,
    history: list[tuple[str, str]] | None = None,
) -> AIResponse:
    """Analyze the cropped image (with optional follow-up history) via configured provider."""
    if cfg.provider == "disabled":
        raise RuntimeError("AI lookup is disabled in Settings. Add an API key to enable it.")

    img_b64 = _prepare_png_b64(image)
    history = history or []

    if cfg.provider == "gemini":
        api_key = cfg.effective_api_key()
        if not api_key:
            raise RuntimeError("No Gemini API key configured. Open Settings to add one.")
        model = (cfg.model or "gemini-flash-latest").strip()
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{urllib.parse.quote(model, safe='')}:generateContent"
        )

        contents: list[dict[str, Any]] = []
        if not history:
            contents.append(
                {
                    "role": "user",
                    "parts": [
                        {"inline_data": {"mime_type": "image/png", "data": img_b64}},
                        {"text": prompt},
                    ],
                }
            )
        else:
            # First turn always anchors the image so follow-ups retain full visual context
            first_user, first_model = history[0]
            contents.append(
                {
                    "role": "user",
                    "parts": [
                        {"inline_data": {"mime_type": "image/png", "data": img_b64}},
                        {"text": first_user},
                    ],
                }
            )
            contents.append({"role": "model", "parts": [{"text": first_model}]})
            for u_msg, m_msg in history[1:]:
                contents.append({"role": "user", "parts": [{"text": u_msg}]})
                contents.append({"role": "model", "parts": [{"text": m_msg}]})
            contents.append({"role": "user", "parts": [{"text": prompt}]})

        payload: dict[str, Any] = {
            "system_instruction": {"parts": [{"text": SYSTEM_INSTRUCTION}]},
            "contents": contents,
        }
        if cfg.use_grounding:
            payload["tools"] = [{"google_search": {}}]

        resp = _http_post_json(url, payload, headers={"x-goog-api-key": api_key})
        return parse_gemini_response(resp)

    if cfg.provider in ("openai", "custom"):
        if cfg.provider == "openai":
            base_url = "https://api.openai.com/v1"
            api_key = cfg.effective_api_key()
            if not api_key:
                raise RuntimeError("No OpenAI API key configured. Open Settings to add one.")
            model = (cfg.model or "gpt-4o-mini").strip()
        else:
            base_url = (cfg.custom_base_url or "http://localhost:11434/v1").strip().rstrip("/")
            api_key = cfg.effective_api_key()
            model = (cfg.model or "llava").strip()

        url = f"{base_url}/chat/completions"
        messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_INSTRUCTION}]
        data_url = f"data:image/png;base64,{img_b64}"

        if not history:
            messages.append(
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                }
            )
        else:
            first_user, first_model = history[0]
            messages.append(
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": first_user},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                }
            )
            messages.append({"role": "assistant", "content": first_model})
            for u_msg, m_msg in history[1:]:
                messages.append({"role": "user", "content": u_msg})
                messages.append({"role": "assistant", "content": m_msg})
            messages.append({"role": "user", "content": prompt})

        headers: dict[str, str] = {}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        payload = {"model": model, "messages": messages}
        resp = _http_post_json(url, payload, headers=headers)
        return parse_openai_response(resp)

    raise RuntimeError(f"Unsupported AI provider: {cfg.provider}")
