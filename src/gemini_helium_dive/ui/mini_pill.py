"""Floating draggable always-on-top mini control pill."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget


class MiniPill(QWidget):
    """Compact floating bar for quick voice, screen, account, and emergency stop controls."""

    toggle_live = Signal()
    toggle_mic = Signal()
    toggle_screen = Signal()
    stop_all = Signal()
    open_main = Signal()

    def __init__(self) -> None:
        super().__init__(None)
        self._drag_pos: QPoint | None = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.setObjectName("MiniPill")
        self.setStyleSheet(
            """
            QWidget#MiniPill {
                background-color: #0f172a;
                border: 1px solid #38bdf8;
                border-radius: 20px;
            }
            QPushButton {
                background-color: #1e293b;
                color: #f1f5f9;
                border: 1px solid #334155;
                border-radius: 12px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: 700;
            }
            QPushButton:hover { background-color: #334155; }
            QPushButton#StopBtn { background-color: #991b1b; border-color: #f87171; }
            QPushButton#StopBtn:hover { background-color: #7f1d1d; }
            QPushButton#LiveActive { background-color: #0f766e; border-color: #2dd4bf; }
            QLabel { color: #bae6fd; font-size: 11px; font-weight: 700; padding: 0 4px; }
            """
        )

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(6)

        self.dot_label = QLabel("●")
        self.dot_label.setStyleSheet("color: #64748b; font-size: 14px;")
        layout.addWidget(self.dot_label)

        self.account_label = QLabel("No key")
        layout.addWidget(self.account_label)

        self.thinking_label = QLabel("AUTO")
        self.thinking_label.setStyleSheet("color: #7dd3fc; background: #172554; border-radius: 8px; padding: 2px 6px;")
        layout.addWidget(self.thinking_label)

        self.live_btn = QPushButton("Live")
        self.live_btn.clicked.connect(self.toggle_live.emit)
        layout.addWidget(self.live_btn)

        self.mic_btn = QPushButton("Mic")
        self.mic_btn.clicked.connect(self.toggle_mic.emit)
        layout.addWidget(self.mic_btn)

        self.screen_btn = QPushButton("Screen")
        self.screen_btn.clicked.connect(self.toggle_screen.emit)
        layout.addWidget(self.screen_btn)

        self.stop_btn = QPushButton("STOP")
        self.stop_btn.setObjectName("StopBtn")
        self.stop_btn.clicked.connect(self.stop_all.emit)
        layout.addWidget(self.stop_btn)

        self.open_btn = QPushButton("Open")
        self.open_btn.clicked.connect(self.open_main.emit)
        layout.addWidget(self.open_btn)

        self.adjustSize()

    def update_state(
        self,
        *,
        live_active: bool,
        task_active: bool,
        mic_on: bool,
        screen_on: bool,
        account_name: str,
        thinking_level: str,
    ) -> None:
        if task_active:
            self.dot_label.setStyleSheet("color: #f59e0b; font-size: 14px;")
        elif live_active:
            self.dot_label.setStyleSheet("color: #2dd4bf; font-size: 14px;")
        else:
            self.dot_label.setStyleSheet("color: #64748b; font-size: 14px;")

        short_acct = account_name[:14] + ("…" if len(account_name) > 14 else "")
        self.account_label.setText(short_acct or "No key")
        self.thinking_label.setText((thinking_level or "auto").upper())

        self.live_btn.setText("End" if live_active else "Live")
        self.live_btn.setObjectName("LiveActive" if live_active else "")
        self.live_btn.style().unpolish(self.live_btn)
        self.live_btn.style().polish(self.live_btn)

        self.mic_btn.setText("Mic ON" if mic_on else "Mic OFF")
        self.screen_btn.setText("Scr ON" if screen_on else "Scr OFF")
        self.adjustSize()

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        self._drag_pos = None
        event.accept()
