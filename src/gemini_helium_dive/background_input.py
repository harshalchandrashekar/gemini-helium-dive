"""Non-stealing Windows background input & real-user cursor yield manager.

Delivers mouse clicks, typing, and scrolling to a target window via:
1. Windows UI Automation patterns (`InvokePattern`, `ValuePattern`, `TogglePattern`,
   `ScrollPattern`) — works cleanly WITHOUT moving the user's physical mouse cursor.
2. Win32 `PostMessageW` fallback for classic Win32 / edit / scroll controls.
3. Optional hardware (`pyautogui`) fallback ONLY when the user disables
   non-stealing mode or explicitly allows takeover — and even then, immediately
   yields if the user moves their own physical mouse cursor!

Note: Windows allows only one OS-composited hardware pointer without a signed
virtual HID kernel driver; this module pairs background UIA/PostMessage control
with our animated on-screen AI Ghost Cursor & Virtual Keyboard HUD so the user
can keep using their real mouse simultaneously on compatible apps.
"""

from __future__ import annotations

import ctypes
import time
from dataclasses import dataclass
from typing import Any


def get_real_cursor_pos() -> tuple[int, int]:
    """Return the user's current physical Windows cursor coordinates."""
    try:
        class _POINT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        pt = _POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            return int(pt.x), int(pt.y)
    except Exception:
        pass
    return 0, 0


class UserActivityMonitor:
    """Detects when the user moves their real physical cursor so AI can yield."""

    def __init__(self, move_threshold_px: int = 18) -> None:
        self.move_threshold_px = move_threshold_px
        self._last_ai_pos: tuple[int, int] | None = None
        self._last_seen_pos: tuple[int, int] = get_real_cursor_pos()
        self._last_user_move_ts: float = 0.0

    def mark_ai_moved_cursor(self, x: int, y: int) -> None:
        self._last_ai_pos = (int(x), int(y))
        self._last_seen_pos = (int(x), int(y))

    def poll(self) -> bool:
        """Return True if the user moved their physical mouse since last poll."""
        cur = get_real_cursor_pos()
        ref = self._last_ai_pos if self._last_ai_pos is not None else self._last_seen_pos
        dx = abs(cur[0] - ref[0])
        dy = abs(cur[1] - ref[1])
        self._last_seen_pos = cur
        if dx >= self.move_threshold_px or dy >= self.move_threshold_px:
            self._last_ai_pos = None
            self._last_user_move_ts = time.monotonic()
            return True
        return False

    def user_recently_moved(self, within_sec: float = 1.5) -> bool:
        self.poll()
        return (time.monotonic() - self._last_user_move_ts) < within_sec


@dataclass(frozen=True)
class BackgroundResult:
    handled: bool
    ok: bool
    message: str
    method: str = ""


def _is_own_app_hwnd(hwnd: int) -> bool:
    try:
        import os  # noqa: PLC0415
        import win32process  # noqa: PLC0415

        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        return pid == os.getpid()
    except Exception:
        return False


def _window_at_point(x: int, y: int) -> int:
    try:
        import win32gui  # noqa: PLC0415

        hwnd = win32gui.WindowFromPoint((int(x), int(y)))
        return int(hwnd or 0)
    except Exception:
        return 0


def _try_uia_click(x: int, y: int) -> BackgroundResult:
    """Click a control at screen (x, y) via UIA Invoke/Toggle/Selection without moving mouse."""
    try:
        import uiautomation as auto  # noqa: PLC0415

        auto.SetGlobalSearchTimeout(0.2)
        ctrl = auto.ControlFromPoint(int(x), int(y))
        if ctrl is None:
            return BackgroundResult(False, False, "No UIA control at point")
        if getattr(ctrl, "ProcessId", 0) == _current_pid():
            return BackgroundResult(True, False, "Skipped clicking Gemini Helium Dive itself", "uia-guard")

        # Try InvokePattern -> TogglePattern -> SelectionItemPattern -> ExpandCollapsePattern
        for pattern_getter, action_fn, label in (
            (lambda c: c.GetInvokePattern(), lambda p: p.Invoke(), "invoke"),
            (lambda c: c.GetTogglePattern(), lambda p: p.Toggle(), "toggle"),
            (lambda c: c.GetSelectionItemPattern(), lambda p: p.Select(), "select"),
            (lambda c: c.GetExpandCollapsePattern(), lambda p: p.Expand(), "expand"),
        ):
            try:
                pat = pattern_getter(ctrl)
                if pat is not None:
                    action_fn(pat)
                    name = (ctrl.Name or ctrl.ControlTypeName or "control")[:40]
                    return BackgroundResult(True, True, f"BG {label}: '{name}' (cursor free)", f"uia-{label}")
            except Exception:
                continue
    except Exception:
        pass
    return BackgroundResult(False, False, "No background UIA click pattern")


