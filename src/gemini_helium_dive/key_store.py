"""Multi-account API key profile manager backed by Windows Credential Manager.

Secrets (Gemini API keys) are stored ONLY in the OS keyring (`keyring` package),
never written in plaintext to profiles.json. Non-secret metadata such as labels,
tier tags, daily request counters (resetting at midnight Pacific Time), and
429 cooldown state are persisted in `%APPDATA%/Gemini Helium Dive/profiles.json`.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal, Protocol

from .config import get_profiles_path

KEYRING_SERVICE = "GeminiHeliumDive.GeminiApiKey"
AccountTier = Literal["free", "paid"]


class SecretBackend(Protocol):
    def get_password(self, service: str, username: str) -> str | None: ...
    def set_password(self, service: str, username: str, password: str) -> None: ...
    def delete_password(self, service: str, username: str) -> None: ...


class SystemKeyringBackend:
    """Default OS Credential Manager backend via `keyring`."""

    def __init__(self) -> None:
        import keyring  # noqa: PLC0415

        self._keyring = keyring

    def get_password(self, service: str, username: str) -> str | None:
        return self._keyring.get_password(service, username)

    def set_password(self, service: str, username: str, password: str) -> None:
        self._keyring.set_password(service, username, password)

    def delete_password(self, service: str, username: str) -> None:
        try:
            self._keyring.delete_password(service, username)
        except Exception:
            pass


def pacific_date_key(now_utc: datetime | None = None) -> str:
    """Return YYYY-MM-DD in US Pacific Time (matches AI Studio daily quota resets)."""
    dt = now_utc or datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    try:
        from zoneinfo import ZoneInfo  # noqa: PLC0415

        pt = dt.astimezone(ZoneInfo("America/Los_Angeles"))
        return pt.strftime("%Y-%m-%d")
    except Exception:
        # Pure-stdlib US Pacific DST fallback (2nd Sunday Mar .. 1st Sunday Nov)
        year = dt.year
        mar_first = datetime(year, 3, 1, tzinfo=timezone.utc)
        dst_start_day = 1 + (6 - mar_first.weekday()) % 7 + 7
        dst_start = datetime(year, 3, dst_start_day, 10, 0, tzinfo=timezone.utc)
        nov_first = datetime(year, 11, 1, tzinfo=timezone.utc)
        dst_end_day = 1 + (6 - nov_first.weekday()) % 7
        dst_end = datetime(year, 11, dst_end_day, 9, 0, tzinfo=timezone.utc)
        offset = timedelta(hours=-7) if dst_start <= dt < dst_end else timedelta(hours=-8)
        return (dt + offset).strftime("%Y-%m-%d")


def mask_api_key(api_key: str) -> str:
    key = (api_key or "").strip()
    if not key:
        return "(missing)"
    if len(key) <= 10:
        return "*" * len(key)
    return f"{key[:4]}...{key[-4:]}"


@dataclass
class AccountProfile:
    id: str
    label: str
    tier: AccountTier = "free"
    enabled: bool = True
    daily_limit_hint: int = 20
    key_hint: str = ""
    requests_today: int = 0
    live_sessions_today: int = 0
    quota_date: str = ""
    last_error: str = ""
    last_429_ts: float = 0.0
    cooldown_until_ts: float = 0.0
    created_ts: float = 0.0
    notes: str = ""

    def sync_date(self, today: str | None = None) -> None:
        current = today or pacific_date_key()
        if self.quota_date != current:
            self.quota_date = current
            self.requests_today = 0
            self.live_sessions_today = 0
            if self.last_error and "429" in self.last_error:
                self.last_error = ""

    def is_cooling_down(self, now: float | None = None) -> bool:
        ts = now if now is not None else time.time()
        return self.cooldown_until_ts > ts

    def cooldown_remaining_sec(self, now: float | None = None) -> int:
        ts = now if now is not None else time.time()
        return max(0, int(self.cooldown_until_ts - ts))

    def status_label(self, now: float | None = None) -> str:
        if not self.enabled:
            return "Disabled"
        if self.is_cooling_down(now):
            rem = self.cooldown_remaining_sec(now)
            return f"Rate limited ({rem}s)"
        if self.tier == "free" and self.requests_today >= self.daily_limit_hint:
            return "Daily hint reached"
        if self.last_error:
            return "Issue"
        return "Ready"


class KeyStore:
    """Manages named Gemini API key profiles securely."""

    def __init__(
        self,
        profiles_path: Path | None = None,
        secret_backend: SecretBackend | None = None,
    ) -> None:
        self.profiles_path = profiles_path or get_profiles_path()
        self._secrets: SecretBackend = secret_backend or SystemKeyringBackend()
        self.profiles: list[AccountProfile] = []
        self.active_profile_id: str | None = None
        self.load()

    def load(self) -> None:
        if not self.profiles_path.exists():
            self.profiles = []
            self.active_profile_id = None
            return
        try:
            raw = json.loads(self.profiles_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.profiles = []
            self.active_profile_id = None
            return
        today = pacific_date_key()
        known = {f.name for f in AccountProfile.__dataclass_fields__.values()}
        loaded: list[AccountProfile] = []
        for item in raw.get("profiles", []):
            if not isinstance(item, dict) or "id" not in item or "label" not in item:
                continue
            filtered = {k: v for k, v in item.items() if k in known}
            profile = AccountProfile(**filtered)
            profile.sync_date(today)
            loaded.append(profile)
        self.profiles = loaded
        active_id = raw.get("active_profile_id")
        if active_id and any(p.id == active_id for p in self.profiles):
            self.active_profile_id = active_id
        elif self.profiles:
            self.active_profile_id = self.profiles[0].id
        else:
            self.active_profile_id = None

    def save(self) -> None:
        self.profiles_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "active_profile_id": self.active_profile_id,
            "profiles": [asdict(p) for p in self.profiles],
        }
        tmp = self.profiles_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self.profiles_path)

    def add_profile(
        self,
        label: str,
        api_key: str,
        tier: AccountTier = "free",
        daily_limit_hint: int = 20,
        notes: str = "",
        set_active: bool = True,
    ) -> AccountProfile:
        clean_label = label.strip()
        clean_key = api_key.strip()
        if not clean_label:
            raise ValueError("Account label cannot be empty.")
        if not clean_key:
            raise ValueError("API key cannot be empty.")
        pid = uuid.uuid4().hex[:12]
        profile = AccountProfile(
            id=pid,
            label=clean_label,
            tier="paid" if tier == "paid" else "free",
            enabled=True,
            daily_limit_hint=max(1, int(daily_limit_hint)),
            key_hint=mask_api_key(clean_key),
            quota_date=pacific_date_key(),
            created_ts=time.time(),
            notes=notes.strip(),
        )
        self._secrets.set_password(KEYRING_SERVICE, pid, clean_key)
        self.profiles.append(profile)
        if set_active or self.active_profile_id is None:
            self.active_profile_id = pid
        self.save()
        return profile

    def update_profile(
        self,
        profile_id: str,
        *,
        label: str | None = None,
        api_key: str | None = None,
        tier: AccountTier | None = None,
        daily_limit_hint: int | None = None,
        enabled: bool | None = None,
        notes: str | None = None,
    ) -> AccountProfile:
        profile = self.get_profile(profile_id)
        if profile is None:
            raise KeyError(f"Profile not found: {profile_id}")
        if label is not None:
            clean_label = label.strip()
            if not clean_label:
                raise ValueError("Account label cannot be empty.")
            profile.label = clean_label
        if api_key is not None and api_key.strip():
            clean_key = api_key.strip()
            self._secrets.set_password(KEYRING_SERVICE, profile.id, clean_key)
            profile.key_hint = mask_api_key(clean_key)
            profile.last_error = ""
            profile.cooldown_until_ts = 0.0
        if tier is not None:
            profile.tier = "paid" if tier == "paid" else "free"
        if daily_limit_hint is not None:
            profile.daily_limit_hint = max(1, int(daily_limit_hint))
        if enabled is not None:
            profile.enabled = bool(enabled)
        if notes is not None:
            profile.notes = notes.strip()
        self.save()
        return profile

    def delete_profile(self, profile_id: str) -> None:
        self._secrets.delete_password(KEYRING_SERVICE, profile_id)
        self.profiles = [p for p in self.profiles if p.id != profile_id]
        if self.active_profile_id == profile_id:
            self.active_profile_id = self.profiles[0].id if self.profiles else None
        self.save()

    def get_profile(self, profile_id: str | None) -> AccountProfile | None:
        if not profile_id:
            return None
        for profile in self.profiles:
            if profile.id == profile_id:
                profile.sync_date()
                return profile
        return None

    def get_active_profile(self) -> AccountProfile | None:
        if self.active_profile_id:
            profile = self.get_profile(self.active_profile_id)
            if profile is not None:
                return profile
        if self.profiles:
            self.active_profile_id = self.profiles[0].id
            self.save()
            self.profiles[0].sync_date()
            return self.profiles[0]
        return None

    def set_active_profile(self, profile_id: str) -> AccountProfile:
        profile = self.get_profile(profile_id)
        if profile is None:
            raise KeyError(f"Profile not found: {profile_id}")
        self.active_profile_id = profile_id
        self.save()
        return profile

    def get_api_key(self, profile_id: str | None = None) -> str | None:
        target = self.get_profile(profile_id) if profile_id else self.get_active_profile()
        if target is None:
            return None
        return self._secrets.get_password(KEYRING_SERVICE, target.id)

    def record_request(self, profile_id: str, *, is_live_session: bool = False) -> None:
        profile = self.get_profile(profile_id)
        if profile is None:
            return
        profile.sync_date()
        if is_live_session:
            profile.live_sessions_today += 1
        else:
            profile.requests_today += 1
        profile.last_error = ""
        self.save()

    def record_error(
        self,
        profile_id: str,
        message: str,
        *,
        is_rate_limit: bool = False,
        cooldown_sec: int = 65,
    ) -> None:
        profile = self.get_profile(profile_id)
        if profile is None:
            return
        profile.last_error = (message or "")[:220]
        if is_rate_limit:
            now = time.time()
            profile.last_429_ts = now
            profile.cooldown_until_ts = now + max(10, cooldown_sec)
        self.save()

    def reset_counters(self, profile_id: str) -> None:
        profile = self.get_profile(profile_id)
        if profile is None:
            return
        profile.requests_today = 0
        profile.live_sessions_today = 0
        profile.quota_date = pacific_date_key()
        profile.last_error = ""
        profile.cooldown_until_ts = 0.0
        self.save()

    def find_next_available(self, exclude_id: str | None = None) -> AccountProfile | None:
        """Find the next enabled profile with a stored key that is not cooling down."""
        now = time.time()
        if not self.profiles:
            return None
        start = 0
        if exclude_id:
            for idx, p in enumerate(self.profiles):
                if p.id == exclude_id:
                    start = (idx + 1) % len(self.profiles)
                    break
        for offset in range(len(self.profiles)):
            candidate = self.profiles[(start + offset) % len(self.profiles)]
            if candidate.id == exclude_id:
                continue
            candidate.sync_date()
            if not candidate.enabled or candidate.is_cooling_down(now):
                continue
            if candidate.tier == "free" and candidate.requests_today >= candidate.daily_limit_hint:
                continue
            if self._secrets.get_password(KEYRING_SERVICE, candidate.id):
                return candidate
        return None
