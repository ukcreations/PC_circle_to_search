from __future__ import annotations

import base64
import json
import statistics
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from capture import pil_to_png_bytes


_SCRIPT_PATH = Path(__file__).resolve().parent / "win_ocr.ps1"
_RAPID_LOCK = threading.Lock()
_RAPID_ENGINE: Any = None
_RAPID_UNAVAILABLE = False


@dataclass(frozen=True)
class OcrWord:
    text: str
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def center_y(self) -> float:
        return self.y + self.h * 0.5


def _get_rapid_ocr() -> Any | None:
    """Lazy-load and cache the offline RapidOCR (PP-OCRv4) engine safely."""
    global _RAPID_ENGINE, _RAPID_UNAVAILABLE
    if _RAPID_UNAVAILABLE:
        return None
    if _RAPID_ENGINE is not None:
        return _RAPID_ENGINE
    with _RAPID_LOCK:
        if _RAPID_ENGINE is not None:
            return _RAPID_ENGINE
        if _RAPID_UNAVAILABLE:
            return None
        try:
            from rapidocr_onnxruntime import RapidOCR

            _RAPID_ENGINE = RapidOCR(
                det_db_thresh=0.2,
                det_db_box_thresh=0.35,
                det_db_unclip_ratio=1.6,
                use_angle_cls=False,
            )
            return _RAPID_ENGINE
        except Exception:
            _RAPID_UNAVAILABLE = True
            return None


