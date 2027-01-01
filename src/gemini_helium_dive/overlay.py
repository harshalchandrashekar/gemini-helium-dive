"""Transparent, always-on-top, click-through screen annotation overlay."""

from __future__ import annotations

import time
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget


@dataclass
class HighlightItem:
    global_x: int
    global_y: int
    label: str
    style: str  # "ring" | "arrow" | "click"
    created_at: float
    duration: float


class ScreenOverlay(QWidget):
    """Click-through overlay drawing pulsing rings, pointers, and intent labels."""

    def __init__(self, default_duration: float = 3.5) -> None:
        super().__init__(None)
        self._default_duration = default_duration
        self._items: list[HighlightItem] = []

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._sync_virtual_geometry()
        self._timer = QTimer(self)
        self._timer.setInterval(33)  # ~30 FPS smooth pulse
        self._timer.timeout.connect(self._tick)

    def _sync_virtual_geometry(self) -> None:
        app = QGuiApplication.instance()
        if app is None:
            return
        screens = app.screens()
        if not screens:
            return
        rect = screens[0].geometry()
        for scr in screens[1:]:
            rect = rect.united(scr.geometry())
        self.setGeometry(rect)

    def _apply_win32_click_through(self) -> None:
        try:
            import ctypes  # noqa: PLC0415

            hwnd = int(self.winId())
            GWL_EXSTYLE = -20
            WS_EX_LAYERED = 0x00080000
            WS_EX_TRANSPARENT = 0x00000020
            WS_EX_TOOLWINDOW = 0x00000080
            WS_EX_NOACTIVATE = 0x08000000
            user32 = ctypes.windll.user32
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(
                hwnd,
                GWL_EXSTYLE,
                style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
            )
        except Exception:
            pass

    def show_highlight(
        self,
        global_x: int,
        global_y: int,
        label: str = "",
        style: str = "ring",
        duration: float | None = None,
    ) -> None:
        self._sync_virtual_geometry()
        self._items.append(
            HighlightItem(
                global_x=int(global_x),
                global_y=int(global_y),
                label=(label or "").strip()[:80],
                style=style or "ring",
                created_at=time.monotonic(),
                duration=duration if duration is not None else self._default_duration,
            )
        )
        # Keep only the 6 most recent highlights
        if len(self._items) > 6:
            self._items = self._items[-6:]
        if not self.isVisible():
            self.show()
            self._apply_win32_click_through()
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def clear_highlights(self) -> None:
        self._items.clear()
        self._timer.stop()
        self.hide()

    def set_default_duration(self, seconds: float) -> None:
        self._default_duration = max(1.0, min(15.0, float(seconds)))

    def _tick(self) -> None:
        now = time.monotonic()
        self._items = [it for it in self._items if (now - it.created_at) < it.duration]
        if not self._items:
            self._timer.stop()
            self.hide()
            return
        self.update()

    def paintEvent(self, _event: object) -> None:
        if not self._items:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        now = time.monotonic()
        origin = self.geometry().topLeft()

        for item in self._items:
            age = now - item.created_at
            progress = max(0.0, min(1.0, age / max(0.1, item.duration)))
            fade = 1.0 if progress < 0.72 else max(0.0, (1.0 - progress) / 0.28)
            lx = item.global_x - origin.x()
            ly = item.global_y - origin.y()

            # Animated pulsing ring
            pulse = (age * 2.2) % 1.0
            base_r = 22.0 if item.style == "click" else 30.0
            accent = QColor(56, 189, 248, int(235 * fade))  # sky-cyan
            glow = QColor(99, 102, 241, int(190 * fade * (1.0 - pulse)))

            pen_pulse = QPen(glow, 3.0)
            painter.setPen(pen_pulse)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            rp = base_r + pulse * 26.0
            painter.drawEllipse(QPointF(lx, ly), rp, rp)

            pen_main = QPen(accent, 3.2)
            painter.setPen(pen_main)
            painter.setBrush(QColor(56, 189, 248, int(36 * fade)))
            painter.drawEllipse(QPointF(lx, ly), base_r, base_r)

            # Center dot
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(248, 250, 252, int(245 * fade)))
            painter.drawEllipse(QPointF(lx, ly), 4.5, 4.5)

            # Pointer arrow for "arrow" style
            if item.style == "arrow":
                painter.setBrush(accent)
                arrow = QPolygonF(
                    [
                        QPointF(lx - 12, ly - 12),
                        QPointF(lx - 52, ly - 32),
                        QPointF(lx - 38, ly - 52),
                    ]
                )
                painter.drawPolygon(arrow)

            # Intent pill label
            if item.label:
                font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
                painter.setFont(font)
                fm = painter.fontMetrics()
                tw = fm.horizontalAdvance(item.label)
                th = fm.height()
                px = lx + base_r + 12
                py = ly - (th + 12) / 2
                if px + tw + 24 > self.width():
                    px = max(8, lx - base_r - tw - 32)
                py = max(8, min(self.height() - th - 16, py))
                pill_rect = QRectF(px, py, tw + 20, th + 10)
                painter.setPen(QPen(QColor(56, 189, 248, int(210 * fade)), 1.5))
                painter.setBrush(QColor(15, 23, 42, int(230 * fade)))
                painter.drawRoundedRect(pill_rect, 9.0, 9.0)
                painter.setPen(QColor(241, 245, 249, int(255 * fade)))
                painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, item.label)

        painter.end()
