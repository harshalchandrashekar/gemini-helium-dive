"""Main Studio Window + lightweight Orb-first AppController for Gemini Helium Dive.

Startup optimization:
- On launch, only the minimal animated Webcam Orb appears (instant startup, low CPU).
- Full Studio tabs (Assistant, Accounts, Settings) are lazily constructed ONLY when
  the user clicks 'Studio / Accounts…' or double-clicks the orb.
- Global hotkey registration runs asynchronously on a daemon thread.
- UI updates are diff-cached (no 500ms disk reads or Qt stylesheet unpolish churn!).
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, __version__
from ..ai_cursor import AICursorOverlay
from ..computer_use_agent import AgentEvent, ComputerUseAgent
from ..config import AppSettings
from ..key_store import KeyStore
from ..live_session import LiveEvent, LiveSessionController
from ..overlay import ScreenOverlay
from .accounts_tab import AccountsTab
from .settings_tab import SettingsTab
from .webcam_orb import OrbDrawer, WebcamOrb


class MainWindow(QMainWindow):
    """Full Studio Window (lazy-opened from the floating Webcam Orb)."""

    def __init__(self, controller: "AppController", icon_path: Path | None = None) -> None:
        super().__init__()
        self.ctl = controller
        self.setWindowTitle(f"{APP_NAME} v{__version__} — Studio")
        self.resize(1020, 700)
        self.setMinimumSize(840, 560)
        if icon_path and icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self._transcript_lines: dict[str, str] = {}
        self._transcript_order: list[str] = []
        self._last_quota_sig: tuple | None = None
        self._last_live_on: bool | None = None

        self._build_ui()
        self.refresh_accounts()
        self.sync_status()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        top = QFrame()
        top.setObjectName("Card")
        tl = QHBoxLayout(top)
        tl.setContentsMargins(14, 10, 14, 10)
        tl.setSpacing(10)

        brand_col = QVBoxLayout()
        title = QLabel(f"✦  {APP_NAME}")
        title.setObjectName("Title")
        brand_col.addWidget(title)
        sub = QLabel(f"v{__version__} · Separate AI Cursor · Minimal Webcam Orb · Auto-Thinking Helium")
        sub.setObjectName("Subtitle")
        brand_col.addWidget(sub)
        tl.addLayout(brand_col)
        tl.addStretch(1)

        tl.addWidget(QLabel("Account:"))
        self.account_combo = QComboBox()
        self.account_combo.setMinimumWidth(185)
        self.account_combo.currentIndexChanged.connect(self._on_top_account_changed)
        tl.addWidget(self.account_combo)

        self.thinking_badge = QLabel("THINK: AUTO")
        self.thinking_badge.setObjectName("Badge")
        tl.addWidget(self.thinking_badge)

        self.hide_btn = QPushButton("Hide to Orb")
        self.hide_btn.clicked.connect(self.hide)
        tl.addWidget(self.hide_btn)

        self.stop_btn = QPushButton("STOP")
        self.stop_btn.setObjectName("Danger")
        self.stop_btn.clicked.connect(self.ctl.stop_all)
        tl.addWidget(self.stop_btn)
        root.addWidget(top)

        self.tabs = QTabWidget()
        self.assistant_tab = self._build_assistant_tab()
        self.accounts_tab = AccountsTab(
            key_store=self.ctl.key_store,
            get_settings=lambda: self.ctl.settings,
            save_settings=self.ctl.save_settings,
        )
        self.accounts_tab.active_account_changed.connect(self.ctl.on_accounts_changed)

        self.settings_tab = SettingsTab(
            get_settings=lambda: self.ctl.settings,
            save_settings=self.ctl.save_settings,
        )
        self.settings_tab.settings_saved.connect(self.ctl.on_settings_saved)

        self.tabs.addTab(self.assistant_tab, "Assistant & Live")
        self.tabs.addTab(self.accounts_tab, "Accounts & API Keys")
        self.tabs.addTab(self.settings_tab, "Settings")
        root.addWidget(self.tabs, 1)

        self.footer_label = QLabel("Ready.")
        self.footer_label.setStyleSheet("color: #94a3b8; font-size: 12px; padding-left: 4px;")
        root.addWidget(self.footer_label)

    def _build_assistant_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        ctrl = QFrame()
        ctrl.setObjectName("Card")
        cl = QHBoxLayout(ctrl)
        cl.setContentsMargins(12, 10, 12, 10)
        cl.setSpacing(8)

        self.live_btn = QPushButton("Start Live Voice + Screen")
        self.live_btn.setObjectName("Success")
        self.live_btn.clicked.connect(self.ctl.toggle_live)
        cl.addWidget(self.live_btn)

        self.mic_btn = QPushButton("Mic: ON" if self.ctl.mic_on else "Mic: OFF")
        self.mic_btn.setCheckable(True)
        self.mic_btn.setChecked(self.ctl.mic_on)
        self.mic_btn.toggled.connect(self.ctl.set_mic)
        cl.addWidget(self.mic_btn)

        self.screen_btn = QPushButton("Screen: ON" if self.ctl.screen_on else "Screen: OFF")
        self.screen_btn.setCheckable(True)
        self.screen_btn.setChecked(self.ctl.screen_on)
        self.screen_btn.toggled.connect(self.ctl.set_screen)
        cl.addWidget(self.screen_btn)

        self.test_cursor_btn = QPushButton("Test AI Cursor")
        self.test_cursor_btn.clicked.connect(self.ctl.test_ai_cursor)
        cl.addWidget(self.test_cursor_btn)

        cl.addStretch(1)
        self.quota_badge = QLabel("No API Key")
        self.quota_badge.setObjectName("BadgeWarn")
        cl.addWidget(self.quota_badge)
        layout.addWidget(ctrl)

        task_card = QFrame()
        task_card.setObjectName("Card")
        tl = QHBoxLayout(task_card)
        tl.setContentsMargins(12, 10, 12, 10)
        tl.setSpacing(8)

        self.prompt_edit = QLineEdit()
        self.prompt_edit.setPlaceholderText("Ask Helium to do a desktop task or send a Live text barge-in…")
        self.prompt_edit.returnPressed.connect(self._run_prompt)
        tl.addWidget(self.prompt_edit, 1)

        self.send_live_btn = QPushButton("Send to Live")
        self.send_live_btn.clicked.connect(self._send_live)
        tl.addWidget(self.send_live_btn)

        self.run_task_btn = QPushButton("Run with Helium")
        self.run_task_btn.setObjectName("Primary")
        self.run_task_btn.clicked.connect(self._run_prompt)
        tl.addWidget(self.run_task_btn)
        layout.addWidget(task_card)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 6, 0)
        ll.addWidget(QLabel("Live Conversation & Transcript"))
        self.transcript_box = QPlainTextEdit()
        self.transcript_box.setReadOnly(True)
        self.transcript_box.setMaximumBlockCount(400)
        ll.addWidget(self.transcript_box, 1)

        ll.addWidget(QLabel("Helium Action Log & Thinking Decisions"))
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumBlockCount(600)
        ll.addWidget(self.log_box, 1)
        splitter.addWidget(left)

        right = QFrame()
        right.setObjectName("Card")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(10, 10, 10, 10)
        rl.addWidget(QLabel("Shared Screen Preview"))
        self.preview_label = QLabel("No frame captured yet")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setMinimumSize(280, 170)
        self.preview_label.setStyleSheet("background-color: #0b1224; border-radius: 8px; color: #64748b;")
        rl.addWidget(self.preview_label, 1)

        clr_btn = QPushButton("Clear Logs")
        clr_btn.clicked.connect(self.clear_logs)
        rl.addWidget(clr_btn)
        splitter.addWidget(right)

        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter, 1)
        return page

    def _run_prompt(self) -> None:
        text = self.prompt_edit.text().strip()
        if text:
            self.prompt_edit.clear()
            self.ctl.run_helium_task(text)

    def _send_live(self) -> None:
        text = self.prompt_edit.text().strip()
        if text:
            if self.ctl.send_text_to_live(text):
                self.prompt_edit.clear()

    def _on_top_account_changed(self, _index: int) -> None:
        pid = self.account_combo.currentData()
        if pid:
            self.ctl.select_account(str(pid))

    def refresh_accounts(self) -> None:
        self.account_combo.blockSignals(True)
        self.account_combo.clear()
        if not self.ctl.key_store.profiles:
            self.account_combo.addItem("(No API key added)", None)
        else:
            sel = 0
            for idx, prof in enumerate(self.ctl.key_store.profiles):
                self.account_combo.addItem(f"{prof.label} [{prof.tier.upper()}]", prof.id)
                if prof.id == self.ctl.key_store.active_profile_id:
                    sel = idx
            self.account_combo.setCurrentIndex(sel)
        self.account_combo.blockSignals(False)
        if hasattr(self, "accounts_tab"):
            self.accounts_tab.refresh()
        self.sync_status()

    def sync_status(self) -> None:
        live_on = self.ctl.live.is_running
        task_on = self.ctl.agent.is_running
        if self._last_live_on != live_on:
            self._last_live_on = live_on
            self.live_btn.setText("End Live Session" if live_on else "Start Live Voice + Screen")
            self.live_btn.setObjectName("Danger" if live_on else "Success")
            self.live_btn.style().unpolish(self.live_btn)
            self.live_btn.style().polish(self.live_btn)

        self.mic_btn.blockSignals(True)
        self.mic_btn.setChecked(self.ctl.mic_on)
        self.mic_btn.setText("Mic: ON" if self.ctl.mic_on else "Mic: OFF")
        self.mic_btn.blockSignals(False)

        self.screen_btn.blockSignals(True)
        self.screen_btn.setChecked(self.ctl.screen_on)
        self.screen_btn.setText("Screen: ON" if self.ctl.screen_on else "Screen: OFF")
        self.screen_btn.blockSignals(False)

        self.run_task_btn.setEnabled(not task_on)
        self.thinking_badge.setText(f"THINK: {self.ctl.current_thinking}")

        prof = self.ctl.key_store.get_active_profile()
        if prof:
            if prof.tier == "free":
                qtext = f"Helium: {prof.requests_today}/{prof.daily_limit_hint}"
                qobj = "BadgeWarn" if (prof.is_cooling_down() or prof.requests_today >= prof.daily_limit_hint) else "BadgeOk"
            else:
                qtext = f"Helium calls: {prof.requests_today} (PAID)"
                qobj = "BadgeOk"
        else:
            qtext, qobj = "No API Key", "BadgeWarn"

        sig = (qtext, qobj)
        if sig != self._last_quota_sig:
            self._last_quota_sig = sig
            self.quota_badge.setText(qtext)
            self.quota_badge.setObjectName(qobj)
            self.quota_badge.style().unpolish(self.quota_badge)
            self.quota_badge.style().polish(self.quota_badge)

        self.footer_label.setText(self.ctl.last_activity[:140])

    def append_log(self, line: str) -> None:
        self.log_box.appendPlainText(line)

    def append_transcript(self, source: str, tid: str, text: str) -> None:
        key = f"{source.upper()}:{tid}"
        if key not in self._transcript_lines:
            self._transcript_order.append(key)
            self._transcript_lines[key] = ""
            if len(self._transcript_order) > 40:
                old = self._transcript_order.pop(0)
                self._transcript_lines.pop(old, None)
        self._transcript_lines[key] += text
        rendered = "\n".join(f"[{k.split(':', 1)[0]}] {self._transcript_lines[k]}" for k in self._transcript_order)
        self.transcript_box.setPlainText(rendered)
        sb = self.transcript_box.verticalScrollBar()
        sb.setValue(sb.maximum())

    def set_preview_bytes(self, data: bytes) -> None:
        pm = QPixmap()
        if pm.loadFromData(data):
            scaled = pm.scaled(
                self.preview_label.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.preview_label.setPixmap(scaled)

    def clear_logs(self) -> None:
        self.log_box.clear()
        self.transcript_box.clear()
        self._transcript_lines.clear()
        self._transcript_order.clear()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        # Closing Studio hides back to the floating Webcam Orb instead of killing Live voice!
        if self.ctl.settings.start_minimized_to_orb and not self.ctl.is_quitting:
            event.ignore()
            self.hide()
            return
        super().closeEvent(event)


class AppController(QObject):
    """Owns background engines, AI Ghost Cursor, minimal Webcam Orb & lazy Studio window."""

    _agent_event_sig = Signal(object)
    _live_event_sig = Signal(object)
    _highlight_sig = Signal(int, int, str, str)
    _cursor_sig = Signal(int, int, str, str)
    _key_hud_sig = Signal(str)
    _confirm_req_sig = Signal(str, str)

    def __init__(self, icon_path: Path | None = None) -> None:
        super().__init__()
        self.icon_path = icon_path
        self.settings = AppSettings.load()
        self.key_store = KeyStore()
        self.overlay = ScreenOverlay(default_duration=self.settings.overlay_fade_seconds)
        self.ai_cursor = AICursorOverlay()
        self.orb = WebcamOrb(size=70)
        self.drawer = OrbDrawer()
        self.studio: MainWindow | None = None

        self.mic_on = True
        self.screen_on = True
        self.current_thinking = self.settings.thinking_mode.upper()
        self.last_activity = "Ready — click the orb for controls."
        self._orb_state = "idle"
        self._status_text = "IDLE"
        self.is_quitting = False
        self._log_history: list[str] = []

        self._confirm_lock = threading.Lock()
        self._confirm_event = threading.Event()
        self._confirm_answer = False

        self.agent = ComputerUseAgent(
            key_store=self.key_store,
            get_settings=lambda: self.settings,
            on_event=lambda ev: self._agent_event_sig.emit(ev),
            highlight_callback=lambda x, y, lbl, st: self._highlight_sig.emit(x, y, lbl, st),
            cursor_callback=lambda x, y, lbl, mode: self._cursor_sig.emit(x, y, lbl, mode),
            keyboard_hud_callback=lambda ktxt: self._key_hud_sig.emit(ktxt),
            confirm_callback=self._request_confirmation_from_worker,
        )
        self.live = LiveSessionController(
            key_store=self.key_store,
            get_settings=lambda: self.settings,
            on_event=lambda ev: self._live_event_sig.emit(ev),
            on_highlight=lambda x, y, lbl, st: self._highlight_sig.emit(x, y, lbl, st),
            on_run_desktop_task=self._run_desktop_task_from_live,
            on_stop_desktop_task=self.stop_all,
        )

        # Wire cross-thread signals
        self._agent_event_sig.connect(self._handle_agent_event)
        self._live_event_sig.connect(self._handle_live_event)
        self._highlight_sig.connect(self._show_overlay_highlight)
        self._cursor_sig.connect(self._move_ai_cursor)
        self._key_hud_sig.connect(self._show_key_hud)
        self._confirm_req_sig.connect(self._show_confirm_dialog)

        # Wire orb & quick drawer
        self.orb.clicked.connect(self._toggle_drawer)
        self.orb.double_clicked.connect(lambda: self.open_studio(0))
        self.drawer.toggle_live.connect(self.toggle_live)
        self.drawer.toggle_mic.connect(lambda: self.set_mic(not self.mic_on))
        self.drawer.toggle_screen.connect(lambda: self.set_screen(not self.screen_on))
        self.drawer.toggle_bg_cursor.connect(self._set_bg_cursor)
        self.drawer.toggle_dry_run.connect(self._set_dry_run)
        self.drawer.run_prompt.connect(self.run_helium_task)
        self.drawer.account_selected.connect(self.select_account)
        self.drawer.thinking_selected.connect(self._set_thinking_mode)
        self.drawer.stop_all.connect(self.stop_all)
        self.drawer.open_studio.connect(lambda: self.open_studio(0))
        self.drawer.quit_app.connect(self.quit_app)

        self._place_orb_default()
        self.sync_all_ui()
        self.orb.show()
        if not self.settings.start_minimized_to_orb:
            self.open_studio(0)

        # Register global hotkey off the UI thread so startup is instant!
        threading.Thread(target=self._register_global_hotkey, daemon=True).start()

    def _place_orb_default(self) -> None:
        scr = QApplication.primaryScreen()
        if scr is None:
            self.orb.move(40, 40)
            return
        geo = scr.availableGeometry()
        self.orb.move(geo.right() - self.orb.width() - 24, geo.bottom() - self.orb.height() - 24)

    def _toggle_drawer(self) -> None:
        if self.drawer.isVisible():
            self.drawer.hide()
            return
        self.drawer.adjustSize()
        orb_geo = self.orb.frameGeometry()
        scr = self.orb.screen() or QApplication.primaryScreen()
        avail = scr.availableGeometry() if scr else None
        dx = orb_geo.left() - self.drawer.width() - 8
        dy = orb_geo.bottom() - self.drawer.height()
        if avail is not None:
            if dx < avail.left() + 6:
                dx = orb_geo.right() + 8
            dy = max(avail.top() + 8, min(avail.bottom() - self.drawer.height() - 8, dy))
        self.drawer.move(QPoint(dx, dy))
        self._refresh_drawer_accounts()
        self.sync_all_ui()
        self.drawer.show()
        self.drawer.raise_()
        self.drawer.activateWindow()

    def open_studio(self, tab_index: int = 0) -> None:
        self.drawer.hide()
        if self.studio is None:
            self.studio = MainWindow(self, icon_path=self.icon_path)
            for line in self._log_history[-120:]:
                self.studio.append_log(line)
        self.studio.tabs.setCurrentIndex(tab_index)
        self.studio.refresh_accounts()
        self.studio.show()
        self.studio.raise_()
        self.studio.activateWindow()

    def _register_global_hotkey(self) -> None:
        try:
            import keyboard  # noqa: PLC0415

            keyboard.add_hotkey(self.settings.hotkey_stop, self.stop_all)
        except Exception as exc:
            self._log(f"Global hotkey unavailable ({exc}); use STOP on the orb.")

    def save_settings(self) -> None:
        self.settings.save()

    def on_settings_saved(self) -> None:
        self.overlay.set_default_duration(self.settings.overlay_fade_seconds)
        self._log(
            f"Settings saved (live={self.settings.live_model}, thinking={self.settings.thinking_mode}, "
            f"bg_cursor={self.settings.separate_ai_cursor}, dry_run={self.settings.dry_run_mode})."
        )
        self.sync_all_ui()

    def on_accounts_changed(self) -> None:
        self._refresh_drawer_accounts()
        if self.studio is not None:
            self.studio.refresh_accounts()
        self.sync_all_ui()

    def _refresh_drawer_accounts(self) -> None:
        items = [(p.id, f"{p.label} [{p.tier.upper()}]") for p in self.key_store.profiles]
        self.drawer.set_accounts(items, self.key_store.active_profile_id)

    def select_account(self, profile_id: str) -> None:
        if profile_id == self.key_store.active_profile_id:
            return
        prof = self.key_store.set_active_profile(profile_id)
        self._log(f"Switched active account to '{prof.label}'.")
        self.on_accounts_changed()

    def _set_bg_cursor(self, enabled: bool) -> None:
        self.settings.separate_ai_cursor = enabled
        self.settings.save()
        self.last_activity = "Separate AI Cursor ON (mouse stays free)" if enabled else "Direct hardware cursor mode"
        self.sync_all_ui()

    def _set_dry_run(self, enabled: bool) -> None:
        self.settings.dry_run_mode = enabled
        self.settings.save()
        self.last_activity = "Dry-Run / Highlight-Only ON" if enabled else "Live desktop actions ON"
        self.sync_all_ui()

    def _set_thinking_mode(self, mode: str) -> None:
        self.settings.thinking_mode = mode  # type: ignore[assignment]
        self.settings.save()
        self.current_thinking = mode.upper()
        self.sync_all_ui()

    def set_mic(self, enabled: bool) -> None:
        self.mic_on = bool(enabled)
        self.live.set_mic_enabled(self.mic_on)
        self.sync_all_ui()

    def set_screen(self, enabled: bool) -> None:
        self.screen_on = bool(enabled)
        self.live.set_screen_enabled(self.screen_on)
        self.sync_all_ui()

    def toggle_live(self) -> None:
        if self.live.is_running:
            self.live.stop()
            self.last_activity = "Ending Live session…"
            self.sync_all_ui()
            return
        if not self.key_store.get_active_profile():
            self.open_studio(1)
            QMessageBox.information(self.studio, "API Key Required", "Please add a Gemini API key profile first.")
            return
        self._orb_state = "listening"
        self._status_text = "CONNECT"
        self.last_activity = "Connecting Live voice + screen…"
        self.live.start(mic_enabled=self.mic_on, screen_enabled=self.screen_on)
        self.sync_all_ui()

    def send_text_to_live(self, text: str) -> bool:
        if not self.live.is_running:
            self.last_activity = "Start Live Voice first to send a barge-in."
            self.sync_all_ui()
            return False
        self.live.send_text(text, mode="immediate")
        return True

    def run_helium_task(self, goal: str) -> None:
        if self.agent.is_running:
            self.last_activity = "Already working — press STOP first."
            self.sync_all_ui()
            return
        if not self.key_store.get_active_profile():
            self.open_studio(1)
            QMessageBox.information(self.studio, "API Key Required", "Please add a Gemini API key profile first.")
            return
        self._orb_state = "working"
        self._status_text = "WORKING"
        self.last_activity = f"Starting: {goal}"
        self._log(f"Starting Helium task: {goal}")
        self.sync_all_ui()
        threading.Thread(target=self.agent.run_task, args=(goal,), daemon=True).start()

    def _run_desktop_task_from_live(self, goal: str, complexity: str | None) -> str:
        self._log(f"[Voice -> Helium] {goal} (hint={complexity or 'auto'})")
        return self.agent.run_task(goal, complexity_hint=complexity)

    def test_ai_cursor(self) -> None:
        scr = self.orb.screen() or QApplication.primaryScreen()
        if scr is None:
            return
        g = scr.geometry()
        cx, cy = g.x() + g.width() // 2, g.y() + g.height() // 2
        self.ai_cursor.move_cursor(cx, cy, label="Hello from AI Cursor!", mode="click", duration_visible=3.2)
        self.ai_cursor.show_keyboard_hud("Ctrl + Shift + Esc", duration=2.8)
        self.overlay.show_highlight(cx, cy, "Virtual cursor & keyboard active", "ring", duration=2.8)
        self.last_activity = "Previewed AI Ghost Cursor & Virtual Keyboard HUD."
        self.sync_all_ui()

    def stop_all(self) -> None:
        if self.agent.is_running:
            self.agent.abort()
        if self.live.is_running:
            self.live.stop()
        self.overlay.clear_highlights()
        self.ai_cursor.clear()
        self._orb_state = "idle"
        self._status_text = "STOPPED"
        self.last_activity = "Stopped."
        self.sync_all_ui()

    def _show_overlay_highlight(self, x: int, y: int, label: str, style: str) -> None:
        if self.settings.show_overlay_highlights:
            self.overlay.show_highlight(x, y, label, style)

    def _move_ai_cursor(self, x: int, y: int, label: str, mode: str) -> None:
        if self.settings.show_overlay_highlights:
            self.ai_cursor.move_cursor(x, y, label=label, mode=mode)

    def _show_key_hud(self, key_text: str) -> None:
        if self.settings.show_overlay_highlights:
            self.ai_cursor.show_keyboard_hud(key_text)

    def _request_confirmation_from_worker(self, action_desc: str, reason: str) -> bool:
        with self._confirm_lock:
            self._confirm_event.clear()
            self._confirm_answer = False
            self._confirm_req_sig.emit(action_desc, reason)
            self._confirm_event.wait(timeout=60.0)
            return self._confirm_answer

    def _show_confirm_dialog(self, action_desc: str, reason: str) -> None:
        parent = self.studio if (self.studio and self.studio.isVisible()) else self.drawer
        resp = QMessageBox.warning(
            parent,
            "Confirm Sensitive Action",
            f"Gemini Helium Dive wants to perform:\n\n{action_desc}\n\nReason flagged: {reason}\n\nAllow this action?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        self._confirm_answer = resp == QMessageBox.StandardButton.Yes
        self._confirm_event.set()

    def _handle_agent_event(self, ev: AgentEvent) -> None:
        if ev.kind == "thinking":
            lvl = str((ev.data or {}).get("level", "auto")).upper()
            self.current_thinking = lvl
            self._orb_state = "working"
            self._status_text = f"THINK:{lvl[:4]}"
            self._log(f"🧠 {ev.message}")
        elif ev.kind == "yield":
            self._orb_state = "yield"
            self._status_text = "YIELDED"
            self._log(f"✋ {ev.message}")
        elif ev.kind == "frame" and ev.data and ev.data.get("bytes") and self.studio is not None:
            self.studio.set_preview_bytes(ev.data["bytes"])
        elif ev.kind == "quota":
            self._orb_state = "error"
            self._status_text = "QUOTA"
            self._log(f"⚠️ {ev.message}")
            self._prompt_switch_account(ev.message)
        elif ev.kind == "account_switched":
            self._log(f"🔁 {ev.message}")
            self.on_accounts_changed()
        elif ev.kind == "error":
            self._orb_state = "error"
            self._status_text = "ERROR"
            self._log(f"❌ {ev.message}")
        elif ev.kind == "done":
            self._orb_state = "listening" if self.live.is_running else "idle"
            self._status_text = "LIVE" if self.live.is_running else "DONE"
            self._log(ev.message)
        elif ev.kind == "step":
            self._log(f"▸ {ev.message}")
        else:
            self._log(ev.message)
        self.last_activity = ev.message
        if self.studio is not None and ev.kind in ("step", "quota", "error"):
            self.studio.accounts_tab.refresh()
        self.sync_all_ui()

    def _handle_live_event(self, ev: LiveEvent) -> None:
        if ev.kind == "screen_frame":
            if ev.data and ev.data.get("bytes") and self.studio is not None:
                self.studio.set_preview_bytes(ev.data["bytes"])
            return
        if ev.kind == "transcript":
            d = ev.data or {}
            if self.studio is not None:
                self.studio.append_transcript(str(d.get("source", "model")), str(d.get("transcript_id", "default")), ev.message)
            return
        if ev.kind == "connected":
            self._orb_state = "working" if self.agent.is_running else "listening"
            self._status_text = "LIVE"
        elif ev.kind == "disconnected":
            self._orb_state = "working" if self.agent.is_running else "idle"
            self._status_text = "WORKING" if self.agent.is_running else "IDLE"
        elif ev.kind == "quota":
            self._orb_state = "error"
            self._status_text = "QUOTA"
            self._prompt_switch_account(ev.message)
        elif ev.kind == "error":
            self._orb_state = "error"
            self._status_text = "ERROR"
        if ev.message:
            self.last_activity = ev.message
            self._log(f"[Live] {ev.message}")
        self.sync_all_ui()

    def _prompt_switch_account(self, message: str) -> None:
        parent = self.studio if (self.studio and self.studio.isVisible()) else self.drawer
        other = self.key_store.find_next_available(exclude_id=self.key_store.active_profile_id)
        if other is not None:
            resp = QMessageBox.warning(
                parent,
                "Quota / Rate Limit Reached",
                f"{message}\n\nSwitch active account to '{other.label}' now?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if resp == QMessageBox.StandardButton.Yes:
                self.key_store.set_active_profile(other.id)
                self.on_accounts_changed()
                self._log(f"Switched active account to '{other.label}'.")
        else:
            self.open_studio(1)
            QMessageBox.warning(
                self.studio,
                "Quota / Rate Limit Reached",
                f"{message}\n\nAdd another API key profile in 'Accounts & API Keys' or wait for cooldown.",
            )

    def _log(self, msg: str) -> None:
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        self._log_history.append(line)
        if len(self._log_history) > 500:
            self._log_history = self._log_history[-400:]
        if self.studio is not None:
            self.studio.append_log(line)

    def sync_all_ui(self) -> None:
        if not self.agent.is_running and not self.live.is_running and self._orb_state not in ("error", "yield"):
            self.current_thinking = self.settings.thinking_mode.upper()
        self.orb.set_orb_state(self._orb_state, thinking_tag=self.current_thinking)
        self.drawer.sync_state(
            orb_state=self._orb_state,
            status_text=self._status_text,
            activity=self.last_activity,
            live_active=self.live.is_running,
            mic_on=self.mic_on,
            screen_on=self.screen_on,
            bg_cursor=self.settings.separate_ai_cursor,
            dry_run=self.settings.dry_run_mode,
            thinking_mode=self.settings.thinking_mode,
        )
        if self.studio is not None:
            self.studio.sync_status()

    def quit_app(self) -> None:
        self.is_quitting = True
        self.stop_all()
        try:
            import keyboard  # noqa: PLC0415

            keyboard.unhook_all_hotkeys()
        except Exception:
            pass
        self.drawer.close()
        self.orb.close()
        self.ai_cursor.close()
        self.overlay.close()
        if self.studio is not None:
            self.studio.close()
        QApplication.quit()