def _try_postmessage_click(x: int, y: int, *, button: str = "left", double: bool = False) -> BackgroundResult:
    """Send WM_LBUTTONDOWN/UP or WM_RBUTTONDOWN/UP straight to target HWND without stealing cursor."""
    hwnd = _window_at_point(x, y)
    if not hwnd or _is_own_app_hwnd(hwnd):
        return BackgroundResult(False, False, "No external target window at point")
    try:
        import win32api  # noqa: PLC0415
        import win32con  # noqa: PLC0415
        import win32gui  # noqa: PLC0415

        cx, cy = win32gui.ScreenToClient(hwnd, (int(x), int(y)))
        lparam = win32api.MAKELONG(cx & 0xFFFF, cy & 0xFFFF)

        if button == "right":
            down_msg, up_msg, wparam = win32con.WM_RBUTTONDOWN, win32con.WM_RBUTTONUP, win32con.MK_RBUTTON
        else:
            down_msg, up_msg, wparam = win32con.WM_LBUTTONDOWN, win32con.WM_LBUTTONUP, win32con.MK_LBUTTON

        win32gui.PostMessage(hwnd, down_msg, wparam, lparam)
        win32gui.PostMessage(hwnd, up_msg, 0, lparam)
        if double:
            dbl_msg = win32con.WM_LBUTTONDBLCLK if button == "left" else win32con.WM_RBUTTONDBLCLK
            win32gui.PostMessage(hwnd, dbl_msg, wparam, lparam)
            win32gui.PostMessage(hwnd, up_msg, 0, lparam)

        title = (win32gui.GetWindowText(hwnd) or "window")[:36]
        return BackgroundResult(True, True, f"BG click sent to '{title}' ({cx},{cy})", "postmessage")
    except Exception as exc:
        return BackgroundResult(False, False, f"PostMessage click failed: {exc}")


def try_background_click(x: int, y: int, *, button: str = "left", double: bool = False) -> BackgroundResult:
    """Attempt non-stealing click via UIA patterns first (for left single click), then PostMessageW."""
    if button == "left" and not double:
        uia = _try_uia_click(x, y)
        if uia.handled:
            return uia
    return _try_postmessage_click(x, y, button=button, double=double)


def try_background_type(
    text: str,
    x: int | None = None,
    y: int | None = None,
    *,
    clear_first: bool = False,
    press_enter: bool = False,
) -> BackgroundResult:
    """Type into a control using UIA ValuePattern or WM_CHAR without hijacking keyboard focus."""
    try:
        import uiautomation as auto  # noqa: PLC0415

        auto.SetGlobalSearchTimeout(0.2)
        ctrl = auto.ControlFromPoint(int(x), int(y)) if (x is not None and y is not None) else auto.GetFocusedControl()
        if ctrl is not None and getattr(ctrl, "ProcessId", 0) != _current_pid():
            try:
                vp = ctrl.GetValuePattern()
                if vp is not None and not vp.IsReadOnly:
                    new_val = text if clear_first else ((vp.Value or "") + text)
                    vp.SetValue(new_val)
                    if press_enter:
                        hwnd = int(ctrl.NativeWindowHandle or 0)
                        if hwnd:
                            _post_vk(hwnd, 0x0D)
                    return BackgroundResult(True, True, f"BG typed {len(text)} char(s) (ValuePattern)", "uia-value")
            except Exception:
                pass
    except Exception:
        pass

    # Fallback: WM_CHAR directly to window under (x, y) or target hwnd
    hwnd = _window_at_point(x, y) if (x is not None and y is not None) else _foreground_non_self_hwnd()
    if not hwnd or _is_own_app_hwnd(hwnd):
        return BackgroundResult(False, False, "No external window for background typing")
    try:
        import win32con  # noqa: PLC0415
        import win32gui  # noqa: PLC0415

        if clear_first:
            win32gui.PostMessage(hwnd, win32con.WM_KEYDOWN, 0x41, 0)  # A (best effort)
        for ch in text:
            if ch == "\n":
                _post_vk(hwnd, 0x0D)
            else:
                win32gui.PostMessage(hwnd, win32con.WM_CHAR, ord(ch), 0)
        if press_enter:
            _post_vk(hwnd, 0x0D)
        return BackgroundResult(True, True, f"BG typed {len(text)} char(s) via WM_CHAR", "wm-char")
    except Exception as exc:
        return BackgroundResult(False, False, f"WM_CHAR typing failed: {exc}")


def try_background_scroll(x: int | None, y: int | None, direction: str, clicks: int = 4) -> BackgroundResult:
    """Scroll window under (x, y) via WM_MOUSEWHEEL without moving the real cursor."""
    if x is None or y is None:
        return BackgroundResult(False, False, "Scroll needs coordinates for background delivery")
    hwnd = _window_at_point(x, y)
    if not hwnd or _is_own_app_hwnd(hwnd):
        return BackgroundResult(False, False, "No external target window for background scroll")
    try:
        import win32api  # noqa: PLC0415
        import win32con  # noqa: PLC0415
        import win32gui  # noqa: PLC0415

        delta = (-120 if direction in ("down", "south") else 120) * max(1, min(15, clicks))
        wparam = win32api.MAKELONG(0, delta & 0xFFFF)
        lparam = win32api.MAKELONG(int(x) & 0xFFFF, int(y) & 0xFFFF)
        msg = win32con.WM_MOUSEHWHEEL if direction in ("left", "right", "east", "west") else win32con.WM_MOUSEWHEEL
        if direction in ("left", "west"):
            wparam = win32api.MAKELONG(0, (-120 * max(1, min(15, clicks))) & 0xFFFF)
        win32gui.PostMessage(hwnd, msg, wparam, lparam)
        return BackgroundResult(True, True, f"BG scrolled {direction} ({clicks})", "wm-wheel")
    except Exception as exc:
        return BackgroundResult(False, False, f"Background scroll failed: {exc}")


def _post_vk(hwnd: int, vk: int) -> None:
    import win32con  # noqa: PLC0415
    import win32gui  # noqa: PLC0415

    win32gui.PostMessage(hwnd, win32con.WM_KEYDOWN, vk, 0)
    win32gui.PostMessage(hwnd, win32con.WM_KEYUP, vk, 0)


def _foreground_non_self_hwnd() -> int:
    try:
        import win32gui  # noqa: PLC0415

        hwnd = int(win32gui.GetForegroundWindow() or 0)
        return hwnd if (hwnd and not _is_own_app_hwnd(hwnd)) else 0
    except Exception:
        return 0


def _current_pid() -> int:
    import os  # noqa: PLC0415

    return os.getpid()
