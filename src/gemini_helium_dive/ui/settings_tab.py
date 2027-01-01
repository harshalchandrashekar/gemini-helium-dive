"""Settings tab for models, auto thinking router, screen capture, audio & safety."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..config import CURATED_VOICES, VALID_THINKING_LEVELS, AppSettings
from ..screen_capture import list_monitors
from ..uia_inspector import detect_cua_driver


def _list_audio_devices() -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    inputs: list[tuple[int, str]] = []
    outputs: list[tuple[int, str]] = []
    try:
        import sounddevice as sd  # noqa: PLC0415

        for idx, dev in enumerate(sd.query_devices()):
            name = str(dev.get("name", f"Device {idx}"))
            if dev.get("max_input_channels", 0) > 0:
                inputs.append((idx, name))
            if dev.get("max_output_channels", 0) > 0:
                outputs.append((idx, name))
    except Exception:
        pass
    return inputs, outputs


class SettingsTab(QWidget):
    settings_saved = Signal()

    def __init__(
        self,
        get_settings: Callable[[], AppSettings],
        save_settings: Callable[[], None],
    ) -> None:
        super().__init__()
        self.get_settings = get_settings
        self.save_settings = save_settings

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(scroll.Shape.NoFrame)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setSpacing(12)

        # Models & Thinking Group
        grp_models = QGroupBox("Models & Automatic Thinking-Level Router")
        fm = QFormLayout(grp_models)

        self.live_model_combo = QComboBox()
        self.live_model_combo.addItem("gemini-live-1 (Stable · 70+ langs · Recommended)", "gemini-live-1")
        self.live_model_combo.addItem("gemini-live-duplex-1 (Preview · Full-duplex English)", "gemini-live-duplex-1")
        fm.addRow("Live voice model:", self.live_model_combo)

        self.live_voice_combo = QComboBox()
        self.live_voice_combo.setEditable(True)
        for v in CURATED_VOICES:
            self.live_voice_combo.addItem(v)
        fm.addRow("Voice:", self.live_voice_combo)

        self.live_think_combo = QComboBox()
        for lvl in ("minimal", "low", "medium", "high"):
            self.live_think_combo.addItem(lvl, lvl)
        fm.addRow("Live session thinking:", self.live_think_combo)

        self.helium_model_combo = QComboBox()
        self.helium_model_combo.setEditable(True)
        self.helium_model_combo.addItems(["gemini-helium", "gemini-4-neon", "gemini-4-carbon"])
        fm.addRow("Desktop action model:", self.helium_model_combo)

        self.thinking_mode_combo = QComboBox()
        self.thinking_mode_combo.addItem("AUTO (Dynamically switch per task & escalate on stalls)", "auto")
        for lvl in VALID_THINKING_LEVELS:
            self.thinking_mode_combo.addItem(f"Locked: {lvl}", lvl)
        fm.addRow("Helium thinking mode:", self.thinking_mode_combo)

        self.router_mode_combo = QComboBox()
        self.router_mode_combo.addItem("Heuristic + Stall Escalation (0 extra API calls — best for Free Tier)", "heuristic")
        self.router_mode_combo.addItem("Gemini Decision 2 AI Router (uses extra API call on step 1)", "decision_api")
        fm.addRow("Auto-router method:", self.router_mode_combo)
        layout.addWidget(grp_models)

        # Screen & Audio Group
        grp_io = QGroupBox("Screen Capture & Audio Devices")
        fio = QFormLayout(grp_io)

        self.monitor_combo = QComboBox()
        for mon in list_monitors():
            self.monitor_combo.addItem(mon.label, mon.index)
        if self.monitor_combo.count() == 0:
            self.monitor_combo.addItem("Display 1 (Primary)", 1)
        fio.addRow("Target monitor:", self.monitor_combo)

        self.fps_spin = QDoubleSpinBox()
        self.fps_spin.setRange(0.2, 1.0)
        self.fps_spin.setSingleStep(0.1)
        self.fps_spin.setSuffix(" FPS")
        fio.addRow("Live screen rate:", self.fps_spin)

        self.live_width_spin = QSpinBox()
        self.live_width_spin.setRange(480, 1280)
        self.live_width_spin.setSingleStep(64)
        self.live_width_spin.setSuffix(" px")
        fio.addRow("Live frame width:", self.live_width_spin)

        self.action_width_spin = QSpinBox()
        self.action_width_spin.setRange(800, 1920)
        self.action_width_spin.setSingleStep(64)
        self.action_width_spin.setSuffix(" px")
        fio.addRow("Action screenshot width:", self.action_width_spin)

        inputs, outputs = _list_audio_devices()
        self.mic_combo = QComboBox()
        self.mic_combo.addItem("System Default Microphone", None)
        for idx, name in inputs:
            self.mic_combo.addItem(f"[{idx}] {name}", idx)
        fio.addRow("Microphone:", self.mic_combo)

        self.speaker_combo = QComboBox()
        self.speaker_combo.addItem("System Default Speakers", None)
        for idx, name in outputs:
            self.speaker_combo.addItem(f"[{idx}] {name}", idx)
        fio.addRow("Speakers / Headphones:", self.speaker_combo)

        tip = QLabel("Tip: Headphones are recommended so speaker audio doesn't trigger echo interruptions.")
        tip.setStyleSheet("color: #94a3b8; font-size: 11px;")
        fio.addRow("", tip)
        layout.addWidget(grp_io)

        # Free Tier & Safety Group
        grp_safe = QGroupBox("Safety, Overlay & Free-Tier Quota Guards")
        fs = QFormLayout(grp_safe)

        self.max_steps_spin = QSpinBox()
        self.max_steps_spin.setRange(1, 50)
        fs.addRow("Max steps per task:", self.max_steps_spin)

        self.throttle_spin = QDoubleSpinBox()
        self.throttle_spin.setRange(0.0, 60.0)
        self.throttle_spin.setSingleStep(0.5)
        self.throttle_spin.setSuffix(" sec")
        fs.addRow("Min fixed gap (0 = adaptive):", self.throttle_spin)

        self.rpm_spin = QSpinBox()
        self.rpm_spin.setRange(1, 120)
        fs.addRow("Free-tier RPM cap:", self.rpm_spin)

        self.delay_spin = QDoubleSpinBox()
        self.delay_spin.setRange(0.1, 5.0)
        self.delay_spin.setSingleStep(0.1)
        self.delay_spin.setSuffix(" sec")
        fs.addRow("Settle delay after click:", self.delay_spin)

        self.fade_spin = QDoubleSpinBox()
        self.fade_spin.setRange(1.0, 15.0)
        self.fade_spin.setSingleStep(0.5)
        self.fade_spin.setSuffix(" sec")
        fs.addRow("Overlay fade time:", self.fade_spin)

        self.bg_cursor_chk = QCheckBox(
            "Separate AI Ghost Cursor & Virtual Keyboard (background UIA/PostMessage — keeps your mouse free)"
        )
        fs.addRow(self.bg_cursor_chk)

        self.yield_chk = QCheckBox(
            "Yield immediately if I move my real physical mouse during fallback takeover"
        )
        fs.addRow(self.yield_chk)

        self.dry_run_chk = QCheckBox("Dry-Run / Highlight-Only Mode (never move mouse or type — great for testing)")
        fs.addRow(self.dry_run_chk)

        self.guide_fallback_chk = QCheckBox("Fallback to Guide/Tool mode if built-in computer_use is unavailable on a key")
        fs.addRow(self.guide_fallback_chk)

        self.confirm_chk = QCheckBox("Ask confirmation before destructive/payment/delete/send actions")
        fs.addRow(self.confirm_chk)

        self.prompt_inj_chk = QCheckBox("Enable screenshot prompt-injection detection (computer_use)")
        fs.addRow(self.prompt_inj_chk)

        self.uia_chk = QCheckBox("Attach Windows Accessibility Tree (UIA) coordinates (higher accuracy, fewer API calls)")
        fs.addRow(self.uia_chk)

        cua_row = QHBoxLayout()
        self.cua_status_label = QLabel("")
        self.cua_status_label.setStyleSheet("color: #94a3b8; font-size: 11px;")
        self.cua_detect_btn = QPushButton("Detect Cua Driver")
        self.cua_detect_btn.clicked.connect(self._refresh_cua_status)
        cua_row.addWidget(self.cua_status_label, 1)
        cua_row.addWidget(self.cua_detect_btn)
        fs.addRow("Cua Driver (optional):", cua_row)

        cua_tip = QLabel(
            "Optional plugin (from github.com/trycua/cua): run `irm https://cua.ai/driver/install.ps1 | iex` "
            "in PowerShell to install Cua Driver on Windows. Built-in UIA works without it."
        )
        cua_tip.setWordWrap(True)
        cua_tip.setStyleSheet("color: #64748b; font-size: 11px;")
        fs.addRow("", cua_tip)

        self.overlay_chk = QCheckBox("Show glowing click-through highlights & intent labels on screen")
        fs.addRow(self.overlay_chk)

        self.pill_chk = QCheckBox("Start minimized as floating animated Webcam Orb (click orb for controls)")
        fs.addRow(self.pill_chk)

        self.custom_prompt_edit = QPlainTextEdit()
        self.custom_prompt_edit.setFixedHeight(74)
        self.custom_prompt_edit.setPlaceholderText("Optional extra instructions for the Live assistant persona...")
        fs.addRow("Extra voice instructions:", self.custom_prompt_edit)
        layout.addWidget(grp_safe)

        layout.addStretch(1)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color: #5eead4;")
        btn_row.addWidget(self.status_label)
        self.save_btn = QPushButton("Save Settings")
        self.save_btn.setObjectName("Primary")
        self.save_btn.clicked.connect(self._save)
        btn_row.addWidget(self.save_btn)
        outer.addLayout(btn_row)

        self.load_from_settings()

    def load_from_settings(self) -> None:
        s = self.get_settings()
        self._set_combo_data(self.live_model_combo, s.live_model)
        self.live_voice_combo.setCurrentText(s.live_voice)
        self._set_combo_data(self.live_think_combo, s.live_thinking_level)
        self.helium_model_combo.setCurrentText(s.helium_model)
        self._set_combo_data(self.thinking_mode_combo, s.thinking_mode)
        self._set_combo_data(self.router_mode_combo, s.router_mode)
        self._set_combo_data(self.monitor_combo, s.monitor_index)
        self.fps_spin.setValue(s.screen_fps)
        self.live_width_spin.setValue(s.live_jpeg_max_width)
        self.action_width_spin.setValue(s.action_image_max_width)
        self._set_combo_data(self.mic_combo, s.input_device_index)
        self._set_combo_data(self.speaker_combo, s.output_device_index)
        self.max_steps_spin.setValue(s.max_steps_per_task)
        self.throttle_spin.setValue(s.min_request_interval_sec)
        self.rpm_spin.setValue(s.rpm_limit_free)
        self.delay_spin.setValue(s.action_delay_sec)
        self.fade_spin.setValue(s.overlay_fade_seconds)
        self.bg_cursor_chk.setChecked(s.separate_ai_cursor)
        self.yield_chk.setChecked(s.yield_on_user_mouse)
        self.dry_run_chk.setChecked(s.dry_run_mode)
        self.guide_fallback_chk.setChecked(s.guide_mode_fallback)
        self.confirm_chk.setChecked(s.confirm_destructive_actions)
        self.prompt_inj_chk.setChecked(s.prompt_injection_detection)
        self.uia_chk.setChecked(s.use_accessibility_tree)
        self._refresh_cua_status()
        self.overlay_chk.setChecked(s.show_overlay_highlights)
        self.pill_chk.setChecked(s.start_minimized_to_orb)
        self.custom_prompt_edit.setPlainText(s.custom_system_prompt)

    @staticmethod
    def _set_combo_data(combo: QComboBox, value: object) -> None:
        for i in range(combo.count()):
            if combo.itemData(i) == value:
                combo.setCurrentIndex(i)
                return

    def _refresh_cua_status(self) -> None:
        found, msg = detect_cua_driver()
        self.cua_status_label.setText(msg)
        self.cua_status_label.setStyleSheet(
            "color: #5eead4; font-size: 11px;" if found else "color: #94a3b8; font-size: 11px;"
        )

    def _save(self) -> None:
        s = self.get_settings()
        s.live_model = self.live_model_combo.currentData()
        s.live_voice = self.live_voice_combo.currentText().strip() or "Fola"
        s.live_thinking_level = self.live_think_combo.currentData()
        s.helium_model = self.helium_model_combo.currentText().strip() or "gemini-helium"
        s.thinking_mode = self.thinking_mode_combo.currentData()
        s.router_mode = self.router_mode_combo.currentData()
        s.monitor_index = int(self.monitor_combo.currentData() or 1)
        s.screen_fps = float(self.fps_spin.value())
        s.live_jpeg_max_width = int(self.live_width_spin.value())
        s.action_image_max_width = int(self.action_width_spin.value())
        s.input_device_index = self.mic_combo.currentData()
        s.output_device_index = self.speaker_combo.currentData()
        s.max_steps_per_task = int(self.max_steps_spin.value())
        s.min_request_interval_sec = float(self.throttle_spin.value())
        s.rpm_limit_free = int(self.rpm_spin.value())
        s.action_delay_sec = float(self.delay_spin.value())
        s.overlay_fade_seconds = float(self.fade_spin.value())
        s.separate_ai_cursor = self.bg_cursor_chk.isChecked()
        s.yield_on_user_mouse = self.yield_chk.isChecked()
        s.dry_run_mode = self.dry_run_chk.isChecked()
        s.guide_mode_fallback = self.guide_fallback_chk.isChecked()
        s.confirm_destructive_actions = self.confirm_chk.isChecked()
        s.prompt_injection_detection = self.prompt_inj_chk.isChecked()
        s.use_accessibility_tree = self.uia_chk.isChecked()
        s.show_overlay_highlights = self.overlay_chk.isChecked()
        s.start_minimized_to_orb = self.pill_chk.isChecked()
        s.custom_system_prompt = self.custom_prompt_edit.toPlainText().strip()
        s.clamp()
        self.save_settings()
        self.load_from_settings()
        self.status_label.setText("Saved ✓")
        self.settings_saved.emit()
