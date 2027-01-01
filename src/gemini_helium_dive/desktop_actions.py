"""Windows desktop action executor with 0-999 coordinate denormalization & safety guards."""

from __future__ import annotations

import re
import time
import webbrowser
from dataclasses import dataclass
from typing import Any, Callable

from .background_input import (
    UserActivityMonitor,
    try_background_click,
    try_background_scroll,
    try_background_type,
)
from .screen_capture import MonitorInfo

_KEY_ALIASES: dict[str, str] = {
    "control": "ctrl",
    "control_l": "ctrl",
    "control_r": "ctrl",
    "ctrl_l": "ctrl",
    "ctrl_r": "ctrl",
    "alt_l": "alt",
    "alt_r": "alt",
    "option": "alt",
    "super": "win",
    "meta": "win",
    "command": "win",
    "cmd": "win",
    "windows": "win",
    "win_l": "win",
    "win_r": "win",
    "return": "enter",
    "escape": "esc",
    "page_up": "pageup",
    "page_down": "pagedown",
    "pgup": "pageup",
    "pgdn": "pagedown",
    "arrowup": "up",
    "arrowdown": "down",
    "arrowleft": "left",
    "arrowright": "right",
    "back_space": "backspace",
    "delete": "delete",
    "del": "delete",
    "spacebar": "space",
    " ": "space",
}

