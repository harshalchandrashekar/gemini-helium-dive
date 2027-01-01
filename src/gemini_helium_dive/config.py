"""Application paths and persistent settings (no secrets stored here)."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

from . import APP_NAME

ThinkingMode = Literal["auto", "minimal", "low", "medium", "high", "xhigh"]
LiveModelName = Literal["gemini-live-1", "gemini-live-duplex-1"]
RouterMode = Literal["heuristic", "decision_api"]

VALID_THINKING_LEVELS = ("minimal", "low", "medium", "high", "xhigh")
LIVE_MODELS = ("gemini-live-1", "gemini-live-duplex-1")
DEFAULT_HELIUM_MODEL = "gemini-helium"
DEFAULT_DECISION_MODEL = "gemini-decision-2"
DEFAULT_VOICE = "Fola"

CURATED_VOICES = (
    "Fola",
    "Zephyr",
    "Puck",
    "Charon",
    "Kore",
    "Fenrir",
    "Aoede",
    "Leda",
    "Orus",
)


def get_app_data_dir() -> Path:
    """Return the per-user writable application data directory."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        base = Path(appdata) / "GeminiHeliumDive"
    else:
        base = Path.home() / ".gemini_helium_dive"
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_logs_dir() -> Path:
    logs = get_app_data_dir() / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    return logs


def get_settings_path() -> Path:
    return get_app_data_dir() / "settings.json"


def get_profiles_path() -> Path:
    return get_app_data_dir() / "profiles.json"


@dataclass
class AppSettings:
    """Non-secret user preferences persisted in settings.json."""

    live_model: LiveModelName = "gemini-live-1"
    live_voice: str = DEFAULT_VOICE
    live_language: str = "en-US"
    live_thinking_level: str = "low"
    helium_model: str = DEFAULT_HELIUM_MODEL
    decision_model: str = DEFAULT_DECISION_MODEL
    thinking_mode: ThinkingMode = "auto"
    router_mode: RouterMode = "heuristic"
    screen_fps: float = 0.5
    live_jpeg_max_width: int = 854
    action_image_max_width: int = 1280
    monitor_index: int = 1
    max_steps_per_task: int = 12
    action_delay_sec: float = 0.35
    min_request_interval_sec: float = 0.0  # Adaptive RPM window replaces fixed 12s stalls
    rpm_limit_free: int = 5
    separate_ai_cursor: bool = True
    yield_on_user_mouse: bool = True
    dry_run_mode: bool = False
    guide_mode_fallback: bool = True
    confirm_destructive_actions: bool = True
    prompt_injection_detection: bool = True
    use_accessibility_tree: bool = True
    auto_failover_on_429: bool = False
    show_overlay_highlights: bool = True
    start_minimized_to_orb: bool = True
    show_mini_pill_on_start: bool = False
    overlay_fade_seconds: float = 3.5
    input_device_index: int | None = None
    output_device_index: int | None = None
    custom_system_prompt: str = ""
    hotkey_stop: str = "ctrl+shift+esc"
    saved_daily_limit_hint: int = 20
    extra: dict = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path | None = None) -> "AppSettings":
        target = path or get_settings_path()
        if not target.exists():
            return cls()
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()
        if not isinstance(raw, dict):
            return cls()
        known = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in raw.items() if k in known}
        settings = cls(**filtered)
        settings.clamp()
        return settings

    def clamp(self) -> None:
        if self.live_model not in LIVE_MODELS:
            self.live_model = "gemini-live-1"
        if self.live_model == "gemini-live-duplex-1" and self.live_thinking_level == "minimal":
            self.live_thinking_level = "medium"
        if self.live_thinking_level not in ("minimal", "low", "medium", "high"):
            self.live_thinking_level = "low" if self.live_model == "gemini-live-1" else "medium"
        if self.thinking_mode not in ("auto", *VALID_THINKING_LEVELS):
            self.thinking_mode = "auto"
        if self.router_mode not in ("heuristic", "decision_api"):
            self.router_mode = "heuristic"
        self.screen_fps = max(0.2, min(1.0, float(self.screen_fps)))
        self.live_jpeg_max_width = max(480, min(1280, int(self.live_jpeg_max_width)))
        self.action_image_max_width = max(800, min(1920, int(self.action_image_max_width)))
        self.monitor_index = max(1, int(self.monitor_index))
        self.max_steps_per_task = max(1, min(50, int(self.max_steps_per_task)))
        self.action_delay_sec = max(0.1, min(5.0, float(self.action_delay_sec)))
        self.min_request_interval_sec = max(0.0, min(60.0, float(self.min_request_interval_sec)))
        self.rpm_limit_free = max(1, min(120, int(self.rpm_limit_free)))
        self.overlay_fade_seconds = max(1.0, min(15.0, float(self.overlay_fade_seconds)))
        self.saved_daily_limit_hint = max(1, min(100000, int(self.saved_daily_limit_hint)))

    def save(self, path: Path | None = None) -> None:
        self.clamp()
        target = path or get_settings_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        tmp.replace(target)
