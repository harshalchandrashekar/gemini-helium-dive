"""`gemini-helium` desktop Computer Use loop with auto thinking-level routing & account failover."""

from __future__ import annotations

import json
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Callable

from .background_input import UserActivityMonitor
from .config import AppSettings
from .desktop_actions import ActionOutcome, execute_desktop_action
from .key_store import AccountProfile, KeyStore
from .screen_capture import CapturedFrame, capture_screen
from .thinking_router import choose_thinking_level
from .uia_inspector import format_accessibility_hint

_GUIDE_MODE_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": "click_at",
        "description": "Left-click on screen at normalized coordinates (0-999).",
        "parameters": {
            "type": "object",
            "properties": {
                "x": {"type": "integer", "description": "Horizontal coordinate 0..999"},
                "y": {"type": "integer", "description": "Vertical coordinate 0..999"},
                "intent": {"type": "string", "description": "Brief reason for clicking here"},
            },
            "required": ["x", "y", "intent"],
        },
    },
    {
        "type": "function",
        "name": "double_click_at",
        "description": "Double-click on screen at normalized coordinates (0-999).",
        "parameters": {
            "type": "object",
            "properties": {
                "x": {"type": "integer"},
                "y": {"type": "integer"},
                "intent": {"type": "string"},
            },
            "required": ["x", "y", "intent"],
        },
    },
    {
        "type": "function",
        "name": "right_click_at",
        "description": "Right-click on screen at normalized coordinates (0-999).",
        "parameters": {
            "type": "object",
            "properties": {
                "x": {"type": "integer"},
                "y": {"type": "integer"},
                "intent": {"type": "string"},
            },
            "required": ["x", "y", "intent"],
        },
    },
    {
        "type": "function",
        "name": "type_text_at",
        "description": "Optionally click at (x, y) and type text. Set clear=true to replace existing text.",
        "parameters": {
            "type": "object",
            "properties": {
                "x": {"type": "integer"},
                "y": {"type": "integer"},
                "text": {"type": "string"},
                "clear": {"type": "boolean"},
                "press_enter": {"type": "boolean"},
                "intent": {"type": "string"},
            },
            "required": ["text", "intent"],
        },
    },
    {
        "type": "function",
        "name": "scroll_document",
        "description": "Scroll up, down, left, or right.",
        "parameters": {
            "type": "object",
            "properties": {
                "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
                "magnitude": {"type": "integer", "description": "Approximate pixels (e.g. 400)"},
                "intent": {"type": "string"},
            },
            "required": ["direction", "intent"],
        },
    },
    {
        "type": "function",
        "name": "key_combination",
        "description": "Press a key or hotkey like 'enter', 'ctrl+s', 'win', 'alt+tab'.",
        "parameters": {
            "type": "object",
            "properties": {
                "key_combination": {"type": "string"},
                "intent": {"type": "string"},
            },
            "required": ["key_combination", "intent"],
        },
    },
    {
        "type": "function",
        "name": "highlight_at",
        "description": "Draw a visual ring on the user's screen without clicking, to guide them.",
        "parameters": {
            "type": "object",
            "properties": {
                "x": {"type": "integer"},
                "y": {"type": "integer"},
                "label": {"type": "string"},
            },
            "required": ["x", "y", "label"],
        },
    },
]

_SYSTEM_INSTRUCTION = (
    "You are Gemini Helium Dive, a precise, calm Windows desktop assistant. "
    "You receive screenshots of the user's active monitor and accomplish their goal step by step. "
    "Use normalized 0..999 coordinates for all pointer actions. "
    "Always include a short clear `intent` explaining what you are clicking or typing. "
    "When the goal is complete, respond concisely with plain text summarizing what you did. "
    "Never enter passwords, banking details, or perform destructive actions without clear user intent."
)


