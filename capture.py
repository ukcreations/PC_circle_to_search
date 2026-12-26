from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from typing import Iterable

import mss
from PIL import Image
from PySide6.QtCore import QPointF, QRect, QRectF
from PySide6.QtGui import QGuiApplication, QImage


@dataclass
class ScreenCapture:
    pil_image: Image.Image
    qimage: QImage
    virtual_rect: QRect  # logical Qt virtual desktop coordinates
    scale_x: float
    scale_y: float


def capture_virtual_desktop() -> ScreenCapture:
    """Capture the full multi-monitor desktop with DPI scale metadata."""
    screens = QGuiApplication.screens()
    if not screens:
        raise RuntimeError("No display screens detected.")

    virtual_rect = QRect()
    for s in screens:
        virtual_rect = virtual_rect.united(s.geometry())

    with mss.mss() as sct:
        # Monitor 0 is the combined virtual desktop bounding box
        monitor = sct.monitors[0]
        raw = sct.grab(monitor)
        pil_img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

    rgb_bytes = pil_img.tobytes("raw", "RGB")
    qimg = QImage(
        rgb_bytes,
        pil_img.width,
        pil_img.height,
        pil_img.width * 3,
        QImage.Format.Format_RGB888,
    ).copy()  # detach from temporary buffer

    scale_x = pil_img.width / max(1, virtual_rect.width())
    scale_y = pil_img.height / max(1, virtual_rect.height())

    return ScreenCapture(
        pil_image=pil_img,
        qimage=qimg,
        virtual_rect=virtual_rect,
        scale_x=scale_x,
        scale_y=scale_y,
    )


def compute_bounding_box(
    points: Iterable[QPointF],
    max_width: float,
    max_height: float,
    padding: float = 8.0,
) -> QRectF | None:
    """Return a clamped bounding box in overlay-local coordinates for a stroke."""
    pts = list(points)
    if len(pts) < 2:
        return None

    min_x = min(p.x() for p in pts) - padding
    max_x = max(p.x() for p in pts) + padding
    min_y = min(p.y() for p in pts) - padding
    max_y = max(p.y() for p in pts) + padding

    left = max(0.0, min_x)
    top = max(0.0, min_y)
    right = min(max_width, max_x)
    bottom = min(max_height, max_y)

    w = right - left
    h = bottom - top
    if w < 16 or h < 16:
        return None
    return QRectF(left, top, w, h)


def crop_capture(capture: ScreenCapture, local_rect: QRectF) -> Image.Image:
    """Crop a Pillow image from an overlay-local logical rectangle."""
    px_left = int(round(local_rect.left() * capture.scale_x))
    px_top = int(round(local_rect.top() * capture.scale_y))
    px_right = int(round(local_rect.right() * capture.scale_x))
    px_bottom = int(round(local_rect.bottom() * capture.scale_y))

    px_left = max(0, min(capture.pil_image.width - 1, px_left))
    px_top = max(0, min(capture.pil_image.height - 1, px_top))
    px_right = max(px_left + 1, min(capture.pil_image.width, px_right))
    px_bottom = max(px_top + 1, min(capture.pil_image.height, px_bottom))

    return capture.pil_image.crop((px_left, px_top, px_right, px_bottom))


def pil_to_qimage(img: Image.Image) -> QImage:
    rgb = img.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    return QImage(
        data, rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888
    ).copy()


def pil_to_png_bytes(img: Image.Image) -> bytes:
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
