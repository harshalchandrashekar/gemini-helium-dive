"""Windows UI Automation (UIA) accessibility-tree helper & Cua Driver detector.

Inspired by open-source Cua Driver (https://github.com/trycua/cua):
- Gives Gemini Helium exact named UI element coordinates (0..999 normalized)
  alongside screenshots, reducing misclicks and saving Free Tier API calls.
- Auto-detects an optional local `cua-driver` installation if the user installs it.
- Uses Windows' built-in UI Automation COM API (via `uiautomation` when installed,
  or Win32 window title/bounds fallback), so no remote scripts are ever executed.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from typing import Any

from .screen_capture import MonitorInfo


@dataclass(frozen=True)
class UIElementSnapshot:
    role: str
    name: str
    cx_norm: int  # 0..999
    cy_norm: int  # 0..999
    value: str = ""


def detect_cua_driver() -> tuple[bool, str]:
    """Check whether the optional `cua-driver` CLI is installed locally."""
    path = shutil.which("cua-driver")
    if path:
        return True, f"Detected at {path}"
    # Check common per-user install locations on Windows
    import os  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415

    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "cua-driver" / "cua-driver.exe",
        Path(os.environ.get("USERPROFILE", "")) / ".cua" / "bin" / "cua-driver.exe",
        Path(os.environ.get("USERPROFILE", "")) / ".local" / "bin" / "cua-driver.exe",
    ]
    for cand in candidates:
        if cand.exists():
            return True, f"Detected at {cand}"
    return False, "Not installed (built-in Windows UIA inspector is active instead)."


def _normalize_rect_center(
    left: int,
    top: int,
    right: int,
    bottom: int,
    monitor: MonitorInfo,
) -> tuple[int, int] | None:
    if right <= left or bottom <= top:
        return None
    cx = (left + right) / 2.0
    cy = (top + bottom) / 2.0
    if cx < monitor.left or cx > monitor.left + monitor.width:
        return None
    if cy < monitor.top or cy > monitor.top + monitor.height:
        return None
    nx = int(round(((cx - monitor.left) / max(1, monitor.width - 1)) * 999))
    ny = int(round(((cy - monitor.top) / max(1, monitor.height - 1)) * 999))
    return max(0, min(999, nx)), max(0, min(999, ny))


def inspect_active_window_elements(
    monitor: MonitorInfo,
    *,
    max_elements: int = 45,
) -> tuple[str, list[UIElementSnapshot]]:
    """Return active window title and compact list of visible interactive controls."""
    window_title = ""
    elements: list[UIElementSnapshot] = []

    try:
        import win32gui  # noqa: PLC0415

        hwnd = win32gui.GetForegroundWindow()
        if hwnd:
            window_title = (win32gui.GetWindowText(hwnd) or "").strip()
    except Exception:
        pass

    try:
        import uiautomation as auto  # noqa: PLC0415

        auto.SetGlobalSearchTimeout(0.15)
        fg = auto.GetForegroundControl()
        if fg is not None:
            if not window_title:
                window_title = (fg.Name or "").strip()

            interesting_types = {
                "ButtonControl",
                "EditControl",
                "ComboBoxControl",
                "MenuItemControl",
                "TabItemControl",
                "HyperlinkControl",
                "CheckBoxControl",
                "RadioButtonControl",
                "ListItemControl",
                "TreeItemControl",
                "DocumentControl",
            }
            seen: set[tuple[str, str, int, int]] = set()
            stack: list[tuple[Any, int]] = [(fg, 0)]
            visited = 0

            while stack and len(elements) < max_elements and visited < 190:
                ctrl, depth = stack.pop(0)
                visited += 1
                if depth > 5:
                    continue
                try:
                    ctype = ctrl.ControlTypeName
                    if ctype in interesting_types and not ctrl.IsOffscreen:
                        rect = ctrl.BoundingRectangle
                        norm = _normalize_rect_center(rect.left, rect.top, rect.right, rect.bottom, monitor)
                        name = (ctrl.Name or "").strip().replace("\n", " ")[:48]
                        if norm and name:
                            key = (ctype, name, norm[0] // 8, norm[1] // 8)
                            if key not in seen:
                                seen.add(key)
                                role = ctype.replace("Control", "")
                                elements.append(UIElementSnapshot(role=role, name=name, cx_norm=norm[0], cy_norm=norm[1]))
                    for child in ctrl.GetChildren()[:28]:
                        stack.append((child, depth + 1))
                except Exception:
                    continue
    except Exception:
        # Pure Win32 child enumeration fallback if uiautomation isn't available
        pass

    return window_title, elements


def format_accessibility_hint(
    monitor: MonitorInfo,
    *,
    max_elements: int = 40,
) -> str:
    """Build a compact token-light UIA hint block for Gemini Helium."""
    title, items = inspect_active_window_elements(monitor, max_elements=max_elements)
    if not title and not items:
        return ""
    lines = ["[Windows Accessibility Tree Hint — exact 0..999 centers]"]
    if title:
        lines.append(f"Active window: {title[:90]}")
    for el in items[:max_elements]:
        lines.append(f"- {el.role} \"{el.name}\" @ ({el.cx_norm},{el.cy_norm})")
    return "\n".join(lines)
