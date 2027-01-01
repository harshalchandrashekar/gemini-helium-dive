"""Thread-safe Windows screen capture and frame encoding using `mss` + `Pillow`."""

from __future__ import annotations

import base64
import hashlib
import io
from dataclasses import dataclass

from PIL import Image


@dataclass(frozen=True)
class MonitorInfo:
    index: int
    left: int
    top: int
    width: int
    height: int

    @property
    def label(self) -> str:
        return f"Display {self.index} ({self.width}x{self.height})"


@dataclass(frozen=True)
class CapturedFrame:
    monitor: MonitorInfo
    data: bytes
    mime_type: str
    encoded_width: int
    encoded_height: int
    visual_hash: str

    @property
    def base64_data(self) -> str:
        return base64.b64encode(self.data).decode("ascii")


def list_monitors() -> list[MonitorInfo]:
    """Return physical monitors (1-indexed, excluding the combined virtual desktop)."""
    import mss  # noqa: PLC0415

    with mss.mss() as sct:
        monitors: list[MonitorInfo] = []
        for idx, mon in enumerate(sct.monitors[1:], start=1):
            monitors.append(
                MonitorInfo(
                    index=idx,
                    left=int(mon["left"]),
                    top=int(mon["top"]),
                    width=int(mon["width"]),
                    height=int(mon["height"]),
                )
            )
        return monitors


def get_monitor(monitor_index: int = 1) -> MonitorInfo:
    monitors = list_monitors()
    if not monitors:
        return MonitorInfo(index=1, left=0, top=0, width=1920, height=1080)
    clamped = max(1, min(len(monitors), int(monitor_index)))
    return monitors[clamped - 1]


def compute_visual_hash(img: Image.Image) -> str:
    """Compute a coarse perceptual digest to detect stalled/unchanged screens."""
    thumb = img.convert("L").resize((64, 36), Image.Resampling.BILINEAR)
    # Quantize slightly so tiny cursor blinks or clock anti-aliasing don't look like big changes
    quantized = thumb.point(lambda p: (p // 16) * 16)
    return hashlib.sha256(quantized.tobytes()).hexdigest()[:16]


def encode_live_jpeg(img: Image.Image, max_width: int = 854, max_bytes: int = 47_000) -> tuple[bytes, int, int]:
    """Encode a screen frame as JPEG kept strictly under ~47 KiB (safe for WebRTC SCTP)."""
    rgb = img.convert("RGB")
    target_w = min(max_width, rgb.width)
    for scale in (1.0, 0.85, 0.7):
        w = max(320, int(target_w * scale))
        h = max(180, int(rgb.height * (w / rgb.width)))
        resized = rgb if (w == rgb.width and h == rgb.height) else rgb.resize((w, h), Image.Resampling.LANCZOS)
        for quality in (68, 56, 44, 34):
            buf = io.BytesIO()
            resized.save(buf, format="JPEG", quality=quality, optimize=True)
            data = buf.getvalue()
            if len(data) <= max_bytes:
                return data, w, h
    buf = io.BytesIO()
    small = rgb.resize((480, max(270, int(rgb.height * (480 / rgb.width)))), Image.Resampling.BILINEAR)
    small.save(buf, format="JPEG", quality=30)
    return buf.getvalue(), small.width, small.height


def encode_action_image(
    img: Image.Image,
    *,
    max_width: int = 1280,
    prefer_png: bool = False,
) -> tuple[bytes, str, int, int]:
    """Encode a crisp frame for `gemini-helium` Computer Use coordinate grounding."""
    rgb = img.convert("RGB")
    if rgb.width > max_width:
        h = max(1, int(rgb.height * (max_width / rgb.width)))
        resized = rgb.resize((max_width, h), Image.Resampling.LANCZOS)
    else:
        resized = rgb
    buf = io.BytesIO()
    if prefer_png:
        resized.save(buf, format="PNG", optimize=True)
        return buf.getvalue(), "image/png", resized.width, resized.height
    resized.save(buf, format="JPEG", quality=86, optimize=True)
    return buf.getvalue(), "image/jpeg", resized.width, resized.height


def capture_screen(
    *,
    monitor_index: int = 1,
    max_width: int = 1280,
    for_live: bool = False,
    prefer_png: bool = False,
) -> CapturedFrame:
    """Capture a fresh frame from the target monitor (thread-safe)."""
    import mss  # noqa: PLC0415

    with mss.mss() as sct:
        total = len(sct.monitors) - 1
        idx = max(1, min(total, int(monitor_index))) if total >= 1 else 0
        raw_mon = sct.monitors[idx]
        mon = MonitorInfo(
            index=max(1, idx),
            left=int(raw_mon["left"]),
            top=int(raw_mon["top"]),
            width=int(raw_mon["width"]),
            height=int(raw_mon["height"]),
        )
        shot = sct.grab(raw_mon)
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

    vhash = compute_visual_hash(img)
    if for_live:
        data, ew, eh = encode_live_jpeg(img, max_width=max_width)
        mime = "image/jpeg"
    else:
        data, mime, ew, eh = encode_action_image(img, max_width=max_width, prefer_png=prefer_png)

    return CapturedFrame(
        monitor=mon,
        data=data,
        mime_type=mime,
        encoded_width=ew,
        encoded_height=eh,
        visual_hash=vhash,
    )