def _sample_border_color(img: Image.Image) -> tuple[int, int, int]:
    w, h = img.size
    pts = [
        (0, 0),
        (w - 1, 0),
        (0, h - 1),
        (w - 1, h - 1),
        (w // 2, 0),
        (w // 2, h - 1),
    ]
    samples = [img.getpixel(p) for p in pts]
    r = int(statistics.median(s[0] for s in samples))
    g = int(statistics.median(s[1] for s in samples))
    b = int(statistics.median(s[2] for s in samples))
    return (r, g, b)


def reconstruct_layout_text(lines_data: list[dict[str, Any]]) -> str:
    """Rebuild multi-line text preserving line breaks, leading indentation, and column gaps."""
    words: list[OcrWord] = []
    for line in lines_data:
        if not isinstance(line, dict):
            continue
        for w in line.get("words") or []:
            if not isinstance(w, dict):
                continue
            text = str(w.get("text") or "").strip()
            if not text:
                continue
            try:
                words.append(
                    OcrWord(
                        text=text,
                        x=float(w.get("x", 0.0)),
                        y=float(w.get("y", 0.0)),
                        w=max(1.0, float(w.get("w", 1.0))),
                        h=max(1.0, float(w.get("h", 1.0))),
                    )
                )
            except (TypeError, ValueError):
                continue

    if not words:
        return ""

    heights = [w.h for w in words]
    median_h = statistics.median(heights) if heights else 14.0
    # Prefer longer segments/lines for an accurate average character width
    char_widths = [w.w / len(w.text) for w in words if len(w.text) >= 4]
    if not char_widths:
        char_widths = [w.w / len(w.text) for w in words if len(w.text) >= 2]
    if not char_widths:
        char_widths = [w.w / len(w.text) for w in words]
    char_w = max(1.0, statistics.median(char_widths)) if char_widths else max(1.0, median_h * 0.55)

    # Group words into visual rows by vertical center
    sorted_words = sorted(words, key=lambda item: (item.center_y, item.x))
    row_tol = max(4.0, median_h * 0.55)
    rows: list[list[OcrWord]] = []
    row_centers: list[float] = []

    for word in sorted_words:
        best_idx = -1
        best_dist = row_tol + 1.0
        for idx, rcy in enumerate(row_centers):
            dist = abs(word.center_y - rcy)
            if dist <= row_tol and dist < best_dist:
                best_dist = dist
                best_idx = idx
        if best_idx >= 0:
            rows[best_idx].append(word)
            row_centers[best_idx] = sum(item.center_y for item in rows[best_idx]) / len(rows[best_idx])
        else:
            rows.append([word])
            row_centers.append(word.center_y)

    # Sort rows top-to-bottom and segments left-to-right
    ordered_rows: list[tuple[float, list[OcrWord]]] = [
        (rcy, sorted(row, key=lambda item: item.x))
        for rcy, row in sorted(zip(row_centers, rows), key=lambda pair: pair[0])
    ]

    base_left = min(word.x for _rcy, row in ordered_rows for word in row)

    deltas = [
        ordered_rows[i + 1][0] - ordered_rows[i][0]
        for i in range(len(ordered_rows) - 1)
        if ordered_rows[i + 1][0] - ordered_rows[i][0] > median_h * 0.6
    ]
    normal_step = statistics.median(deltas) if deltas else median_h * 1.45
    blank_threshold = max(median_h * 1.95, normal_step * 1.55)

    out_lines: list[str] = []
    prev_cy: float | None = None
    for rcy, row in ordered_rows:
        if prev_cy is not None:
            dy = rcy - prev_cy
            if dy >= blank_threshold and normal_step > 0:
                extra_blanks = min(3, max(1, int(round(dy / normal_step)) - 1))
                out_lines.extend([""] * extra_blanks)
        prev_cy = rcy

        indent_px = row[0].x - base_left
        if indent_px >= char_w * 0.6:
            leading_spaces = max(1, int(round(indent_px / char_w)))
        else:
            leading_spaces = 0

        parts: list[str] = [" " * leading_spaces] if leading_spaces else []
        prev_word: OcrWord | None = None
        for word in row:
            if prev_word is not None:
                gap_px = word.x - prev_word.right
                if gap_px >= char_w * 2.2:
                    spaces = max(2, int(round(gap_px / char_w)))
                    parts.append(" " * spaces)
                else:
                    parts.append(" ")
            parts.append(word.text)
            prev_word = word
        out_lines.append("".join(parts).rstrip())

    return "\n".join(out_lines)


def _run_rapid_ocr(image: Image.Image) -> str | None:
    engine = _get_rapid_ocr()
    if engine is None:
        return None

    import numpy as np

    rgb = image.convert("RGB")
    bg = _sample_border_color(rgb)
    # Border padding prevents detector clipping lines close to selection edges
    padded = ImageOps.expand(rgb, border=24, fill=bg)
    arr = np.array(padded)
    results, _ = engine(arr)
    if not results:
        return ""

    lines_data: list[dict[str, Any]] = []
    for item in results:
        box, text, score = item
        if score is not None and float(score) < 0.35:
            continue
        clean = str(text or "").strip()
        if not clean:
            continue
        xs = [float(pt[0]) for pt in box]
        ys = [float(pt[1]) for pt in box]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        lines_data.append(
            {
                "words": [
                    {
                        "text": clean,
                        "x": min_x,
                        "y": min_y,
                        "w": max(1.0, max_x - min_x),
                        "h": max(1.0, max_y - min_y),
                    }
                ]
            }
        )

    return reconstruct_layout_text(lines_data)


def _run_winrt_ocr_fallback(image: Image.Image) -> str:
    work_img = image.convert("RGB")
    min_dim = min(work_img.width, work_img.height)
    if min_dim < 180:
        scale = min(3.0, 220.0 / max(1, min_dim))
        work_img = work_img.resize(
            (int(work_img.width * scale), int(work_img.height * scale)),
            Image.Resampling.LANCZOS,
        )

    b64_png = base64.b64encode(pil_to_png_bytes(work_img)).decode("ascii")
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(_SCRIPT_PATH),
        ],
        input=b64_png,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
        creationflags=creation_flags,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "Unknown OCR error").strip()
        raise RuntimeError(f"Windows OCR failed: {err}")

    raw_out = proc.stdout.strip()
    if not raw_out:
        return ""

    try:
        payload = json.loads(raw_out)
    except json.JSONDecodeError:
        return raw_out

    if isinstance(payload, dict):
        lines = payload.get("lines")
        if isinstance(lines, list) and lines:
            reconstructed = reconstruct_layout_text(lines)
            if reconstructed:
                return reconstructed
        return str(payload.get("raw_text") or "").strip()

    return raw_out


def run_windows_ocr(image: Image.Image) -> str:
    """Offline OCR preserving lines and indentation (RapidOCR PP-OCRv4 with WinRT fallback)."""
    rapid_res = _run_rapid_ocr(image)
    if rapid_res is not None:
        return rapid_res
    return _run_winrt_ocr_fallback(image)
