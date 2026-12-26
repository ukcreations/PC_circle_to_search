from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QPointF, QRect, QRectF
from PySide6.QtGui import QImage

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from unittest.mock import patch

from ai_client import _APIError, analyze_selection, parse_gemini_response, parse_openai_response
from capture import ScreenCapture, compute_bounding_box, crop_capture
from config import AppConfig, load_config, save_config
from hotkey import MOD_CONTROL, MOD_NOREPEAT, MOD_SHIFT, parse_hotkey
from ocr import reconstruct_layout_text, run_windows_ocr


class CoreTests(unittest.TestCase):
    def test_config_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "config.json"
            cfg = AppConfig(
                hotkey="Alt+Shift+S",
                provider="gemini",
                model="gemini-flash-latest",
                use_grounding=False,
                default_mode="box",
            )
            save_config(cfg, path)
            loaded = load_config(path)
            self.assertEqual(loaded.hotkey, "Alt+Shift+S")
            self.assertEqual(loaded.default_mode, "box")
            self.assertFalse(loaded.use_grounding)

    def test_parse_hotkey_valid_and_invalid(self) -> None:
        mods, vk = parse_hotkey("Ctrl+Shift+Space")
        self.assertEqual(mods, MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT)
        self.assertEqual(vk, 0x20)

        with self.assertRaises(ValueError):
            parse_hotkey("Space")  # missing modifier
        with self.assertRaises(ValueError):
            parse_hotkey("Ctrl+A+B")  # two primary keys
        with self.assertRaises(ValueError):
            parse_hotkey("")

    def test_bounding_box_and_crop_dpi(self) -> None:
        pts = [QPointF(100, 100), QPointF(220, 180), QPointF(140, 200)]
        box = compute_bounding_box(pts, max_width=1920, max_height=1080, padding=10)
        self.assertIsNotNone(box)
        assert box is not None
        self.assertEqual(box, QRectF(90, 90, 140, 120))

        # Tiny stroke should be ignored
        tiny = compute_bounding_box([QPointF(10, 10), QPointF(12, 12)], 1920, 1080, padding=0)
        self.assertIsNone(tiny)

        # Simulate 150% DPI scaling: 1500x900 pixels over 1000x600 logical rect
        img = Image.new("RGB", (1500, 900), color=(20, 40, 80))
        qimg = QImage(1500, 900, QImage.Format.Format_RGB888)
        cap = ScreenCapture(
            pil_image=img,
            qimage=qimg,
            virtual_rect=QRect(0, 0, 1000, 600),
            scale_x=1.5,
            scale_y=1.5,
        )
        cropped = crop_capture(cap, QRectF(100, 100, 200, 100))
        self.assertEqual(cropped.size, (300, 150))

    def test_gemini_retries_without_grounding_on_429(self) -> None:
        calls: list[dict] = []

        def fake_post(url, payload, headers, timeout=45):
            calls.append(dict(payload))
            if "tools" in payload:
                raise _APIError("You exceeded your current quota", status_code=429)
            return {"candidates": [{"content": {"parts": [{"text": "Fallback OK"}]}}]}

        cfg = AppConfig(provider="gemini", gemini_api_key="test-key", use_grounding=True)
        img = Image.new("RGB", (64, 64), (10, 20, 30))
        with patch("ai_client._http_post_json", side_effect=fake_post):
            res = analyze_selection(cfg, img, "Identify")

        self.assertEqual(res.text, "Fallback OK")
        self.assertEqual(len(calls), 2)
        self.assertIn("tools", calls[0])
        self.assertNotIn("tools", calls[1])

    def test_parse_gemini_and_openai_responses(self) -> None:
        gemini_payload = {
            "candidates": [
                {
                    "content": {"parts": [{"text": "That is the **Eiffel Tower** in Paris."}]},
                    "groundingMetadata": {
                        "groundingChunks": [
                            {"web": {"title": "Wikipedia", "uri": "https://en.wikipedia.org/wiki/Eiffel_Tower"}},
                            {"web": {"title": "Dup", "uri": "https://en.wikipedia.org/wiki/Eiffel_Tower"}},
                            {"web": {"title": "Bad", "uri": "javascript:alert(1)"}},
                        ]
                    },
                }
            ]
        }
        res = parse_gemini_response(gemini_payload)
        self.assertIn("Eiffel Tower", res.text)
        self.assertEqual(len(res.citations), 1)
        self.assertEqual(res.citations[0].title, "Wikipedia")

        openai_payload = {
            "choices": [{"message": {"content": "A clean screenshot of code."}}]
        }
        res2 = parse_openai_response(openai_payload)
        self.assertEqual(res2.text, "A clean screenshot of code.")

    def test_reconstruct_layout_preserves_indentation_and_columns(self) -> None:
        # 10px per char, 20px line height, 28px line step
        lines = [
            {
                "words": [
                    {"text": "def", "x": 50, "y": 10, "w": 30, "h": 18},
                    {"text": "greet(name):", "x": 90, "y": 10, "w": 120, "h": 18},
                ]
            },
            {
                "words": [
                    {"text": "if", "x": 90, "y": 38, "w": 20, "h": 18},
                    {"text": "name:", "x": 120, "y": 38, "w": 50, "h": 18},
                ]
            },
            {
                "words": [
                    {"text": "return", "x": 130, "y": 66, "w": 60, "h": 18},
                    {"text": "name", "x": 200, "y": 66, "w": 40, "h": 18},
                ]
            },
            # Intentional blank line before top-level return/comment
            {
                "words": [
                    {"text": "x", "x": 50, "y": 122, "w": 10, "h": 18},
                    {"text": "=", "x": 70, "y": 122, "w": 10, "h": 18},
                    {"text": "1", "x": 90, "y": 122, "w": 10, "h": 18},
                ]
            },
            # Split visual line on same Y as x = 1 (simulating OCR splitting distant comment)
            {
                "words": [
                    {"text": "#ok", "x": 160, "y": 122, "w": 30, "h": 18},
                ]
            },
        ]
        result = reconstruct_layout_text(lines)
        expected = "\n".join(
            [
                "def greet(name):",
                "    if name:",
                "        return name",
                "",
                "x = 1      #ok",
            ]
        )
        self.assertEqual(result, expected)

    def test_ocr_reads_dark_mode_python_code_with_indentation(self) -> None:
        from PIL import ImageDraw, ImageFont

        img = Image.new("RGB", (360, 260), (13, 17, 23))
        d = ImageDraw.Draw(img)
        font = ImageFont.truetype("consola.ttf", 15)
        lines = [
            [('score=int(input(', (226, 232, 240)), ('"score:"', (165, 214, 255)), ('))', (226, 232, 240))],
            [('if ', (255, 123, 114)), ('score>=', (226, 232, 240)), ('90', (121, 192, 255)), (' and ', (255, 123, 114)), ('score<=', (226, 232, 240)), ('100', (121, 192, 255)), (':', (226, 232, 240))],
            [('    print(', (226, 232, 240)), ('"grade:A"', (165, 214, 255)), (')', (226, 232, 240))],
            [('elif ', (255, 123, 114)), ('score>=', (226, 232, 240)), ('80', (121, 192, 255)), (' and ', (255, 123, 114)), ('score<', (226, 232, 240)), ('90', (121, 192, 255)), (':', (226, 232, 240))],
            [('    print(', (226, 232, 240)), ('"grade:B"', (165, 214, 255)), (')', (226, 232, 240))],
            [('elif ', (255, 123, 114)), ('score>=', (226, 232, 240)), ('70', (121, 192, 255)), (' and ', (255, 123, 114)), ('score<', (226, 232, 240)), ('80', (121, 192, 255)), (':', (226, 232, 240))],
            [('    print(', (226, 232, 240)), ('"grade:C"', (165, 214, 255)), (')', (226, 232, 240))],
            [('else:', (255, 123, 114))],
            [('    print(', (226, 232, 240)), ('"grade:D"', (165, 214, 255)), (')', (226, 232, 240))],
        ]
        y = 20
        for segs in lines:
            x = 24
            for s, col in segs:
                d.text((x, y), s, fill=col, font=font)
                x += d.textlength(s, font=font)
            y += 24

        text = run_windows_ocr(img)
        out_lines = text.splitlines()
        self.assertEqual(len(out_lines), 9, f"Expected 9 lines, got:\n{text}")
        self.assertEqual(out_lines[0], 'score=int(input("score:"))')
        self.assertIn("score>=90", out_lines[1])
        self.assertEqual(out_lines[2], '    print("grade:A")')
        self.assertEqual(out_lines[4], '    print("grade:B")')
        self.assertEqual(out_lines[6], '    print("grade:C")')
        self.assertEqual(out_lines[7], 'else:')
        self.assertEqual(out_lines[8], '    print("grade:D")')

    def test_windows_ocr_reads_indented_multiline_code(self) -> None:
        from PIL import ImageDraw, ImageFont

        img = Image.new("RGB", (780, 260), color=(255, 255, 255))
        draw = ImageDraw.Draw(img)
        try:
            font = ImageFont.truetype("consola.ttf", 30)
        except OSError:
            font = ImageFont.load_default()
        sample = [
            "def add(a, b):",
            "    total = a + b",
            "    return total",
        ]
        y = 30
        for line in sample:
            draw.text((40, y), line, fill=(0, 0, 0), font=font)
            y += 56

        text = run_windows_ocr(img)
        out_lines = text.splitlines()
        self.assertEqual(len(out_lines), 3, f"Expected 3 lines, got: {text!r}")
        self.assertTrue(out_lines[0].startswith("def"), f"Line 0: {out_lines[0]!r}")
        self.assertTrue(
            out_lines[1].startswith("   ") and "total" in out_lines[1],
            f"Line 1 lost indentation: {out_lines[1]!r}",
        )
        self.assertTrue(
            out_lines[2].startswith("   ") and "return" in out_lines[2],
            f"Line 2 lost indentation: {out_lines[2]!r}",
        )

    def test_windows_ocr_reads_rendered_text(self) -> None:
        from PIL import ImageDraw, ImageFont

        img = Image.new("RGB", (600, 140), color=(255, 255, 255))
        draw = ImageDraw.Draw(img)
        try:
            font = ImageFont.truetype("arial.ttf", 48)
        except OSError:
            font = ImageFont.load_default()
        draw.text((30, 40), "HELLO 2026", fill=(0, 0, 0), font=font)

        text = run_windows_ocr(img)
        self.assertIn("HELLO", text.upper())
        self.assertIn("2026", text)


if __name__ == "__main__":
    unittest.main()
