"""Automatic thinking-level router for `gemini-helium`.

Supports two modes:
- `heuristic` (default, 0 extra API calls — ideal for Free Tier quotas)
- `decision_api` (optional calibrated classifier via `gemini-decision-2` on v1beta)

In both modes, stalls (unchanged screenshot) or action errors automatically
escalate `thinking_level` up the ladder: minimal -> low -> medium -> high -> xhigh.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .config import DEFAULT_DECISION_MODEL, VALID_THINKING_LEVELS

LEVEL_ORDER = list(VALID_THINKING_LEVELS)

_TRIVIAL_PATTERNS = re.compile(
    r"^\s*(click|tap|press|hit|scroll|focus|minimize|maximize|close|back|forward|refresh|reload|"
    r"pause|play|mute|unmute|stop|open\s+(notepad|calculator|calc|chrome|edge|settings|explorer|paint))\b",
    re.IGNORECASE,
)

_HIGH_PATTERNS = re.compile(
    r"\b(debug|fix|error|bug|crash|exception|formula|spreadsheet|excel|pivot|chart|"
    r"analyze|compare|refactor|script|code|python|javascript|sql|regex|install|troubleshoot|"
    r"configure|automate|batch|multi[- ]step|workflow|summarize|extract|verify)\b",
    re.IGNORECASE,
)

_XHIGH_PATTERNS = re.compile(
    r"\b(root[- ]cause|architect|migration|security|audit|proof|optimize\s+complex|"
    r"reverse[- ]engineer|diagnose\s+deep|write\s+a\s+full|build\s+an\s+app)\b",
    re.IGNORECASE,
)

_LOW_HINT_PATTERNS = re.compile(
    r"\b(type|write|enter|paste|copy|search|look\s+up|toggle|switch\s+to|go\s+to|select)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RoutingDecision:
    level: str
    reason: str
    escalated_from: str | None = None
    source: str = "heuristic"


def clamp_level(level: str, default: str = "medium") -> str:
    norm = (level or "").strip().lower()
    return norm if norm in LEVEL_ORDER else default


def escalate_level(level: str, steps: int = 1) -> str:
    norm = clamp_level(level)
    idx = LEVEL_ORDER.index(norm)
    new_idx = max(0, min(len(LEVEL_ORDER) - 1, idx + steps))
    return LEVEL_ORDER[new_idx]


def choose_thinking_level_heuristic(
    goal: str,
    *,
    step_index: int = 0,
    consecutive_stalls: int = 0,
    consecutive_errors: int = 0,
    complexity_hint: str | None = None,
) -> RoutingDecision:
    """Zero-API-cost thinking level selector with stall/error escalation."""
    hint = (complexity_hint or "").strip().lower()
    if hint in LEVEL_ORDER:
        base = hint
        reason = f"Voice hint requested '{hint}'"
    else:
        text = (goal or "").strip()
        word_count = len(text.split())
        if _XHIGH_PATTERNS.search(text):
            base = "xhigh"
            reason = "Deep architectural/diagnostic task detected"
        elif _HIGH_PATTERNS.search(text) or word_count >= 28:
            base = "high"
            reason = "Complex or multi-constraint task detected"
        elif _TRIVIAL_PATTERNS.search(text) and word_count <= 9 and step_index == 0:
            base = "minimal"
            reason = "Simple single-step UI action"
        elif _LOW_HINT_PATTERNS.search(text) and word_count <= 14:
            base = "low"
            reason = "Straightforward input or navigation step"
        elif word_count <= 6:
            base = "low"
            reason = "Short desktop command"
        else:
            base = "medium"
            reason = "Balanced interactive desktop step"

    # Follow-up routine steps after initial planning can drop one notch when smooth
    if (
        not hint
        and step_index >= 2
        and consecutive_stalls == 0
        and consecutive_errors == 0
        and base == "high"
        and not _XHIGH_PATTERNS.search(goal or "")
    ):
        base = "medium"
        reason = "Smooth follow-up step stepped down to medium"

    bump = min(3, max(0, consecutive_stalls) + max(0, consecutive_errors))
    if bump > 0:
        escalated = escalate_level(base, bump)
        if escalated != base:
            return RoutingDecision(
                level=escalated,
                reason=f"Auto-escalated after {consecutive_stalls} stall(s), {consecutive_errors} error(s)",
                escalated_from=base,
                source="heuristic+escalation",
            )
    return RoutingDecision(level=base, reason=reason, source="heuristic")


def choose_thinking_level(
    goal: str,
    *,
    mode: str = "auto",
    router_mode: str = "heuristic",
    step_index: int = 0,
    consecutive_stalls: int = 0,
    consecutive_errors: int = 0,
    complexity_hint: str | None = None,
    api_key: str | None = None,
    decision_model: str = DEFAULT_DECISION_MODEL,
    screenshot_b64: str | None = None,
) -> RoutingDecision:
    """Select thinking level according to user mode, optional Decisions API, and escalation."""
    if mode in LEVEL_ORDER:
        return RoutingDecision(level=mode, reason=f"Manual override '{mode}'", source="manual")

    # Only invoke Decisions API on the first turn when explicitly opted in (saves Free Tier quota)
    if (
        router_mode == "decision_api"
        and step_index == 0
        and api_key
        and consecutive_stalls == 0
        and consecutive_errors == 0
    ):
        api_decision = _classify_with_decision_api(
            goal=goal,
            api_key=api_key,
            model=decision_model,
            screenshot_b64=screenshot_b64,
        )
        if api_decision is not None:
            return api_decision

    return choose_thinking_level_heuristic(
        goal,
        step_index=step_index,
        consecutive_stalls=consecutive_stalls,
        consecutive_errors=consecutive_errors,
        complexity_hint=complexity_hint,
    )


def _classify_with_decision_api(
    *,
    goal: str,
    api_key: str,
    model: str,
    screenshot_b64: str | None = None,
) -> RoutingDecision | None:
    """Use `gemini-decision-2` on v1beta to classify task difficulty cheaply."""
    try:
        from google import genai  # noqa: PLC0415

        client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
        input_payload: Any
        if screenshot_b64:
            input_payload = [
                {"type": "text", "text": f"Desktop task request: {goal}"},
                {"type": "image", "mime_type": "image/jpeg", "data": screenshot_b64},
            ]
        else:
            input_payload = f"Desktop task request: {goal}"

        result = client.decisions.create(
            model=model,
            input=input_payload,
            questions={
                "thinking_level": {
                    "type": "choice",
                    "instructions": (
                        "Pick the lowest Gemini thinking level that reliably solves this desktop UI task."
                    ),
                    "criteria": {
                        "minimal": "Single obvious click, scroll, focus, or launch action.",
                        "low": "Simple typing, short navigation, or 2 obvious clicks.",
                        "medium": "Typical multi-step desktop UI workflow or form filling.",
                        "high": "Complex UI reasoning, debugging, spreadsheet formulas, or ambiguous layout.",
                        "xhigh": "Very hard root-cause diagnosis, multi-app planning, or intricate coding task.",
                    },
                }
            },
        )
        answer = result.answers.get("thinking_level")
        choice = getattr(answer, "choice", None) if answer is not None else None
        if isinstance(choice, str) and choice in LEVEL_ORDER:
            conf = getattr(answer, "confidence", None)
            conf_str = f" (confidence {conf:.2f})" if isinstance(conf, (int, float)) else ""
            return RoutingDecision(
                level=choice,
                reason=f"Classified by {model}{conf_str}",
                source="decision_api",
            )
    except Exception:
        return None
    return None
