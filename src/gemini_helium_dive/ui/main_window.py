"""Main Studio Window wiring Live Voice/Screen, Helium Computer Use, Overlay & Accounts."""

from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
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
from ..computer_use_agent import AgentEvent, ComputerUseAgent
from ..config import AppSettings
from ..key_store import KeyStore
from ..live_session import LiveEvent, LiveSessionController
from ..overlay import ScreenOverlay
from .accounts_tab import AccountsTab
from .mini_pill import MiniPill
from .settings_tab import SettingsTab


class MainWindow(QMainWindow):
    _agent_event_sig = Signal(object)
    _live_event_sig = Signal(object)
    _highlight_sig = Signal(int, int, str, str)
    _confirm_req_sig = Signal(str, str)

    def __init__(self, icon_path: Path | None = None) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} v{__version__}")
        self.resize(1040, 720)
        self.setMinimumSize(860, 580)
        if icon_path and icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self.settings = AppSettings.load()
        self.key_store = KeyStore()
        self.overlay = ScreenOverlay(default_duration=self.settings.overlay_fade_seconds)
        self.mini_pill = MiniPill()

        self._current_thinking = self.settings.thinking_mode.upper()
        self._last_task_running = False
        self._confirm_lock = threading.Lock()
        self._confirm_event = threading.Event()
        self._confirm_answer = False
        self._transcript_lines: dict[str, str] = {}
        self._transcript_order: list[str] = []

        self.agent = ComputerUseAgent(
            key_store=self.key_store,
            get_settings=lambda: self.settings,
            on_event=lambda ev: self._agent_event_sig.emit(ev),
            highlight_callback=lambda x, y, lbl, st: self._highlight_sig.emit(x, y, lbl, st),
            confirm_callback=self._request_confirmation_from_worker,
        )

        self.live = LiveSessionController(
            key_store=self.key_store,
            get_settings=lambda: self.settings,
            on_event=lambda ev: self._live_event_sig.emit(ev),
            on_highlight=lambda x, y, lbl, st: self._highlight_sig.emit(x, y, lbl, st),
            on_run_desktop_task=self._run_desktop_task_from_live,
            on_stop_desktop_task=self._stop_all,
        )

        # Cross-thread signals
        self._agent_event_sig.connect(self._handle_agent_event)
        self._live_event_sig.connect(self._handle_live_event)
        self._highlight_sig.connect(self._show_overlay_highlight)
        self._confirm_req_sig.connect(self._show_confirm_dialog)

        self._build_ui()
        self._wire_mini_pill()
        self._register_global_hotkey()
        self._refresh_account_dropdown()
        self._sync_status_ui()

        if self.settings.show_mini_pill_on_start:
            self.mini_pill.move(40, 40)
            self.mini_pill.show()

        self._ui_timer = QTimer(self)
        self._ui_timer.setInterval(500)
        self._ui_timer.timeout.connect(self._sync_status_ui)
        self._ui_timer.start()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # Top bar with branding, live account switcher, thinking pill, emergency stop
        top = QFrame()
        top.setObjectName("Card")
        tl = QHBoxLayout(top)
        tl.setContentsMargins(14, 10, 14, 10)
        tl.setSpacing(10)

        brand_col = QVBoxLayout()
        title = QLabel(f"✦  {APP_NAME}")
        title.setObjectName("Title")
        brand_col.addWidget(title)
        sub = QLabel("Live Voice + Screen Sharing + Auto-Thinking Gemini Helium Desktop Agent")
        sub.setObjectName("Subtitle")
        brand_col.addWidget(sub)
        tl.addLayout(brand_col)

        tl.addStretch(1)

        tl.addWidget(QLabel("Account:"))
        self.account_combo = QComboBox()
        self.account_combo.setMinimumWidth(190)
        self.account_combo.currentIndexChanged.connect(self._on_top_account_changed)
        tl.addWidget(self.account_combo)

        self.thinking_badge = QLabel("THINK: AUTO")
        self.thinking_badge.setObjectName("Badge")
        tl.addWidget(self.thinking_badge)

        self.pill_btn = QPushButton("Mini Pill")
        self.pill_btn.clicked.connect(self._toggle_mini_pill)
        tl.addWidget(self.pill_btn)

        self.stop_btn = QPushButton("STOP (Ctrl+Shift+Esc)")
        self.stop_btn.setObjectName("Danger")
        self.stop_btn.clicked.connect(self._stop_all)
        tl.addWidget(self.stop_btn)
        root.addWidget(top)

        # Main tabs
        self.tabs = QTabWidget()
        self.assistant_tab = self._build_assistant_tab()
        self.accounts_tab = AccountsTab(
            key_store=self.key_store,
            get_settings=lambda: self.settings,
            save_settings=self._save_settings,
        )
        self.accounts_tab.active_account_changed.connect(self._refresh_account_dropdown)

        self.settings_tab = SettingsTab(
            get_settings=lambda: self.settings,
            save_settings=self._save_settings,
        )
        self.settings_tab.settings_saved.connect(self._on_settings_saved)

        self.tabs.addTab(self.assistant_tab, "Assistant & Live")
        self.tabs.addTab(self.accounts_tab, "Accounts & API Keys")
        self.tabs.addTab(self.settings_tab, "Settings")
        root.addWidget(self.tabs, 1)

        # Footer status line
        self.footer_label = QLabel("Ready. Add a Gemini API key in 'Accounts & API Keys' to begin.")
        self.footer_label.setStyleSheet("color: #94a3b8; font-size: 12px; padding-left: 4px;")
        root.addWidget(self.footer_label)

    def _build_assistant_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        # Live Voice / Screen Controls Card
        ctrl = QFrame()
        ctrl.setObjectName("Card")
        cl = QHBoxLayout(ctrl)
        cl.setContentsMargins(12, 10, 12, 10)
        cl.setSpacing(8)

        self.live_btn = QPushButton("Start Live Voice + Screen")
        self.live_btn.setObjectName("Success")
        self.live_btn.clicked.connect(self._toggle_live)
        cl.addWidget(self.live_btn)

        self.mic_btn = QPushButton("Mic: ON")
        self.mic_btn.setCheckable(True)
        self.mic_btn.setChecked(True)
        self.mic_btn.toggled.connect(self._on_mic_toggled)
        cl.addWidget(self.mic_btn)

        self.screen_btn = QPushButton("Screen Share: ON")
        self.screen_btn.setCheckable(True)
        self.screen_btn.setChecked(True)
        self.screen_btn.toggled.connect(self._on_screen_toggled)
        cl.addWidget(self.screen_btn)

        self.test_ring_btn = QPushButton("Test Overlay")
        self.test_ring_btn.clicked.connect(self._test_overlay)
        cl.addWidget(self.test_ring_btn)

        cl.addStretch(1)
        self.quota_badge = QLabel("Helium: 0 / 20")
        self.quota_badge.setObjectName("BadgeOk")
        cl.addWidget(self.quota_badge)
        layout.addWidget(ctrl)

        # Prompt / Desktop Task Input Card
        task_card = QFrame()
        task_card.setObjectName("Card")
        tl = QHBoxLayout(task_card)
        tl.setContentsMargins(12, 10, 12, 10)
        tl.setSpacing(8)

        self.prompt_edit = QLineEdit()
        self.prompt_edit.setPlaceholderText(
            "Ask Gemini to do a desktop task (e.g., 'Open Notepad and type hello') or send a Live text barge-in..."
        )
        self.prompt_edit.returnPressed.connect(self._run_helium_task_clicked)
        tl.addWidget(self.prompt_edit, 1)

        self.send_live_btn = QPushButton("Send to Live")
        self.send_live_btn.clicked.connect(self._send_text_to_live)
        tl.addWidget(self.send_live_btn)

        self.run_task_btn = QPushButton("Run with Helium")
        self.run_task_btn.setObjectName("Primary")
        self.run_task_btn.clicked.connect(self._run_helium_task_clicked)
        tl.addWidget(self.run_task_btn)
        layout.addWidget(task_card)

        # Split view: Left = Live transcript + Action log, Right = Screen preview
        splitter = QSplitter(Qt.Orientation.Horizontal)

        left_widget = QWidget()
        ll = QVBoxLayout(left_widget)
        ll.setContentsMargins(0, 0, 6, 0)
        ll.addWidget(QLabel("Live Conversation & Transcript"))
        self.transcript_box = QPlainTextEdit()
        self.transcript_box.setReadOnly(True)
        self.transcript_box.setMaximumBlockCount(400)
        self.transcript_box.setPlaceholderText("Live voice transcripts appear here...")
        ll.addWidget(self.transcript_box, 1)

        ll.addWidget(QLabel("Helium Action Log & Thinking Decisions"))
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumBlockCount(600)
        self.log_box.setPlaceholderText("Auto thinking-level choices, screen actions, and status logs appear here...")
        ll.addWidget(self.log_box, 1)
        splitter.addWidget(left_widget)

        right_widget = QFrame()
        right_widget.setObjectName("Card")
        rl = QVBoxLayout(right_widget)
        rl.setContentsMargins(10, 10, 10, 10)
        rl.addWidget(QLabel("Shared Screen Preview"))
        self.preview_label = QLabel("No frame captured yet")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setMinimumSize(300, 180)
        self.preview_label.setStyleSheet("background-color: #0b1224; border-radius: 8px; color: #64748b;")
        rl.addWidget(self.preview_label, 1)

        self.clear_btn = QPushButton("Clear Logs")
        self.clear_btn.clicked.connect(self._clear_logs)
        rl.addWidget(self.clear_btn)
        splitter.addWidget(right_widget)

        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter, 1)
        return page

    def _wire_mini_pill(self) -> None:
        self.mini_pill.toggle_live.connect(self._toggle_live)
        self.mini_pill.toggle_mic.connect(lambda: self.mic_btn.setChecked(not self.mic_btn.isChecked()))
        self.mini_pill.toggle_screen.connect(lambda: self.screen_btn.setChecked(not self.screen_btn.isChecked()))
        self.mini_pill.stop_all.connect(self._stop_all)
        self.mini_pill.open_main.connect(self._restore_main)

    def _register_global_hotkey(self) -> None:
        try:
            import keyboard  # noqa: PLC0415

            keyboard.add_hotkey(self.settings.hotkey_stop, self._stop_all)
        except Exception as exc:
            self._append_log(f"Global hotkey unavailable ({exc}); use the STOP button instead.")

    def _save_settings(self) -> None:
        self.settings.save()

    def _on_settings_saved(self) -> None:
        self.overlay.set_default_duration(self.settings.overlay_fade_seconds)
        self._append_log(
            f"Settings saved (live={self.settings.live_model}, helium={self.settings.helium_model}, "
            f"thinking={self.settings.thinking_mode}, router={self.settings.router_mode}, dry_run={self.settings.dry_run_mode})."
        )
        self._sync_status_ui()

    def _refresh_account_dropdown(self) -> None:
        self.key_store.load()
        self.account_combo.blockSignals(True)
        self.account_combo.clear()
        if not self.key_store.profiles:
            self.account_combo.addItem("(No API key added)", None)
        else:
            active_idx = 0
            for idx, prof in enumerate(self.key_store.profiles):
                tag = f"{prof.label} [{prof.tier.upper()}]"
                self.account_combo.addItem(tag, prof.id)
                if prof.id == self.key_store.active_profile_id:
                    active_idx = idx
            self.account_combo.setCurrentIndex(active_idx)
        self.account_combo.blockSignals(False)
        self._sync_status_ui()

    def _on_top_account_changed(self, _index: int) -> None:
        pid = self.account_combo.currentData()
        if pid:
            prof = self.key_store.set_active_profile(pid)
            self._append_log(f"Switched active account to '{prof.label}'.")
            self.accounts_tab.refresh()
            self._sync_status_ui()

    def _toggle_live(self) -> None:
        if self.live.is_running:
            self.live.stop()
            self._append_log("Stopping Live voice session...")
            return
        if not self.key_store.get_active_profile():
            self.tabs.setCurrentWidget(self.accounts_tab)
            QMessageBox.information(self, "API Key Required", "Please add a Gemini API key profile first.")
            return
        self.live.start(mic_enabled=self.mic_btn.isChecked(), screen_enabled=self.screen_btn.isChecked())
        self._sync_status_ui()

    def _on_mic_toggled(self, checked: bool) -> None:
        self.mic_btn.setText("Mic: ON" if checked else "Mic: OFF")
        self.live.set_mic_enabled(checked)
        self._sync_status_ui()

    def _on_screen_toggled(self, checked: bool) -> None:
        self.screen_btn.setText("Screen Share: ON" if checked else "Screen Share: OFF")
        self.live.set_screen_enabled(checked)
        self._sync_status_ui()

    def _send_text_to_live(self) -> None:
        text = self.prompt_edit.text().strip()
        if not text:
            return
        if not self.live.is_running:
            QMessageBox.information(self, "Live Not Active", "Start the Live voice session first, or click 'Run with Helium'.")
            return
        self.live.send_text(text, mode="immediate")
        self.prompt_edit.clear()

    def _run_helium_task_clicked(self) -> None:
        goal = self.prompt_edit.text().strip()
        if not goal:
            return
        if self.agent.is_running:
            QMessageBox.information(self, "Busy", "A desktop task is already running. Press STOP first.")
            return
        if not self.key_store.get_active_profile():
            self.tabs.setCurrentWidget(self.accounts_tab)
            QMessageBox.information(self, "API Key Required", "Please add a Gemini API key profile first.")
            return
        self.prompt_edit.clear()
        self._append_log(f"Starting Helium task: {goal}")
        threading.Thread(target=self.agent.run_task, args=(goal,), daemon=True).start()

    def _run_desktop_task_from_live(self, goal: str, complexity: str | None) -> str:
        self._append_log(f"[Voice -> Helium] {goal} (hint={complexity or 'auto'})")
        return self.agent.run_task(goal, complexity_hint=complexity)

    def _stop_all(self) -> None:
        if self.agent.is_running:
            self.agent.abort()
        if self.live.is_running:
            self.live.stop()
        self.overlay.clear_highlights()
        self.footer_label.setText("Emergency STOP triggered.")
        self._sync_status_ui()

    def _test_overlay(self) -> None:
        geo = self.screen().geometry()
        cx = geo.x() + geo.width() // 2
        cy = geo.y() + geo.height() // 2
        self.overlay.show_highlight(cx, cy, "Gemini Helium Dive overlay ready!", "arrow", duration=3.0)

    def _toggle_mini_pill(self) -> None:
        if self.mini_pill.isVisible():
            self.mini_pill.hide()
        else:
            self.mini_pill.show()
            self.mini_pill.raise_()

    def _restore_main(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _show_overlay_highlight(self, x: int, y: int, label: str, style: str) -> None:
        if self.settings.show_overlay_highlights:
            self.overlay.show_highlight(x, y, label, style)

    def _request_confirmation_from_worker(self, action_desc: str, reason: str) -> bool:
        with self._confirm_lock:
            self._confirm_event.clear()
            self._confirm_answer = False
            self._confirm_req_sig.emit(action_desc, reason)
            self._confirm_event.wait(timeout=60.0)
            return self._confirm_answer

    def _show_confirm_dialog(self, action_desc: str, reason: str) -> None:
        resp = QMessageBox.warning(
            self,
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
            self._current_thinking = lvl
            self.thinking_badge.setText(f"THINK: {lvl}")
            self._append_log(f"🧠 {ev.message}")
        elif ev.kind == "frame" and ev.data and ev.data.get("bytes"):
            self._set_preview_bytes(ev.data["bytes"])
        elif ev.kind == "quota":
            self._append_log(f"⚠️ {ev.message}")
            self.accounts_tab.refresh()
            self._prompt_switch_account(ev.message)
        elif ev.kind == "account_switched":
            self._append_log(f"🔁 {ev.message}")
            self._refresh_account_dropdown()
            self.accounts_tab.refresh()
        elif ev.kind == "error":
            self._append_log(f"❌ {ev.message}")
            self.accounts_tab.refresh()
        elif ev.kind == "step":
            self._append_log(f"▸ {ev.message}")
            self.accounts_tab.refresh()
        else:
            self._append_log(ev.message)
        self.footer_label.setText(ev.message[:140])
        self._sync_status_ui()

    def _handle_live_event(self, ev: LiveEvent) -> None:
        if ev.kind == "screen_frame" and ev.data and ev.data.get("bytes"):
            self._set_preview_bytes(ev.data["bytes"])
            return
        if ev.kind == "transcript":
            d = ev.data or {}
            tid = str(d.get("transcript_id", "default"))
            src = str(d.get("source", "model")).upper()
            key = f"{src}:{tid}"
            if key not in self._transcript_lines:
                self._transcript_order.append(key)
                self._transcript_lines[key] = ""
                if len(self._transcript_order) > 40:
                    old = self._transcript_order.pop(0)
                    self._transcript_lines.pop(old, None)
            self._transcript_lines[key] += ev.message
            rendered = "\n".join(f"[{k.split(':', 1)[0]}] {self._transcript_lines[k]}" for k in self._transcript_order)
            self.transcript_box.setPlainText(rendered)
            sb = self.transcript_box.verticalScrollBar()
            sb.setValue(sb.maximum())
            return
        if ev.kind == "quota":
            self._append_log(f"⚠️ {ev.message}")
            self.accounts_tab.refresh()
            self._prompt_switch_account(ev.message)
        elif ev.kind == "error":
            self._append_log(f"❌ {ev.message}")
            self.accounts_tab.refresh()
        elif ev.message:
            self._append_log(f"[Live] {ev.message}")
        if ev.message:
            self.footer_label.setText(ev.message[:140])
        self._sync_status_ui()

    def _prompt_switch_account(self, message: str) -> None:
        other = self.key_store.find_next_available(exclude_id=self.key_store.active_profile_id)
        if other is not None:
            resp = QMessageBox.warning(
                self,
                "Quota / Rate Limit Reached",
                f"{message}\n\nSwitch active account to '{other.label}' now?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if resp == QMessageBox.StandardButton.Yes:
                self.key_store.set_active_profile(other.id)
                self._refresh_account_dropdown()
                self.accounts_tab.refresh()
                self._append_log(f"Switched active account to '{other.label}'.")
        else:
            QMessageBox.warning(
                self,
                "Quota / Rate Limit Reached",
                f"{message}\n\nAdd another API key profile in 'Accounts & API Keys' or wait for cooldown.",
            )
            self.tabs.setCurrentWidget(self.accounts_tab)

    def _set_preview_bytes(self, data: bytes) -> None:
        pm = QPixmap()
        if pm.loadFromData(data):
            scaled = pm.scaled(
                self.preview_label.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.preview_label.setPixmap(scaled)

    def _append_log(self, line: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        self.log_box.appendPlainText(f"[{stamp}] {line}")

    def _clear_logs(self) -> None:
        self.log_box.clear()
        self.transcript_box.clear()
        self._transcript_lines.clear()
        self._transcript_order.clear()

    def _sync_status_ui(self) -> None:
        live_on = self.live.is_running
        task_on = self.agent.is_running
        self.live_btn.setText("End Live Session" if live_on else "Start Live Voice + Screen")
        self.live_btn.setObjectName("Danger" if live_on else "Success")
        self.live_btn.style().unpolish(self.live_btn)
        self.live_btn.style().polish(self.live_btn)

        self.run_task_btn.setEnabled(not task_on)
        prof = self.key_store.get_active_profile()
        if prof:
            if prof.tier == "free":
                self.quota_badge.setText(f"Helium: {prof.requests_today}/{prof.daily_limit_hint}")
                warn = prof.is_cooling_down() or prof.requests_today >= prof.daily_limit_hint
                self.quota_badge.setObjectName("BadgeWarn" if warn else "BadgeOk")
            else:
                self.quota_badge.setText(f"Helium calls: {prof.requests_today} (PAID)")
                self.quota_badge.setObjectName("BadgeOk")
            self.quota_badge.style().unpolish(self.quota_badge)
            self.quota_badge.style().polish(self.quota_badge)
            acct_name = prof.label
        else:
            self.quota_badge.setText("No API Key")
            self.quota_badge.setObjectName("BadgeWarn")
            self.quota_badge.style().unpolish(self.quota_badge)
            self.quota_badge.style().polish(self.quota_badge)
            acct_name = "No key"

        if not task_on:
            self._current_thinking = self.settings.thinking_mode.upper()
            self.thinking_badge.setText(f"THINK: {self._current_thinking}")

        self.mini_pill.update_state(
            live_active=live_on,
            task_active=task_on,
            mic_on=self.mic_btn.isChecked(),
            screen_on=self.screen_btn.isChecked(),
            account_name=acct_name,
            thinking_level=self._current_thinking,
        )

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self._stop_all()
        try:
            import keyboard  # noqa: PLC0415

            keyboard.unhook_all_hotkeys()
        except Exception:
            pass
        self.mini_pill.close()
        self.overlay.close()
        super().closeEvent(event)
