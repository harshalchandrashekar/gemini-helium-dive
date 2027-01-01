"""Unit and integration tests for Gemini Helium Dive core modules."""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from gemini_helium_dive.computer_use_agent import (  # noqa: E402
    ComputerUseAgent,
    is_computer_use_unavailable_error,
    is_rate_limit_error,
)
from gemini_helium_dive.config import AppSettings  # noqa: E402
from gemini_helium_dive.desktop_actions import (  # noqa: E402
    denormalize_point,
    execute_desktop_action,
    is_potentially_destructive,
    parse_key_combination,
)
from gemini_helium_dive.key_store import KeyStore, mask_api_key, pacific_date_key  # noqa: E402
from gemini_helium_dive.screen_capture import (  # noqa: E402
    MonitorInfo,
    compute_visual_hash,
    encode_action_image,
    encode_live_jpeg,
)
from gemini_helium_dive.thinking_router import (  # noqa: E402
    choose_thinking_level,
    choose_thinking_level_heuristic,
    escalate_level,
)


class MemorySecretBackend:
    def __init__(self) -> None:
        self._store: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self._store.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self._store[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self._store.pop((service, username), None)


def test_settings_roundtrip_and_clamp(tmp_path: Path) -> None:
    cfg = tmp_path / "settings.json"
    s = AppSettings(
        live_model="gemini-live-duplex-1",
        live_thinking_level="minimal",  # invalid for Duplex 1 -> clamped to medium
        screen_fps=5.0,  # clamped to 1.0
        max_steps_per_task=999,  # clamped to 50
    )
    s.save(cfg)
    loaded = AppSettings.load(cfg)
    assert loaded.live_model == "gemini-live-duplex-1"
    assert loaded.live_thinking_level == "medium"
    assert loaded.screen_fps == 1.0
    assert loaded.max_steps_per_task == 50


def test_keystore_multi_account_no_plaintext_secret_and_failover(tmp_path: Path) -> None:
    profiles_json = tmp_path / "profiles.json"
    secrets = MemorySecretBackend()
    ks = KeyStore(profiles_path=profiles_json, secret_backend=secrets)

    p1 = ks.add_profile("Personal Free", "AIzaFakeSecretKey11111", tier="free", daily_limit_hint=2)
    p2 = ks.add_profile("Backup Free", "AIzaFakeSecretKey22222", tier="free", daily_limit_hint=5, set_active=False)

    # Confirm secret is NEVER written to profiles.json
    raw = profiles_json.read_text(encoding="utf-8")
    assert "AIzaFakeSecretKey11111" not in raw
    assert "AIzaFakeSecretKey22222" not in raw
    assert mask_api_key("AIzaFakeSecretKey11111") == "AIza...1111"

    assert ks.get_active_profile().id == p1.id
    ks.record_request(p1.id)
    ks.record_request(p1.id)
    assert p1.status_label() == "Daily hint reached"

    nxt = ks.find_next_available(exclude_id=p1.id)
    assert nxt is not None and nxt.id == p2.id

    ks.record_error(p2.id, "429 Too Many Requests", is_rate_limit=True, cooldown_sec=60)
    assert p2.is_cooling_down()
    assert ks.find_next_available(exclude_id=p1.id) is None

    ks.reset_counters(p2.id)
    assert not p2.is_cooling_down()
    assert ks.find_next_available(exclude_id=p1.id).id == p2.id

    # Reload from disk
    ks2 = KeyStore(profiles_path=profiles_json, secret_backend=secrets)
    assert len(ks2.profiles) == 2
    assert ks2.get_api_key(p1.id) == "AIzaFakeSecretKey11111"

    ks2.delete_profile(p1.id)
    assert ks2.active_profile_id == p2.id


def test_pacific_date_key_dst() -> None:
    # 2026-07-01 05:00 UTC is 2026-06-30 22:00 PDT (-7)
    assert pacific_date_key(datetime(2026, 7, 1, 5, 0, tzinfo=timezone.utc)) == "2026-06-30"
    # 2026-01-01 05:00 UTC is 2025-12-31 21:00 PST (-8)
    assert pacific_date_key(datetime(2026, 1, 1, 5, 0, tzinfo=timezone.utc)) == "2025-12-31"


def test_thinking_router_auto_and_escalation() -> None:
    assert choose_thinking_level_heuristic("Click Start", step_index=0).level == "minimal"
    assert choose_thinking_level_heuristic("Type hello world in box", step_index=0).level == "low"
    assert choose_thinking_level_heuristic("Debug complex Excel formula error", step_index=0).level == "high"
    assert choose_thinking_level_heuristic("Do a root-cause diagnosis of crash", step_index=0).level == "xhigh"

    # Stall escalation
    esc = choose_thinking_level_heuristic("Click Start", step_index=1, consecutive_stalls=2)
    assert esc.level == "high"
    assert esc.escalated_from == "low" or esc.escalated_from == "medium"

    # Manual override ignores heuristic
    manual = choose_thinking_level("Click Start", mode="xhigh")
    assert manual.level == "xhigh" and manual.source == "manual"

    assert escalate_level("xhigh", 2) == "xhigh"
    assert escalate_level("minimal", 2) == "medium"


def test_denormalize_and_multi_monitor() -> None:
    primary = MonitorInfo(1, 0, 0, 1920, 1080)
    assert denormalize_point(0, 0, primary) == (0, 0)
    assert denormalize_point(1000, 1000, primary) == (1919, 1079)
    assert denormalize_point(500, 500, primary) == (960, 540)

    left_secondary = MonitorInfo(2, -1920, 100, 1920, 1080)
    assert denormalize_point(0, 0, left_secondary) == (-1920, 100)
    assert denormalize_point(500, 500, left_secondary) == (-960, 640)


def test_key_parsing_and_destructive_guard() -> None:
    assert parse_key_combination("Ctrl+Shift+Esc") == ["ctrl", "shift", "esc"]
    assert parse_key_combination(["Control", "Return"]) == ["ctrl", "enter"]
    assert is_potentially_destructive("click_at", {"intent": "Click Delete Permanently"}) is not None
    assert is_potentially_destructive("key_combination", {"key_combination": "Alt+F4"}) is not None
    assert is_potentially_destructive("click_at", {"intent": "Open Calculator"}) is None


def test_execute_dry_run_and_highlight() -> None:
    mon = MonitorInfo(1, 0, 0, 1280, 720)
    hits: list[tuple[int, int, str, str]] = []
    out = execute_desktop_action(
        "click_at",
        {"x": 500, "y": 500, "intent": "Open menu"},
        mon,
        dry_run=True,
        highlight_callback=lambda x, y, l, s: hits.append((x, y, l, s)),
    )
    assert out.ok and out.dry_run
    assert out.screen_point == (640, 360)
    assert hits == [(640, 360, "Open menu", "click")]

    hl = execute_desktop_action(
        "highlight_at",
        {"x": 250, "y": 250, "label": "Look here"},
        mon,
        dry_run=False,
        highlight_callback=lambda x, y, l, s: hits.append((x, y, l, s)),
    )
    assert hl.ok and hits[-1] == (320, 180, "Look here", "ring")


def test_screen_encoding_size_budget_and_hash() -> None:
    # Noisy high-entropy image to stress JPEG compressor size ceiling
    img = Image.effect_noise((1920, 1080), 80).convert("RGB")
    data, w, h = encode_live_jpeg(img, max_width=854, max_bytes=47_000)
    assert len(data) <= 47_000
    assert w >= 320 and h >= 180

    adata, mime, aw, ah = encode_action_image(img, max_width=1280, prefer_png=False)
    assert mime == "image/jpeg" and aw == 1280 and len(adata) > 0

    h1 = compute_visual_hash(Image.new("RGB", (200, 200), (10, 20, 30)))
    h2 = compute_visual_hash(Image.new("RGB", (200, 200), (200, 200, 200)))
    assert h1 != h2


def test_error_classifiers() -> None:
    assert is_rate_limit_error(RuntimeError("HTTP 429 RESOURCE_EXHAUSTED"))
    assert is_rate_limit_error(RuntimeError("quota exceeded"))
    assert not is_rate_limit_error(RuntimeError("Connection reset"))
    assert is_computer_use_unavailable_error(RuntimeError("403 computer_use requires billing"))
    assert not is_computer_use_unavailable_error(RuntimeError("429 too many requests"))


def test_agent_loop_missing_key(tmp_path: Path) -> None:
    ks = KeyStore(profiles_path=tmp_path / "p.json", secret_backend=MemorySecretBackend())
    events = []
    agent = ComputerUseAgent(
        key_store=ks,
        get_settings=AppSettings,
        on_event=events.append,
    )
    msg = agent.run_task("Open Notepad")
    assert "No Gemini API key" in msg
    assert any(ev.kind == "error" for ev in events)


def test_uia_normalize_and_cua_detector() -> None:
    from gemini_helium_dive.uia_inspector import _normalize_rect_center, detect_cua_driver

    mon = MonitorInfo(1, 0, 0, 1920, 1080)
    assert _normalize_rect_center(910, 490, 1010, 590, mon) == (500, 500)
    assert _normalize_rect_center(100, 100, 90, 200, mon) is None  # invalid empty rect
    found, msg = detect_cua_driver()
    assert isinstance(found, bool) and len(msg) > 0


def test_adaptive_rate_limiter_zero_delay_first_burst() -> None:
    from gemini_helium_dive.computer_use_agent import AdaptiveRateLimiter

    lim = AdaptiveRateLimiter()
    # First 5 calls inside 60s have ZERO artificial wait (no 12s stall!)
    for i in range(5):
        assert lim.required_wait(rpm_limit=5, min_interval=0.0, now=100.0 + i) == 0.0
        lim.mark(now=100.0 + i)
    # 6th call waits only until oldest timestamp exits the 60s window
    wait = lim.required_wait(rpm_limit=5, min_interval=0.0, now=110.0)
    assert 49.0 < wait < 51.0
    # After window clears, wait returns to 0
    assert lim.required_wait(rpm_limit=5, min_interval=0.0, now=161.0) == 0.0


def test_separate_ai_cursor_callbacks_and_dry_run_key_hud() -> None:
    mon = MonitorInfo(1, 0, 0, 1920, 1080)
    cursor_events = []
    hud_events = []
    out = execute_desktop_action(
        "type_text_at",
        {"x": 500, "y": 500, "text": "Hello", "intent": "Type greeting"},
        mon,
        dry_run=True,
        separate_ai_cursor=True,
        cursor_callback=lambda x, y, l, m: cursor_events.append((x, y, l, m)),
        keyboard_hud_callback=hud_events.append,
    )
    assert out.ok and out.dry_run
    assert cursor_events == [(960, 540, "Type greeting", "click")]
    assert hud_events == ['"Hello"']


def test_user_activity_monitor_yield_detection() -> None:
    from gemini_helium_dive.background_input import UserActivityMonitor

    mon = UserActivityMonitor(move_threshold_px=15)
    # Force an AI cursor location far from actual mouse to prove user-move triggers yield
    mon.mark_ai_moved_cursor(-9999, -9999)
    assert mon.poll() is True
    assert mon.user_recently_moved(within_sec=2.0) is True