@dataclass
class AgentEvent:
    kind: str  # "log" | "status" | "thinking" | "step" | "frame" | "quota" | "account_switched" | "done" | "error"
    message: str
    data: dict[str, Any] | None = None


def is_rate_limit_error(exc: Exception) -> bool:
    text = f"{type(exc).__name__} {exc}".lower()
    return any(
        tok in text
        for tok in ("429", "resource_exhausted", "rate_limit", "rate limit", "quota_exceeded", "quota exceeded", "too many requests")
    )


def is_computer_use_unavailable_error(exc: Exception) -> bool:
    text = f"{type(exc).__name__} {exc}".lower()
    return (
        "computer_use" in text
        and any(tok in text for tok in ("not supported", "unsupported", "invalid", "billing", "permission", "403", "404", "400"))
    )


def _step_type(step: Any) -> str:
    return str(getattr(step, "type", None) or (step.get("type") if isinstance(step, dict) else ""))


def _step_attr(step: Any, key: str, default: Any = None) -> Any:
    if isinstance(step, dict):
        return step.get(key, default)
    return getattr(step, key, default)


class AdaptiveRateLimiter:
    """Sliding 60s RPM limiter: ZERO delay on first burst, sleeps only when cap nears."""

    def __init__(self) -> None:
        self._timestamps: deque[float] = deque()

    def required_wait(self, *, rpm_limit: int, min_interval: float = 0.0, now: float | None = None) -> float:
        ts = now if now is not None else time.monotonic()
        while self._timestamps and (ts - self._timestamps[0]) >= 60.0:
            self._timestamps.popleft()
        wait = 0.0
        if min_interval > 0 and self._timestamps:
            wait = max(wait, min_interval - (ts - self._timestamps[-1]))
        if rpm_limit > 0 and len(self._timestamps) >= rpm_limit:
            wait = max(wait, 60.0 - (ts - self._timestamps[0]) + 0.15)
        return max(0.0, wait)

    def mark(self, now: float | None = None) -> None:
        self._timestamps.append(now if now is not None else time.monotonic())


def _capture_and_inspect(settings: AppSettings) -> tuple[CapturedFrame, str]:
    """Capture screen and inspect Windows UIA tree concurrently to cut step latency."""
    if not settings.use_accessibility_tree:
        return (
            capture_screen(
                monitor_index=settings.monitor_index,
                max_width=settings.action_image_max_width,
                prefer_png=False,
            ),
            "",
        )
    with ThreadPoolExecutor(max_workers=2) as pool:
        frame_fut = pool.submit(
            capture_screen,
            monitor_index=settings.monitor_index,
            max_width=settings.action_image_max_width,
            prefer_png=False,
        )
        frame = frame_fut.result()
        hint = format_accessibility_hint(frame.monitor, max_elements=32)
        return frame, hint