_DESTRUCTIVE_KEYWORDS = re.compile(
    r"\b(delete|remove|uninstall|format|erase|wipe|destroy|empty\s+recycle|"
    r"purchase|buy\s+now|place\s+order|pay\s+now|checkout|confirm\s+payment|transfer\s+money|"
    r"send\s+email|send\s+message|publish|post\s+publicly|terminate|shutdown|restart|"
    r"factory\s+reset|drop\s+table|rm\s+-rf|del\s+/)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ActionOutcome:
    ok: bool
    message: str
    screen_point: tuple[int, int] | None = None
    highlight_label: str = ""
    dry_run: bool = False
    aborted: bool = False
    yielded: bool = False
    used_background: bool = False


def denormalize_point(x: float | int, y: float | int, monitor: MonitorInfo) -> tuple[int, int]:
    """Map Gemini normalized coordinates (0..999 / 0..1000) to absolute physical pixels."""
    nx = max(0.0, min(1000.0, float(x)))
    ny = max(0.0, min(1000.0, float(y)))
    px = monitor.left + int(round((nx / 1000.0) * max(1, monitor.width - 1)))
    py = monitor.top + int(round((ny / 1000.0) * max(1, monitor.height - 1)))
    px = max(monitor.left, min(monitor.left + monitor.width - 1, px))
    py = max(monitor.top, min(monitor.top + monitor.height - 1, py))
    return px, py


def normalize_key_name(key: str) -> str:
    cleaned = (key or "").strip().lower()
    return _KEY_ALIASES.get(cleaned, cleaned)


def parse_key_combination(keys: Any) -> list[str]:
    """Parse `key_combination` string or list like 'Ctrl+Shift+T' or ['Control', 'c']."""
    if isinstance(keys, list):
        return [normalize_key_name(str(k)) for k in keys if str(k).strip()]
    if not isinstance(keys, str):
        return []
    raw = keys.strip()
    if not raw:
        return []
    if "+" in raw:
        return [normalize_key_name(part) for part in raw.split("+") if part.strip()]
    return [normalize_key_name(raw)]


def is_potentially_destructive(action_name: str, args: dict[str, Any]) -> str | None:
    """Return a short warning reason if the action looks destructive or financial."""
    intent = str(args.get("intent", "") or "")
    text = str(args.get("text", "") or "")
    combined = f"{action_name} {intent} {text}"
    match = _DESTRUCTIVE_KEYWORDS.search(combined)
    if match:
        return f"Contains sensitive action keyword: '{match.group(0)}'"
    keys = parse_key_combination(args.get("keys") or args.get("key_combination") or args.get("key"))
    if keys == ["delete"] or (set(keys) >= {"shift", "delete"}):
        return "Keyboard delete shortcut requested"
    if set(keys) >= {"alt", "f4"}:
        return "Alt+F4 window close shortcut requested"
    return None


def _get_xy(args: dict[str, Any], monitor: MonitorInfo, x_key: str = "x", y_key: str = "y") -> tuple[int, int] | None:
    if x_key in args and y_key in args and args[x_key] is not None and args[y_key] is not None:
        return denormalize_point(args[x_key], args[y_key], monitor)
    coord = args.get("coordinate")
    if isinstance(coord, (list, tuple)) and len(coord) >= 2:
        return denormalize_point(coord[0], coord[1], monitor)
    return None


def execute_desktop_action(
    name: str,
    args: dict[str, Any] | None,
    monitor: MonitorInfo,
    *,
    dry_run: bool = False,
    separate_ai_cursor: bool = True,
    yield_on_user_mouse: bool = True,
    activity_monitor: UserActivityMonitor | None = None,
    confirm_destructive: bool = True,
    confirm_callback: Callable[[str, str], bool] | None = None,
    highlight_callback: Callable[[int, int, str, str], None] | None = None,
    cursor_callback: Callable[[int, int, str, str], None] | None = None,
    keyboard_hud_callback: Callable[[str], None] | None = None,
    should_abort: Callable[[], bool] | None = None,
) -> ActionOutcome:
    """Execute one Gemini Computer Use desktop action with AI Ghost Cursor & background delivery."""
    params = dict(args or {})
    action = (name or "").strip().lower()
    intent = str(params.get("intent") or "").strip()

    if should_abort and should_abort():
        return ActionOutcome(ok=False, message="Aborted by user.", aborted=True)

    # Pure visual highlight / done signals never touch mouse/keyboard
    if action in ("highlight_at", "highlight_screen_region", "point_at"):
        pt = _get_xy(params, monitor)
        label = str(params.get("label") or intent or "Look here")
        if pt and cursor_callback:
            cursor_callback(pt[0], pt[1], label, "click")
        if pt and highlight_callback:
            highlight_callback(pt[0], pt[1], label, str(params.get("style") or "ring"))
        return ActionOutcome(ok=True, message=f"Highlighted '{label}'", screen_point=pt, highlight_label=label, dry_run=dry_run)

    if action == "wait" or action == "sleep":
        secs = max(0.1, min(10.0, float(params.get("seconds", params.get("duration", 1.0)))))
        if not dry_run:
            end = time.monotonic() + secs
            while time.monotonic() < end:
                if should_abort and should_abort():
                    return ActionOutcome(ok=False, message="Aborted during wait.", aborted=True)
                time.sleep(0.08)
        return ActionOutcome(ok=True, message=f"Waited {secs:.1f}s", dry_run=dry_run)

    # Safety confirmation gate
    if not dry_run and confirm_destructive and confirm_callback is not None:
        reason = is_potentially_destructive(action, params)
        if reason:
            desc = intent or f"{action}({params})"
            approved = bool(confirm_callback(desc, reason))
            if not approved:
                return ActionOutcome(ok=False, message=f"Blocked by user: {reason}", aborted=False)

    pt = _get_xy(params, monitor)
    if pt and cursor_callback:
        cursor_callback(pt[0], pt[1], intent or action, "click")
    if pt and highlight_callback:
        highlight_callback(pt[0], pt[1], intent or action, "click")

    if dry_run:
        target_str = f" at {pt}" if pt else ""
        if keyboard_hud_callback and action in ("type_text_at", "type_text", "type"):
            keyboard_hud_callback(f'"{str(params.get("text", ""))[:26]}"')
        elif keyboard_hud_callback and action in ("key_combination", "press_key", "key_press", "hotkey", "press_key_combination"):
            keys = parse_key_combination(params.get("keys") or params.get("key_combination") or params.get("key"))
            if keys:
                keyboard_hud_callback("+".join(k.upper() for k in keys))
        return ActionOutcome(
            ok=True,
            message=f"[DRY RUN] Would run {action}{target_str}" + (f" — {intent}" if intent else ""),
            screen_point=pt,
            highlight_label=intent or action,
            dry_run=True,
        )

    # Try non-stealing background AI Cursor / Keyboard delivery first!
    if separate_ai_cursor:
        if action in ("click_at", "click", "left_click") and pt:
            bg = try_background_click(pt[0], pt[1], button="left", double=False)
            if bg.handled and bg.ok:
                return ActionOutcome(True, bg.message, pt, intent, used_background=True)
        elif action in ("double_click_at", "double_click") and pt:
            bg = try_background_click(pt[0], pt[1], button="left", double=True)
            if bg.handled and bg.ok:
                return ActionOutcome(True, bg.message, pt, intent, used_background=True)
        elif action in ("right_click_at", "right_click", "context_click") and pt:
            bg = try_background_click(pt[0], pt[1], button="right", double=False)
            if bg.handled and bg.ok:
                return ActionOutcome(True, bg.message, pt, intent, used_background=True)
        elif action in ("type_text_at", "type_text", "type"):
            text = str(params.get("text", ""))
            if keyboard_hud_callback:
                keyboard_hud_callback(f'Typing "{text[:24]}"')
            bg = try_background_type(
                text,
                x=pt[0] if pt else None,
                y=pt[1] if pt else None,
                clear_first=bool(params.get("clear_before_typing", params.get("clear", False))),
                press_enter=bool(params.get("press_enter", False)),
            )
            if bg.handled and bg.ok:
                return ActionOutcome(True, bg.message, pt, intent, used_background=True)
        elif action in ("scroll_document", "scroll_at", "scroll") and pt:
            direction = str(params.get("direction", "down")).lower()
            raw_mag = params.get("magnitude", params.get("magnitude_in_pixels", 400))
            try:
                mag = int(float(raw_mag))
            except (TypeError, ValueError):
                mag = 400
            clicks = max(1, min(15, int(round(abs(mag) / 100.0)) or 4))
            bg = try_background_scroll(pt[0], pt[1], direction, clicks)
            if bg.handled and bg.ok:
                return ActionOutcome(True, bg.message, pt, intent, used_background=True)

    # Hardware fallback: yield immediately if user is actively moving their physical mouse!
    if yield_on_user_mouse and activity_monitor is not None:
        if activity_monitor.user_recently_moved(within_sec=1.5):
            if pt and cursor_callback:
                cursor_callback(pt[0], pt[1], "Yielded — your mouse active", "yield")
            return ActionOutcome(
                ok=False,
                message="Yielded to your real mouse cursor (paused hardware takeover). Stop moving briefly or target a standard UIA window.",
                screen_point=pt,
                highlight_label=intent,
                yielded=True,
            )

    import pyautogui  # noqa: PLC0415

    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = 0.03

    try:
        if action in ("click_at", "click", "left_click"):
            if pt:
                if activity_monitor:
                    activity_monitor.mark_ai_moved_cursor(pt[0], pt[1])
                pyautogui.click(pt[0], pt[1], button="left")
            else:
                pyautogui.click(button="left")
            return ActionOutcome(True, f"Clicked {pt or 'cursor'}", pt, intent)

        if action in ("double_click_at", "double_click"):
            if pt:
                if activity_monitor:
                    activity_monitor.mark_ai_moved_cursor(pt[0], pt[1])
                pyautogui.doubleClick(pt[0], pt[1])
            else:
                pyautogui.doubleClick()
            return ActionOutcome(True, f"Double-clicked {pt or 'cursor'}", pt, intent)

        if action in ("triple_click_at", "triple_click"):
            if pt:
                if activity_monitor:
                    activity_monitor.mark_ai_moved_cursor(pt[0], pt[1])
                pyautogui.click(pt[0], pt[1], clicks=3, interval=0.06)
            else:
                pyautogui.click(clicks=3, interval=0.06)
            return ActionOutcome(True, f"Triple-clicked {pt or 'cursor'}", pt, intent)

        if action in ("right_click_at", "right_click", "context_click"):
            if pt:
                if activity_monitor:
                    activity_monitor.mark_ai_moved_cursor(pt[0], pt[1])
                pyautogui.rightClick(pt[0], pt[1])
            else:
                pyautogui.rightClick()
            return ActionOutcome(True, f"Right-clicked {pt or 'cursor'}", pt, intent)

        if action in ("middle_click_at", "middle_click"):
            if pt:
                if activity_monitor:
                    activity_monitor.mark_ai_moved_cursor(pt[0], pt[1])
                pyautogui.middleClick(pt[0], pt[1])
            else:
                pyautogui.middleClick()
            return ActionOutcome(True, f"Middle-clicked {pt or 'cursor'}", pt, intent)

        if action in ("hover_at", "mouse_move", "move"):
            if pt:
                if separate_ai_cursor and cursor_callback:
                    cursor_callback(pt[0], pt[1], intent or "Hovering", "click")
                    return ActionOutcome(True, f"Moved AI cursor to {pt}", pt, intent, used_background=True)
                if activity_monitor:
                    activity_monitor.mark_ai_moved_cursor(pt[0], pt[1])
                pyautogui.moveTo(pt[0], pt[1], duration=0.14)
            return ActionOutcome(True, f"Moved cursor to {pt}", pt, intent)

        if action in ("mouse_down", "left_mouse_down"):
            if pt:
                if activity_monitor:
                    activity_monitor.mark_ai_moved_cursor(pt[0], pt[1])
                pyautogui.mouseDown(pt[0], pt[1], button=str(params.get("button", "left")))
            else:
                pyautogui.mouseDown(button=str(params.get("button", "left")))
            return ActionOutcome(True, "Mouse button pressed down", pt, intent)

        if action in ("mouse_up", "left_mouse_up"):
            if pt:
                pyautogui.mouseUp(pt[0], pt[1], button=str(params.get("button", "left")))
            else:
                pyautogui.mouseUp(button=str(params.get("button", "left")))
            return ActionOutcome(True, "Mouse button released", pt, intent)

        if action in ("drag_and_drop", "drag"):
            end_pt = None
            if "destination_x" in params and "destination_y" in params:
                end_pt = denormalize_point(params["destination_x"], params["destination_y"], monitor)
            elif "end_x" in params and "end_y" in params:
                end_pt = denormalize_point(params["end_x"], params["end_y"], monitor)
            elif "to_x" in params and "to_y" in params:
                end_pt = denormalize_point(params["to_x"], params["to_y"], monitor)
            if pt and end_pt:
                if activity_monitor:
                    activity_monitor.mark_ai_moved_cursor(end_pt[0], end_pt[1])
                pyautogui.moveTo(pt[0], pt[1], duration=0.1)
                pyautogui.dragTo(end_pt[0], end_pt[1], duration=0.28, button="left")
                return ActionOutcome(True, f"Dragged {pt} -> {end_pt}", end_pt, intent)
            return ActionOutcome(False, f"Drag missing start/destination coords: {params}")

        if action in ("type_text_at", "type_text", "type"):
            text = str(params.get("text", ""))
            clear_first = bool(params.get("clear_before_typing", params.get("clear", False)))
            press_enter = bool(params.get("press_enter", False))
            if keyboard_hud_callback:
                keyboard_hud_callback(f'"{text[:26]}"')
            if pt:
                if activity_monitor:
                    activity_monitor.mark_ai_moved_cursor(pt[0], pt[1])
                pyautogui.click(pt[0], pt[1])
                time.sleep(0.05)
            if clear_first:
                pyautogui.hotkey("ctrl", "a")
                pyautogui.press("backspace")
                time.sleep(0.03)
            if all(ord(ch) < 128 and ch != "\n" for ch in text):
                pyautogui.write(text, interval=0.008)
            else:
                _paste_unicode_text(text, pyautogui)
            if press_enter:
                pyautogui.press("enter")
            return ActionOutcome(True, f"Typed {len(text)} char(s)", pt, intent)

        if action in ("scroll_document", "scroll_at", "scroll"):
            direction = str(params.get("direction", "down")).lower()
            raw_mag = params.get("magnitude", params.get("magnitude_in_pixels", 400))
            try:
                mag = int(float(raw_mag))
            except (TypeError, ValueError):
                mag = 400
            clicks = max(1, min(20, int(round(abs(mag) / 100.0)) or 4))
            if pt:
                if activity_monitor:
                    activity_monitor.mark_ai_moved_cursor(pt[0], pt[1])
                pyautogui.moveTo(pt[0], pt[1], duration=0.05)
            if direction in ("down", "south"):
                pyautogui.scroll(-clicks)
            elif direction in ("up", "north"):
                pyautogui.scroll(clicks)
            elif direction in ("right", "east"):
                pyautogui.hscroll(clicks)
            elif direction in ("left", "west"):
                pyautogui.hscroll(-clicks)
            else:
                pyautogui.scroll(int(params.get("delta_y", -clicks)))
            return ActionOutcome(True, f"Scrolled {direction} ({clicks})", pt, intent)

        if action in ("key_combination", "press_key", "key_press", "hotkey", "press_key_combination"):
            keys = parse_key_combination(
                params.get("keys") or params.get("key_combination") or params.get("key")
            )
            if not keys:
                return ActionOutcome(False, f"No keys provided in {params}")
            if keyboard_hud_callback:
                keyboard_hud_callback("+".join(k.upper() for k in keys))
            if len(keys) == 1:
                pyautogui.press(keys[0])
            else:
                pyautogui.hotkey(*keys)
            return ActionOutcome(True, f"Pressed {'+'.join(keys)}", pt, intent)

        if action in ("open_web_browser",):
            webbrowser.open("https://www.google.com")
            return ActionOutcome(True, "Opened default web browser", None, intent)

        if action == "navigate":
            url = str(params.get("url", "")).strip()
            if url and (url.startswith("http://") or url.startswith("https://")):
                webbrowser.open(url)
                return ActionOutcome(True, f"Opened URL: {url}", None, intent)
            return ActionOutcome(False, f"Blocked non-http(s) URL: {url}")

        if action == "go_back":
            pyautogui.hotkey("alt", "left")
            return ActionOutcome(True, "Browser/app back", None, intent)

        if action == "go_forward":
            pyautogui.hotkey("alt", "right")
            return ActionOutcome(True, "Browser/app forward", None, intent)

        if action in ("search",):
            pyautogui.hotkey("ctrl", "l")
            return ActionOutcome(True, "Focused address/search bar", None, intent)

        return ActionOutcome(False, f"Unsupported desktop action: {name}")
    except pyautogui.FailSafeException:
        return ActionOutcome(False, "PyAutoGUI fail-safe triggered (cursor moved to corner).", aborted=True)
    except Exception as exc:
        return ActionOutcome(False, f"Action '{action}' failed: {exc}")


def _is_windows_wheel_raw(_pyautogui: Any) -> bool:
    # PyAutoGUI on Windows already expects wheel clicks (and multiplies by WHEEL_DELTA=120 internally).
    return False


def _paste_unicode_text(text: str, pyautogui: Any) -> None:
    try:
        import win32clipboard  # noqa: PLC0415

        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
        pyautogui.hotkey("ctrl", "v")
    except Exception:
        pyautogui.write(text.encode("ascii", "ignore").decode("ascii"), interval=0.015)
