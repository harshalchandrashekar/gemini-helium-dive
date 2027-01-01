"""Animated independent AI Ghost Cursor & Virtual Keyboard HUD overlay.

Renders a smooth gliding cyan/indigo Gemini Helium Dive pointer on screen
(plus animated click ripples and floating virtual keycap HUD when typing),
completely click-through so the user's real mouse cursor stays 100% free.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QGuiApplication, QLinearGradient, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget


@dataclass
class _Ripple:
    x: float
    y: float
    created: float
    color: QColor


class AICursorOverlay(QWidget):
    """Separate on-screen AI cursor, click ripples, and virtual keyboard HUD."""

    def __init__(self) -> None:
        super().__init__(None)
        self._visible_until = 0.0
        self._x = 400.0
        self._y = 300.0
        self._start_x = 400.0
        self._start_y = 300.0
        self._target_x = 400.0
        self._target_y = 300.0
        self._move_start = 0.0
        self._move_duration = 0.28
        self._label = ""
        self._keyboard_hud = ""
        self._keyboard_until = 0.0
        self._mode = "idle"  # "idle" | "click" | "type" | "yield"
        self._ripples: list[_Ripple] = []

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
        self._timer.setInterval(20)  # Smooth ~50 FPS glide only while active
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
            flags = 0x00080000 | 0x00000020 | 0x00000080 | 0x08000000
            user32 = ctypes.windll.user32
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | flags)
        except Exception:
            pass

    def _ensure_running(self) -> None:
        self._sync_virtual_geometry()
        if not self.isVisible():
            self.show()
            self._apply_win32_click_through()
        if not self._timer.isActive():
            self._timer.start()

    def move_cursor(
        self,
        global_x: int,
        global_y: int,
        *,
        label: str = "",
        mode: str = "click",
        ripple: bool = True,
        duration_visible: float = 4.0,
    ) -> None:
        now = time.monotonic()
        self._start_x = self._x
        self._start_y = self._y
        self._target_x = float(global_x)
        self._target_y = float(global_y)
        dist = math.hypot(self._target_x - self._start_x, self._target_y - self._start_y)
        self._move_start = now
        self._move_duration = max(0.14, min(0.45, dist / 2200.0))
        self._label = (label or "").strip()[:48]
        self._mode = mode
        self._visible_until = now + max(1.5, duration_visible)
        if ripple:
            color = QColor(245, 158, 11) if mode == "yield" else QColor(56, 189, 248)
            self._ripples.append(_Ripple(self._target_x, self._target_y, now, color))
            if len(self._ripples) > 6:
                self._ripples = self._ripples[-6:]
        self._ensure_running()
        self.update()

    def show_keyboard_hud(self, key_text: str, duration: float = 2.4) -> None:
        """Show floating virtual keyboard keycap readout beside the AI cursor."""
        now = time.monotonic()
        self._keyboard_hud = (key_text or "").strip()[:42]
        self._keyboard_until = now + max(1.0, duration)
        self._visible_until = max(self._visible_until, self._keyboard_until + 0.5)
        self._mode = "type"
        self._ensure_running()
        self.update()

    def show_yield_notice(self, message: str = "Yielding to your mouse") -> None:
        self._label = message[:42]
        self._mode = "yield"
        self._visible_until = time.monotonic() + 2.2
        self._ensure_running()
        self.update()

    def clear(self) -> None:
        self._ripples.clear()
        self._visible_until = 0.0
        self._keyboard_until = 0.0
        self._timer.stop()
        self.hide()

    def _tick(self) -> None:
        now = time.monotonic()
        t = max(0.0, min(1.0, (now - self._move_start) / max(0.01, self._move_duration)))
        # Ease-out cubic glide
        ease = 1.0 - (1.0 - t) ** 3
        self._x = self._start_x + (self._target_x - self._start_x) * ease
        self._y = self._start_y + (self._target_y - self._start_y) * ease
        self._ripples = [r for r in self._ripples if (now - r.created) < 0.75]
        if now >= self._visible_until and not self._ripples:
            self._timer.stop()
            self.hide()
            return
        self.update()

    def paintEvent(self, _event: object) -> None:
        now = time.monotonic()
        if now >= self._visible_until and not self._ripples:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        origin = self.geometry().topLeft()

        # Click ripples
        for r in self._ripples:
            prog = (now - r.created) / 0.75
            rad = 6.0 + prog * 34.0
            alpha = int(220 * (1.0 - prog))
            col = QColor(r.color.red(), r.color.green(), r.color.blue(), alpha)
            painter.setPen(QPen(col, 2.8))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(r.x - origin.x(), r.y - origin.y()), rad, rad)

        if now < self._visible_until:
            rem = self._visible_until - now
            fade = min(1.0, rem / 0.55)
            lx = self._x - origin.x()
            ly = self._y - origin.y()

            accent = (
                QColor(245, 158, 11, int(255 * fade))
                if self._mode == "yield"
                else QColor(56, 189, 248, int(255 * fade))
            )
            accent2 = QColor(99, 102, 241, int(255 * fade))

            # Independent AI pointer arrow shape (glowing cyan-indigo gradient)
            grad = QLinearGradient(lx, ly, lx + 20, ly + 26)
            grad.setColorAt(0.0, accent)
            grad.setColorAt(1.0, accent2)
            arrow = QPolygonF(
                [
                    QPointF(lx, ly),
                    QPointF(lx, ly + 24),
                    QPointF(lx + 6.5, ly + 18.5),
                    QPointF(lx + 11.5, ly + 27.5),
                    QPointF(lx + 15.0, ly + 25.5),
                    QPointF(lx + 10.0, ly + 16.5),
                    QPointF(lx + 18.0, ly + 16.0),
                ]
            )
            painter.setPen(QPen(QColor(255, 255, 255, int(245 * fade)), 1.8))
            painter.setBrush(grad)
            painter.drawPolygon(arrow)

            # Compact floating "AI" tag + label
            tag_text = f"AI · {self._label}" if self._label else "AI CURSOR"
            font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
            painter.setFont(font)
            fm = painter.fontMetrics()
            tw = fm.horizontalAdvance(tag_text)
            th = fm.height()
            bx = lx + 20
            by = ly + 14
            if bx + tw + 18 > self.width():
                bx = max(6, lx - tw - 24)
            pill = QRectF(bx, by, tw + 16, th + 8)
            painter.setPen(QPen(accent, 1.3))
            painter.setBrush(QColor(11, 18, 36, int(232 * fade)))
            painter.drawRoundedRect(pill, 8.0, 8.0)
            painter.setPen(QColor(240, 249, 255, int(255 * fade)))
            painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, tag_text)

            # Virtual Keyboard HUD keycap chip beneath AI cursor when typing/pressing keys
            if now < self._keyboard_until and self._keyboard_hud:
                k_fade = min(1.0, (self._keyboard_until - now) / 0.45)
                kfont = QFont("Consolas", 9, QFont.Weight.Bold)
                painter.setFont(kfont)
                kfm = painter.fontMetrics()
                kt = f"⌨ {self._keyboard_hud}"
                kw = kfm.horizontalAdvance(kt)
                kh = kfm.height()
                krect = QRectF(bx, by + th + 14, kw + 18, kh + 10)
                painter.setPen(QPen(QColor(129, 140, 248, int(235 * k_fade)), 1.4))
                painter.setBrush(QColor(23, 37, 84, int(238 * k_fade)))
                painter.drawRoundedRect(krect, 7.0, 7.0)
                painter.setPen(QColor(224, 242, 254, int(255 * k_fade)))
                painter.drawText(krect, Qt.AlignmentFlag.AlignCenter, kt)

        painter.end()