class ComputerUseAgent:
    """Runs `gemini-helium` desktop automation loops safely in a background thread."""

    def __init__(
        self,
        key_store: KeyStore,
        get_settings: Callable[[], AppSettings],
        on_event: Callable[[AgentEvent], None],
        highlight_callback: Callable[[int, int, str, str], None] | None = None,
        cursor_callback: Callable[[int, int, str, str], None] | None = None,
        keyboard_hud_callback: Callable[[str], None] | None = None,
        confirm_callback: Callable[[str, str], bool] | None = None,
    ) -> None:
        self.key_store = key_store
        self.get_settings = get_settings
        self.on_event = on_event
        self.highlight_callback = highlight_callback
        self.cursor_callback = cursor_callback
        self.keyboard_hud_callback = keyboard_hud_callback
        self.confirm_callback = confirm_callback
        self.activity_monitor = UserActivityMonitor()
        self._abort_event = threading.Event()
        self._running = threading.Lock()
        self._limiter = AdaptiveRateLimiter()
        self._cached_client: Any = None
        self._cached_client_key: str | None = None

    @property
    def is_running(self) -> bool:
        return self._running.locked()

    def abort(self) -> None:
        self._abort_event.set()
        self.on_event(AgentEvent("status", "Stopping desktop task..."))

    def _should_abort(self) -> bool:
        return self._abort_event.is_set()

    def _get_client(self, api_key: str) -> Any:
        """Reuse HTTPS keep-alive genai.Client across steps until api_key changes."""
        if self._cached_client is not None and self._cached_client_key == api_key:
            return self._cached_client
        from google import genai  # noqa: PLC0415

        self._cached_client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
        self._cached_client_key = api_key
        return self._cached_client

    def _throttle(self, settings: AppSettings, tier: str) -> None:
        rpm = 0 if tier == "paid" else settings.rpm_limit_free
        wait = self._limiter.required_wait(rpm_limit=rpm, min_interval=settings.min_request_interval_sec)
        if wait > 0:
            self.on_event(AgentEvent("status", f"RPM guard: waiting {wait:.1f}s to stay under Free Tier limit..."))
            end = time.monotonic() + wait
            while time.monotonic() < end and not self._should_abort():
                time.sleep(0.1)
        self._limiter.mark()

    def run_task(self, goal: str, *, complexity_hint: str | None = None) -> str:
        """Execute a desktop task synchronously (invoke from a worker thread)."""
        if not self._running.acquire(blocking=False):
            return "A desktop task is already running."

        self._abort_event.clear()
        settings = self.get_settings()
        use_guide_mode = False

        try:
            profile, api_key = self._resolve_account(settings)
            if not profile or not api_key:
                msg = "No Gemini API key configured. Open Studio -> Accounts & API Keys to add one."
                self.on_event(AgentEvent("error", msg))
                return msg

            client = self._get_client(api_key)

            self.on_event(AgentEvent("status", f"Scanning screen for: {goal}"))
            frame, uia_hint = _capture_and_inspect(settings)
            self.on_event(AgentEvent("frame", "Initial screen", {"bytes": frame.data}))

            initial_text = f"{goal}\n\n{uia_hint}" if uia_hint else goal
            current_input: list[dict[str, Any]] = [
                {"type": "text", "text": initial_text},
                {"type": "image", "data": frame.base64_data, "mime_type": frame.mime_type},
            ]
            previous_interaction_id: str | None = None
            last_hash = frame.visual_hash
            consecutive_stalls = 0
            consecutive_errors = 0
            final_text = ""

            for step_idx in range(settings.max_steps_per_task):
                if self._should_abort():
                    final_text = "Task stopped by user."
                    break

                # Refresh active account & reuse client if unchanged
                profile, api_key = self._resolve_account(settings, current=profile)
                if not profile or not api_key:
                    final_text = "Stopped: active API key was removed."
                    self.on_event(AgentEvent("error", final_text))
                    break
                client = self._get_client(api_key)

                decision = choose_thinking_level(
                    goal,
                    mode=settings.thinking_mode,
                    router_mode=settings.router_mode,
                    step_index=step_idx,
                    consecutive_stalls=consecutive_stalls,
                    consecutive_errors=consecutive_errors,
                    complexity_hint=complexity_hint if step_idx == 0 else None,
                    api_key=api_key,
                    decision_model=settings.decision_model,
                    screenshot_b64=frame.base64_data if step_idx == 0 and settings.router_mode == "decision_api" else None,
                )
                self.on_event(
                    AgentEvent(
                        "thinking",
                        f"Thinking: {decision.level.upper()} ({decision.reason})",
                        {
                            "level": decision.level,
                            "reason": decision.reason,
                            "escalated_from": decision.escalated_from,
                            "step": step_idx + 1,
                        },
                    )
                )

                tools: list[dict[str, Any]]
                if use_guide_mode:
                    tools = _GUIDE_MODE_TOOLS
                else:
                    cu_tool: dict[str, Any] = {
                        "type": "computer_use",
                        "environment": "desktop",
                    }
                    if settings.prompt_injection_detection:
                        cu_tool["enable_prompt_injection_detection"] = True
                    tools = [cu_tool]

                self._throttle(settings, profile.tier)
                if self._should_abort():
                    final_text = "Task stopped by user."
                    break

                t0 = time.monotonic()
                try:
                    kwargs: dict[str, Any] = {
                        "model": settings.helium_model,
                        "input": current_input,
                        "system_instruction": _SYSTEM_INSTRUCTION,
                        "tools": tools,
                        "generation_config": {"thinking_level": decision.level},
                    }
                    if previous_interaction_id:
                        kwargs["previous_interaction_id"] = previous_interaction_id
                    interaction = client.interactions.create(**kwargs)
                    self.key_store.record_request(profile.id, is_live_session=False)
                except Exception as exc:
                    if not use_guide_mode and settings.guide_mode_fallback and is_computer_use_unavailable_error(exc):
                        use_guide_mode = True
                        previous_interaction_id = None
                        current_input = [
                            {
                                "type": "text",
                                "text": (
                                    f"{goal}\n\nNote: Use the provided desktop coordinate tools (0-999 scale) "
                                    "to inspect and act on the screenshot."
                                ),
                            },
                            {"type": "image", "data": frame.base64_data, "mime_type": frame.mime_type},
                        ]
                        self.on_event(
                            AgentEvent(
                                "log",
                                f"Built-in computer_use unavailable on this key; switched to Guide/Tool fallback ({exc}).",
                            )
                        )
                        continue

                    if is_rate_limit_error(exc):
                        self.key_store.record_error(profile.id, f"429 Rate limited: {exc}", is_rate_limit=True)
                        next_profile = self._maybe_failover(profile, settings)
                        if next_profile is not None:
                            profile = next_profile
                            # Reset chain since interactions belong to the prior key/project
                            previous_interaction_id = None
                            current_input = [
                                {
                                    "type": "text",
                                    "text": f"Continue this desktop task from the current screen state: {goal}",
                                },
                                {"type": "image", "data": frame.base64_data, "mime_type": frame.mime_type},
                            ]
                            continue
                        final_text = (
                            f"Quota / rate limit reached on '{profile.label}'. "
                            "Switch to another account in the Accounts tab and retry."
                        )
                        self.on_event(AgentEvent("quota", final_text, {"profile_id": profile.id, "label": profile.label}))
                        break

                    self.key_store.record_error(profile.id, str(exc), is_rate_limit=False)
                    final_text = f"API error: {exc}"
                    self.on_event(AgentEvent("error", final_text))
                    break

                latency_ms = int((time.monotonic() - t0) * 1000)
                previous_interaction_id = getattr(interaction, "id", None)
                steps = list(getattr(interaction, "steps", None) or [])
                function_calls = [s for s in steps if _step_type(s) == "function_call"]

                if not function_calls:
                    final_text = (getattr(interaction, "output_text", None) or "").strip() or "Task completed."
                    self.on_event(
                        AgentEvent(
                            "step",
                            f"Completed in {step_idx + 1} step(s) ({latency_ms} ms): {final_text}",
                            {"level": decision.level, "latency_ms": latency_ms, "finished": True},
                        )
                    )
                    break

                responses: list[dict[str, Any]] = []
                any_error = False
                aborted = False

                for fc in function_calls:
                    fname = str(_step_attr(fc, "name", ""))
                    call_id = str(_step_attr(fc, "id", ""))
                    raw_args = _step_attr(fc, "arguments", {}) or {}
                    if isinstance(raw_args, str):
                        try:
                            args = json.loads(raw_args)
                        except json.JSONDecodeError:
                            args = {}
                    else:
                        args = dict(raw_args)

                    outcome: ActionOutcome = execute_desktop_action(
                        fname,
                        args,
                        frame.monitor,
                        dry_run=settings.dry_run_mode,
                        separate_ai_cursor=settings.separate_ai_cursor,
                        yield_on_user_mouse=settings.yield_on_user_mouse,
                        activity_monitor=self.activity_monitor,
                        confirm_destructive=settings.confirm_destructive_actions,
                        confirm_callback=self.confirm_callback,
                        highlight_callback=self.highlight_callback if settings.show_overlay_highlights else None,
                        cursor_callback=self.cursor_callback if settings.show_overlay_highlights else None,
                        keyboard_hud_callback=self.keyboard_hud_callback if settings.show_overlay_highlights else None,
                        should_abort=self._should_abort,
                    )
                    if outcome.yielded:
                        self.on_event(AgentEvent("yield", outcome.message, {"action": fname}))
                    intent = str(args.get("intent") or args.get("label") or "")
                    mode_tag = "BG" if outcome.used_background else "FG"
                    self.on_event(
                        AgentEvent(
                            "step",
                            f"[{decision.level.upper()} · {mode_tag}] {fname} -> {outcome.message}"
                            + (f" ({intent})" if intent and intent not in outcome.message else "")
                            + f" [{latency_ms} ms]",
                            {
                                "step": step_idx + 1,
                                "action": fname,
                                "args": args,
                                "level": decision.level,
                                "latency_ms": latency_ms,
                                "ok": outcome.ok,
                                "dry_run": outcome.dry_run,
                                "background": outcome.used_background,
                                "yielded": outcome.yielded,
                            },
                        )
                    )

                    if outcome.aborted:
                        aborted = True
                        final_text = outcome.message
                        break

                    if not outcome.ok and not outcome.yielded:
                        any_error = True

                    time.sleep(settings.action_delay_sec)
                    frame, next_hint = _capture_and_inspect(settings)
                    self.on_event(AgentEvent("frame", f"After step {step_idx + 1}", {"bytes": frame.data}))

                    uia_suffix = f"\n\n{next_hint}" if next_hint else ""
                    responses.append(
                        {
                            "type": "function_result",
                            "name": fname,
                            "call_id": call_id,
                            "result": [
                                {"type": "text", "text": outcome.message + uia_suffix},
                                {
                                    "type": "image",
                                    "data": frame.base64_data,
                                    "mime_type": frame.mime_type,
                                },
                            ],
                        }
                    )

                if aborted:
                    break

                if any_error:
                    consecutive_errors += 1
                else:
                    consecutive_errors = 0

                if not settings.dry_run_mode and frame.visual_hash == last_hash:
                    consecutive_stalls += 1
                else:
                    consecutive_stalls = 0
                last_hash = frame.visual_hash

                current_input = responses
            else:
                final_text = f"Reached max steps ({settings.max_steps_per_task})."

            self.on_event(AgentEvent("done", final_text))
            return final_text
        finally:
            self._running.release()

    def _resolve_account(
        self,
        settings: AppSettings,
        current: AccountProfile | None = None,
    ) -> tuple[AccountProfile | None, str | None]:
        active = self.key_store.get_active_profile()
        if active is not None:
            key = self.key_store.get_api_key(active.id)
            if key:
                return active, key
        if current is not None:
            key = self.key_store.get_api_key(current.id)
            if key:
                return current, key
        return None, None

    def _maybe_failover(self, failed_profile: AccountProfile, settings: AppSettings) -> AccountProfile | None:
        if not settings.auto_failover_on_429:
            return None
        candidate = self.key_store.find_next_available(exclude_id=failed_profile.id)
        if candidate is None:
            return None
        self.key_store.set_active_profile(candidate.id)
        self.on_event(
            AgentEvent(
                "account_switched",
                f"Auto-switched from '{failed_profile.label}' to '{candidate.label}' after 429 limit.",
                {"from_id": failed_profile.id, "to_id": candidate.id, "to_label": candidate.label},
            )
        )
        return candidate
