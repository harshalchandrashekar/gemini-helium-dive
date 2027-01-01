"""Minimal animated floating Webcam-Orb UI with click-to-expand quick drawer.

Looks like a sleek floating webcam / AI lens puck:
- Idle: calm breathing slate-cyan aperture ring
- Listening / Live Voice: pulsing teal audio waveform arc
- Working / Thinking: fast rotating cyan-indigo-violet orbital arcs
- Paused / Yielded to user mouse: steady amber ring
- Error / Quota: soft red pulse ring

Clicking the orb opens/closes a compact quick-actions drawer right beside it
with Live Voice, Mic, Screen Share, AI Cursor mode, Quick Prompt, Account
switcher, Thinking mode, STOP, and Studio/Settings button.
"""

from __future__ import annotations

import math
from typing import Callable

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QConicalGradient, QFont, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class WebcamOrb(QWidget):
    """Frameless draggable circular AI webcam orb with live working animation."""

    clicked = Signal()
    double_clicked = Signal()

    def __init__(self, size: int = 72) -> None:
        super().__init__(None)
        self._orb_size = size
        self._phase = 0.0
        self._state = "idle"  # "idle" | "listening" | "working" | "yield" | "error"
        self._thinking_tag = "AUTO"
        self._drag_origin: QPoint | None = None
        self._press_pos: QPoint | None = None
        self._moved = False

        self.setFixedSize(size + 14, size + 14)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Gemini Helium Dive — Click to open controls (Drag to move)")

        self._timer = QTimer(self)
        self._timer.setInterval(40)  # Gentle 25 FPS — negligible CPU (<0.5%)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def set_orb_state(self, state: str, thinking_tag: str = "") -> None:
        self._state = state or "idle"
        if thinking_tag:
            short_map = {
                "MINIMAL": "MIN",
                "LOW": "LOW",
                "MEDIUM": "MED",
                "HIGH": "HIGH",
                "XHIGH": "XH",
                "AUTO": "AUTO",
            }
            self._thinking_tag = short_map.get(thinking_tag.upper(), thinking_tag.upper()[:4])
        # Lower FPS gently when idle to save CPU!
        target_ms = 32 if self._state in ("working", "listening") else 80
        if self._timer.interval() != target_ms:
            self._timer.setInterval(target_ms)
        self.update()

    def _tick(self) -> None:
        step = 0.17 if self._state == "working" else (0.11 if self._state == "listening" else 0.045)
        self._phase = (self._phase + step) % (math.tau * 100.0)
        self.update()

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.globalPosition().toPoint()
            self._drag_origin = self._press_pos - self.frameGeometry().topLeft()
            self._moved = False
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if self._drag_origin is not None and event.buttons() & Qt.MouseButton.LeftButton:
            cur = event.globalPosition().toPoint()
            if self._press_pos is not None and (cur - self._press_pos).manhattanLength() > 5:
                self._moved = True
            if self._moved:
                self.move(cur - self._drag_origin)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            was_click = not self._moved
            self._drag_origin = None
            self._press_pos = None
            self._moved = False
            if was_click:
                self.clicked.emit()
            event.accept()

    def mouseDoubleClickEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit()
            event.accept()

    def paintEvent(self, _event: object) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        r = self._orb_size / 2.0
        breathe = 0.5 + 0.5 * math.sin(self._phase * 1.4)

        # Palette by state
        if self._state == "working":
            c1, c2 = QColor(56, 189, 248), QColor(129, 140, 248)
            glow_a = int(120 + 60 * breathe)
        elif self._state == "listening":
            c1, c2 = QColor(45, 212, 191), QColor(56, 189, 248)
            glow_a = int(95 + 70 * breathe)
        elif self._state == "yield":
            c1, c2 = QColor(245, 158, 11), QColor(251, 191, 36)
            glow_a = 100
        elif self._state == "error":
            c1, c2 = QColor(248, 113, 113), QColor(220, 38, 38)
            glow_a = int(85 + 80 * breathe)
        else:
            c1, c2 = QColor(56, 189, 248), QColor(71, 85, 105)
            glow_a = int(42 + 28 * breathe)

        # Soft outer ambient glow
        halo = QRadialGradient(cx, cy, r + 7)
        halo.setColorAt(0.7, QColor(c1.red(), c1.green(), c1.blue(), glow_a))
        halo.setColorAt(1.0, QColor(c1.red(), c1.green(), c1.blue(), 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QPointF(cx, cy), r + 7, r + 7)

        # Dark webcam housing bezel
        bezel = QRadialGradient(cx - r * 0.25, cy - r * 0.3, r * 1.2)
        bezel.setColorAt(0.0, QColor(30, 41, 59))
        bezel.setColorAt(0.7, QColor(11, 16, 32))
        bezel.setColorAt(1.0, QColor(5, 8, 18))
        p.setBrush(bezel)
        p.setPen(QPen(QColor(51, 65, 85, 220), 1.6))
        p.drawEllipse(QPointF(cx, cy), r, r)

        # Rotating / pulsing status ring
        ring_rect = QRectF(cx - r + 4, cy - r + 4, (r - 4) * 2, (r - 4) * 2)
        if self._state == "working":
            cg = QConicalGradient(cx, cy, -math.degrees(self._phase * 1.6))
            cg.setColorAt(0.0, c1)
            cg.setColorAt(0.35, c2)
            cg.setColorAt(0.55, QColor(168, 85, 247))
            cg.setColorAt(0.85, QColor(15, 23, 42, 40))
            cg.setColorAt(1.0, c1)
            p.setPen(QPen(cg, 3.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(ring_rect, int(-math.degrees(self._phase * 1.8) * 16), 255 * 16)
        elif self._state == "listening":
            span = int((160 + 130 * breathe) * 16)
            p.setPen(QPen(c1, 3.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(ring_rect, int(math.degrees(self._phase) * 16), span)
        else:
            p.setPen(QPen(QColor(c1.red(), c1.green(), c1.blue(), 175), 2.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(ring_rect)

        # Inner glossy camera lens glass
        lens_r = r * 0.56
        lens = QRadialGradient(cx - lens_r * 0.25, cy - lens_r * 0.25, lens_r * 1.25)
        if self._state in ("working", "listening"):
            lens.setColorAt(0.0, QColor(c1.red(), c1.green(), c1.blue(), 220))
            lens.setColorAt(0.42, QColor(c2.red(), c2.green(), c2.blue(), 145))
            lens.setColorAt(1.0, QColor(9, 14, 29, 255))
        elif self._state == "yield":
            lens.setColorAt(0.0, QColor(251, 191, 36, 190))
            lens.setColorAt(1.0, QColor(30, 20, 8, 255))
        elif self._state == "error":
            lens.setColorAt(0.0, QColor(248, 113, 113, 190))
            lens.setColorAt(1.0, QColor(38, 12, 16, 255))
        else:
            lens.setColorAt(0.0, QColor(56, 189, 248, 115))
            lens.setColorAt(0.5, QColor(15, 23, 42, 235))
            lens.setColorAt(1.0, QColor(2, 6, 23, 255))
        p.setPen(QPen(QColor(15, 23, 42), 1.0))
        p.setBrush(lens)
        p.drawEllipse(QPointF(cx, cy), lens_r, lens_r)

        # Lens specular highlight dot (gives unmistakable webcam look!)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 160))
        p.drawEllipse(QPointF(cx - lens_r * 0.34, cy - lens_r * 0.34), lens_r * 0.2, lens_r * 0.14)

        # Tiny thinking-mode pill tucked cleanly inside lower iris
        if self._state == "working":
            font = QFont("Segoe UI", 7, QFont.Weight.Bold)
            p.setFont(font)
            p.setPen(QColor(248, 250, 252, 240))
            p.drawText(QRectF(cx - 18, cy - 8, 36, 16), Qt.AlignmentFlag.AlignCenter, self._thinking_tag)
        else:
            # Subtle shutter dot in the middle of the lens
            dot_r = 4.0 + (2.0 * breathe if self._state == "listening" else 0.0)
            p.setBrush(QColor(240, 249, 255, 225 if self._state == "listening" else 170))
            p.drawEllipse(QPointF(cx, cy), dot_r, dot_r)

        p.end()


class OrbDrawer(QWidget):
    """Compact sleek popover opened by clicking the Webcam Orb."""

    toggle_live = Signal()
    toggle_mic = Signal()
    toggle_screen = Signal()
    toggle_bg_cursor = Signal(bool)
    toggle_dry_run = Signal(bool)
    run_prompt = Signal(str)
    account_selected = Signal(str)
    thinking_selected = Signal(str)
    stop_all = Signal()
    open_studio = Signal()
    quit_app = Signal()

    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedWidth(308)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)

        card = QFrame()
        card.setStyleSheet(
            """
            QFrame {
                background-color: rgba(11, 16, 32, 244);
                border: 1px solid #38bdf8;
                border-radius: 16px;
            }
            QLabel { border: none; background: transparent; color: #e2e8f0; }
            QLineEdit, QComboBox {
                background-color: #0b1224; border: 1px solid #2b3b5c;
                border-radius: 8px; padding: 5px 8px; color: #f8fafc; font-size: 12px;
            }
            QPushButton {
                background-color: #1e293b; border: 1px solid #334155;
                border-radius: 8px; padding: 6px 8px; font-size: 11px; font-weight: 700; color: #f1f5f9;
            }
            QPushButton:hover { background-color: #2c3e59; }
            QPushButton#Primary { background-color: #0284c7; border-color: #38bdf8; }
            QPushButton#LiveOn { background-color: #0f766e; border-color: #2dd4bf; }
            QPushButton#StopBtn { background-color: #991b1b; border-color: #f87171; }
            QCheckBox { border: none; background: transparent; font-size: 11px; color: #cbd5e1; spacing: 7px; }
            QCheckBox::indicator { width: 15px; height: 15px; border-radius: 4px; border: 1px solid #3b4d70; background-color: #0b1224; }
            QCheckBox::indicator:checked { background-color: #0284c7; border-color: #38bdf8; }
            """
        )
        cl = QVBoxLayout(card)
        cl.setContentsMargins(12, 10, 12, 10)
        cl.setSpacing(8)

        # Header
        hdr = QHBoxLayout()
        title = QLabel("✦ Gemini Helium Dive")
        title.setStyleSheet("font-size: 13px; font-weight: 700; color: #f8fafc;")
        hdr.addWidget(title)
        hdr.addStretch(1)
        self.status_pill = QLabel("IDLE")
        self.status_pill.setStyleSheet(
            "background: #1e293b; color: #7dd3fc; border-radius: 8px; padding: 2px 8px; font-size: 10px; font-weight: 700;"
        )
        hdr.addWidget(self.status_pill)
        cl.addLayout(hdr)

        self.activity_lbl = QLabel("Ready — click Live or type a command.")
        self.activity_lbl.setWordWrap(True)
        self.activity_lbl.setStyleSheet("font-size: 11px; color: #94a3b8;")
        cl.addWidget(self.activity_lbl)

        # Quick prompt bar
        pr = QHBoxLayout()
        self.prompt_edit = QLineEdit()
        self.prompt_edit.setPlaceholderText("Ask Helium to do something…")
        self.prompt_edit.returnPressed.connect(self._emit_prompt)
        pr.addWidget(self.prompt_edit, 1)
        self.go_btn = QPushButton("Go")
        self.go_btn.setObjectName("Primary")
        self.go_btn.clicked.connect(self._emit_prompt)
        pr.addWidget(self.go_btn)
        cl.addLayout(pr)

        # Toggle grid
        grid = QGridLayout()
        grid.setSpacing(6)
        self.live_btn = QPushButton("Start Live")
        self.live_btn.clicked.connect(self.toggle_live.emit)
        self.mic_btn = QPushButton("Mic ON")
        self.mic_btn.clicked.connect(self.toggle_mic.emit)
        self.screen_btn = QPushButton("Screen ON")
        self.screen_btn.clicked.connect(self.toggle_screen.emit)
        self.stop_btn = QPushButton("STOP")
        self.stop_btn.setObjectName("StopBtn")
        self.stop_btn.clicked.connect(self.stop_all.emit)
        grid.addWidget(self.live_btn, 0, 0)
        grid.addWidget(self.mic_btn, 0, 1)
        grid.addWidget(self.screen_btn, 1, 0)
        grid.addWidget(self.stop_btn, 1, 1)
        cl.addLayout(grid)

        # AI Cursor & Dry Run toggles
        self.bg_cursor_chk = QCheckBox("Separate AI Cursor (keep my mouse free)")
        self.bg_cursor_chk.toggled.connect(self.toggle_bg_cursor.emit)
        cl.addWidget(self.bg_cursor_chk)

        self.dry_run_chk = QCheckBox("Highlight-Only / Dry Run (no real clicks)")
        self.dry_run_chk.toggled.connect(self.toggle_dry_run.emit)
        cl.addWidget(self.dry_run_chk)

        # Quick account & thinking pickers
        row_sel = QHBoxLayout()
        self.acct_combo = QComboBox()
        self.acct_combo.currentIndexChanged.connect(self._on_acct_changed)
        row_sel.addWidget(self.acct_combo, 3)

        self.think_combo = QComboBox()
        for label, val in (
            ("AUTO", "auto"),
            ("MIN", "minimal"),
            ("LOW", "low"),
            ("MED", "medium"),
            ("HIGH", "high"),
            ("XHIGH", "xhigh"),
        ):
            self.think_combo.addItem(label, val)
        self.think_combo.currentIndexChanged.connect(self._on_think_changed)
        row_sel.addWidget(self.think_combo, 2)
        cl.addLayout(row_sel)

        # Footer buttons
        ftr = QHBoxLayout()
        self.studio_btn = QPushButton("Studio / Accounts…")
        self.studio_btn.clicked.connect(self.open_studio.emit)
        ftr.addWidget(self.studio_btn, 1)
        self.quit_btn = QPushButton("Quit")
        self.quit_btn.clicked.connect(self.quit_app.emit)
        ftr.addWidget(self.quit_btn)
        cl.addLayout(ftr)

        outer.addWidget(card)
        self.adjustSize()

    def _emit_prompt(self) -> None:
        text = self.prompt_edit.text().strip()
        if text:
            self.prompt_edit.clear()
            self.run_prompt.emit(text)

    def _on_acct_changed(self, _idx: int) -> None:
        pid = self.acct_combo.currentData()
        if pid:
            self.account_selected.emit(str(pid))

    def _on_think_changed(self, _idx: int) -> None:
        val = self.think_combo.currentData()
        if val:
            self.thinking_selected.emit(str(val))

    def set_accounts(self, profiles: list[tuple[str, str]], active_id: str | None) -> None:
        self.acct_combo.blockSignals(True)
        self.acct_combo.clear()
        if not profiles:
            self.acct_combo.addItem("No API key", None)
        else:
            sel = 0
            for idx, (pid, label) in enumerate(profiles):
                self.acct_combo.addItem(label, pid)
                if pid == active_id:
                    sel = idx
            self.acct_combo.setCurrentIndex(sel)
        self.acct_combo.blockSignals(False)

    def sync_state(
        self,
        *,
        orb_state: str,
        status_text: str,
        activity: str,
        live_active: bool,
        mic_on: bool,
        screen_on: bool,
        bg_cursor: bool,
        dry_run: bool,
        thinking_mode: str,
    ) -> None:
        colors = {
            "working": ("#1e3a8a", "#7dd3fc"),
            "listening": ("#134e4a", "#5eead4"),
            "yield": ("#78350f", "#fcd34d"),
            "error": ("#7f1d1d", "#fca5a5"),
            "idle": ("#1e293b", "#cbd5e1"),
        }
        bg, fg = colors.get(orb_state, colors["idle"])
        self.status_pill.setText(status_text[:16].upper())
        self.status_pill.setStyleSheet(
            f"background: {bg}; color: {fg}; border-radius: 8px; padding: 2px 8px; font-size: 10px; font-weight: 700;"
        )
        self.activity_lbl.setText((activity or "Ready.")[:110])
        self.live_btn.setText("End Live" if live_active else "Start Live")
        new_obj = "LiveOn" if live_active else ""
        if self.live_btn.objectName() != new_obj:
            self.live_btn.setObjectName(new_obj)
            self.live_btn.style().unpolish(self.live_btn)
            self.live_btn.style().polish(self.live_btn)
        self.mic_btn.setText("Mic ON" if mic_on else "Mic OFF")
        self.screen_btn.setText("Screen ON" if screen_on else "Screen OFF")

        self.bg_cursor_chk.blockSignals(True)
        self.bg_cursor_chk.setChecked(bg_cursor)
        self.bg_cursor_chk.blockSignals(False)

        self.dry_run_chk.blockSignals(True)
        self.dry_run_chk.setChecked(dry_run)
        self.dry_run_chk.blockSignals(False)

        self.think_combo.blockSignals(True)
        for i in range(self.think_combo.count()):
            if self.think_combo.itemData(i) == thinking_mode:
                self.think_combo.setCurrentIndex(i)
                break
        self.think_combo.blockSignals(False)
