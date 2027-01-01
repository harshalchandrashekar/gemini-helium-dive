"""Real-time voice + 1 FPS screen-sharing manager using Gemini Live Interactions (`v1beta`).

Supports:
- `gemini-live-1` (stable default, 70+ languages, turn-based + immediate text barge-in)
- `gemini-live-duplex-1` (preview, full-duplex overlapping English AV + zero-PCM keepalive)
"""

from __future__ import annotations

import asyncio
import base64
import queue
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np

from .config import AppSettings
from .computer_use_agent import is_rate_limit_error
from .key_store import AccountProfile, KeyStore
from .screen_capture import capture_screen

INPUT_SAMPLE_RATE = 16000
OUTPUT_SAMPLE_RATE = 24000
INPUT_CHUNK_SAMPLES = 1600  # 100 ms @ 16 kHz (3200 bytes PCM16 LE mono)
ZERO_PCM_200MS_B64 = base64.b64encode(bytes(INPUT_SAMPLE_RATE * 2 // 5)).decode("ascii")

_LIVE_SYSTEM_PROMPT = (
    "You are Gemini Helium Dive, a helpful, sharp real-time Windows desktop assistant. "
    "You can see the user's live screen frames and hear their voice. Keep spoken answers concise and natural. "
    "When pointing something out on screen, call `highlight_screen_region` with normalized 0-999 coordinates and a short label. "
    "When the user asks you to perform actions on the computer (click, type, open apps, fix spreadsheets, multi-step tasks), "
    "call `run_desktop_task` with the clear goal and a complexity hint ('minimal', 'low', 'medium', 'high', or 'xhigh'). "
    "If the user says stop or cancel while a task is running, call `stop_desktop_task` immediately."
)

_LIVE_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": "highlight_screen_region",
        "description": "Draw a glowing ring/arrow on the user's screen to point out a button or area (normalized 0..999).",
        "parameters": {
            "type": "object",
            "properties": {
                "x": {"type": "integer", "description": "Horizontal coordinate 0..999"},
                "y": {"type": "integer", "description": "Vertical coordinate 0..999"},
                "label": {"type": "string", "description": "Short text label shown beside the highlight"},
                "style": {"type": "string", "enum": ["ring", "arrow", "click"]},
            },
            "required": ["x", "y", "label"],
        },
    },
    {
        "type": "function",
        "name": "run_desktop_task",
        "description": "Delegate desktop clicking, typing, scrolling, or multi-step UI execution to Gemini Helium.",
        "parameters": {
            "type": "object",
            "properties": {
                "goal": {"type": "string", "description": "Clear actionable instruction for the desktop agent"},
                "complexity": {
                    "type": "string",
                    "enum": ["minimal", "low", "medium", "high", "xhigh"],
                    "description": "Estimated thinking difficulty for Gemini Helium",
                },
            },
            "required": ["goal"],
        },
    },
    {
        "type": "function",
        "name": "stop_desktop_task",
        "description": "Immediately abort any running desktop automation task.",
        "parameters": {"type": "object", "properties": {}},
    },
]


@dataclass
class LiveEvent:
    kind: str  # "status" | "connected" | "disconnected" | "transcript" | "tool" | "quota" | "error" | "screen_frame"
    message: str = ""
    data: dict[str, Any] | None = None


def _get_field(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _is_tiny_leading_zero_pcm(chunk: bytes) -> bool:
    return len(chunk) == 0 or (len(chunk) <= 4 and all(b == 0 for b in chunk))


class AudioOutputPlayer:
    """Thread-safe 24 kHz 16-bit mono PCM playback stream with barge-in flush."""

    def __init__(self, device_index: int | None = None) -> None:
        self._device_index = device_index
        self._queue: queue.Queue[bytes] = queue.Queue()
        self._buffer = bytearray()
        self._lock = threading.Lock()
        self._stream: Any = None
        self._saw_nonzero = False

    def start(self) -> None:
        import sounddevice as sd  # noqa: PLC0415

        def callback(outdata: Any, frames: int, _time_info: Any, _status: Any) -> None:
            needed = frames * 2  # int16 mono
            out = bytearray()
            with self._lock:
                while len(out) < needed:
                    if self._buffer:
                        take = min(needed - len(out), len(self._buffer))
                        out.extend(self._buffer[:take])
                        del self._buffer[:take]
                    else:
                        try:
                            chunk = self._queue.get_nowait()
                        except queue.Empty:
                            break
                        self._buffer.extend(chunk)
            if len(out) < needed:
                out.extend(bytes(needed - len(out)))
            outdata[:] = np.frombuffer(bytes(out), dtype=np.int16).reshape(-1, 1)

        self._stream = sd.OutputStream(
            samplerate=OUTPUT_SAMPLE_RATE,
            channels=1,
            dtype="int16",
            device=self._device_index,
            callback=callback,
            blocksize=1200,  # 50 ms
        )
        self._stream.start()

    def push(self, pcm_bytes: bytes) -> None:
        if not self._saw_nonzero and _is_tiny_leading_zero_pcm(pcm_bytes):
            return
        self._saw_nonzero = True
        self._queue.put(pcm_bytes)

    def clear(self) -> None:
        with self._lock:
            self._buffer.clear()
            while True:
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    break
        self._saw_nonzero = False

    def stop(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        self.clear()


class LiveSessionController:
    """Manages a live bidirectional audio+screen session on a dedicated asyncio thread."""

    def __init__(
        self,
        key_store: KeyStore,
        get_settings: Callable[[], AppSettings],
        on_event: Callable[[LiveEvent], None],
        on_highlight: Callable[[int, int, str, str], None],
        on_run_desktop_task: Callable[[str, str | None], str],
        on_stop_desktop_task: Callable[[], None],
    ) -> None:
        self.key_store = key_store
        self.get_settings = get_settings
        self.on_event = on_event
        self.on_highlight = on_highlight
        self.on_run_desktop_task = on_run_desktop_task
        self.on_stop_desktop_task = on_stop_desktop_task

        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_event: asyncio.Event | None = None
        self._text_queue: asyncio.Queue[tuple[str, str]] | None = None
        self._mic_enabled = True
        self._screen_enabled = True
        self._running = False

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def mic_enabled(self) -> bool:
        return self._mic_enabled

    @property
    def screen_enabled(self) -> bool:
        return self._screen_enabled

    def set_mic_enabled(self, enabled: bool) -> None:
        self._mic_enabled = bool(enabled)

    def set_screen_enabled(self, enabled: bool) -> None:
        self._screen_enabled = bool(enabled)

    def start(self, *, mic_enabled: bool = True, screen_enabled: bool = True) -> None:
        if self._running:
            return
        self._mic_enabled = mic_enabled
        self._screen_enabled = screen_enabled
        self._running = True
        self._thread = threading.Thread(target=self._thread_main, name="HeliumDiveLiveThread", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if not self._running:
            return
        if self._loop and self._stop_event:
            self._loop.call_soon_threadsafe(self._stop_event.set)
        self._running = False

    def send_text(self, text: str, *, mode: str = "immediate") -> None:
        clean = (text or "").strip()
        if not clean or not self._running or not self._loop or not self._text_queue:
            return
        self._loop.call_soon_threadsafe(self._text_queue.put_nowait, (clean, mode))

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._run_async())
        except Exception as exc:
            self.on_event(LiveEvent("error", f"Live session crashed: {exc}"))
        finally:
            self._running = False
            self.on_event(LiveEvent("disconnected", "Live session ended."))

    async def _run_async(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop_event = asyncio.Event()
        self._text_queue = asyncio.Queue()

        settings = self.get_settings()
        profile: AccountProfile | None = self.key_store.get_active_profile()
        api_key = self.key_store.get_api_key(profile.id) if profile else None
        if not profile or not api_key:
            self.on_event(LiveEvent("error", "No active Gemini API key. Add one in the Accounts tab."))
            return

        model = settings.live_model
        is_duplex = model == "gemini-live-duplex-1"
        thinking_level = settings.live_thinking_level
        if is_duplex and thinking_level == "minimal":
            thinking_level = "medium"

        sys_prompt = _LIVE_SYSTEM_PROMPT
        if settings.custom_system_prompt.strip():
            sys_prompt = f"{sys_prompt}\n\n{settings.custom_system_prompt.strip()}"

        from google import genai  # noqa: PLC0415

        client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})

        self.on_event(LiveEvent("status", f"Connecting to {model} ({profile.label})..."))
        try:
            interaction = await client.aio.interactions.create(
                model=model,
                store=False,
                system_instruction=sys_prompt,
                tools=_LIVE_TOOLS,
                generation_config={
                    "thinking_level": thinking_level,  # lowercase on Live Interactions
                    "speech_config": [{"voice": settings.live_voice or "Fola", "language": settings.live_language or "en-US"}],
                    "audio_config": {
                        "input_stream": "audio/pcm;rate=16000",
                        "vad_mode": "auto",
                    },
                },
                api_version="v1beta",
            )
            self.key_store.record_request(profile.id, is_live_session=True)
        except Exception as exc:
            if is_rate_limit_error(exc):
                self.key_store.record_error(profile.id, f"429 Live session limit: {exc}", is_rate_limit=True)
                self.on_event(
                    LiveEvent(
                        "quota",
                        f"Live quota / rate limit reached on '{profile.label}'. Switch accounts or retry later.",
                        {"profile_id": profile.id, "label": profile.label},
                    )
                )
            else:
                self.key_store.record_error(profile.id, str(exc), is_rate_limit=False)
                self.on_event(LiveEvent("error", f"Failed to start {model}: {exc}"))
            return

        interaction_id = getattr(interaction, "id", None)
        if not interaction_id:
            self.on_event(LiveEvent("error", "Live API returned no interaction ID."))
            return

        player = AudioOutputPlayer(device_index=settings.output_device_index)
        try:
            player.start()
        except Exception as exc:
            self.on_event(LiveEvent("error", f"Audio output failed to open: {exc}"))
            return

        mic_queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=32)
        loop = asyncio.get_running_loop()

        def mic_callback(indata: Any, _frames: int, _time_info: Any, _status: Any) -> None:
            if not self._mic_enabled:
                return
            pcm = np.asarray(indata, dtype=np.int16).tobytes()
            def _push() -> None:
                if not mic_queue.full():
                    mic_queue.put_nowait(pcm)
            loop.call_soon_threadsafe(_push)

        import sounddevice as sd  # noqa: PLC0415

        mic_stream = None
        try:
            mic_stream = sd.InputStream(
                samplerate=INPUT_SAMPLE_RATE,
                channels=1,
                dtype="int16",
                blocksize=INPUT_CHUNK_SAMPLES,
                device=settings.input_device_index,
                callback=mic_callback,
            )
            mic_stream.start()
        except Exception as exc:
            self.on_event(LiveEvent("status", f"Mic unavailable ({exc}); continuing with screen/text only."))

        reconnecting = True
        try:
            while reconnecting and not self._stop_event.is_set():
                reconnecting = await self._run_connected_loop(
                    client=client,
                    interaction_id=interaction_id,
                    model=model,
                    is_duplex=is_duplex,
                    settings=settings,
                    mic_queue=mic_queue,
                    player=player,
                )
        finally:
            if mic_stream is not None:
                try:
                    mic_stream.stop()
                    mic_stream.close()
                except Exception:
                    pass
            player.stop()

    async def _run_connected_loop(
        self,
        *,
        client: Any,
        interaction_id: str,
        model: str,
        is_duplex: bool,
        settings: AppSettings,
        mic_queue: asyncio.Queue[bytes],
        player: AudioOutputPlayer,
    ) -> bool:
        """Connect to one interaction stream; returns True if reconnection is requested."""
        reconnect_requested = False
        send_error: list[Exception] = []
        stop_local = asyncio.Event()

        async with client.aio.interactions.connect(interaction_id, api_version="v1beta") as session:
            self.on_event(LiveEvent("connected", f"Live connected ({model})", {"model": model}))

            async def audio_sender() -> None:
                try:
                    last_send = time.monotonic()
                    while not self._stop_event.is_set() and not stop_local.is_set():
                        try:
                            pcm = await asyncio.wait_for(mic_queue.get(), timeout=0.2)
                            b64 = base64.b64encode(pcm).decode("ascii")
                            await session.send({"event_type": "input.audio.append", "data": b64})
                            last_send = time.monotonic()
                        except asyncio.TimeoutError:
                            # Duplex 1 WebSocket requires continuous zero-PCM keepalive every 100-500 ms
                            if is_duplex and (time.monotonic() - last_send) >= 0.18:
                                await session.send({"event_type": "input.audio.append", "data": ZERO_PCM_200MS_B64})
                                last_send = time.monotonic()
                except Exception as exc:
                    send_error.append(exc)
                    stop_local.set()

            async def screen_sender() -> None:
                interval = 1.0 / max(0.2, min(1.0, settings.screen_fps))
                try:
                    while not self._stop_event.is_set() and not stop_local.is_set():
                        if self._screen_enabled:
                            frame = await asyncio.to_thread(
                                capture_screen,
                                monitor_index=settings.monitor_index,
                                max_width=settings.live_jpeg_max_width,
                                for_live=True,
                            )
                            await session.send(
                                {
                                    "event_type": "input.video.append",
                                    "mime_type": "image/jpeg",
                                    "data": frame.base64_data,
                                }
                            )
                            self.on_event(LiveEvent("screen_frame", "", {"bytes": frame.data}))
                        await asyncio.sleep(interval)
                except Exception as exc:
                    send_error.append(exc)
                    stop_local.set()

            async def text_sender() -> None:
                try:
                    while not self._stop_event.is_set() and not stop_local.is_set():
                        try:
                            text, mode = await asyncio.wait_for(self._text_queue.get(), timeout=0.25)
                        except asyncio.TimeoutError:
                            continue
                        if is_duplex:
                            self.on_event(
                                LiveEvent("status", "Mid-session typed barge-in is supported on gemini-live-1 only; speak or switch to gemini-live-1.")
                            )
                            continue
                        await session.send(
                            {
                                "event_type": "input",
                                "content": [{"type": "text", "text": text}],
                                "mode": mode if mode in ("queue", "immediate") else "immediate",
                            }
                        )
                        self.on_event(
                            LiveEvent("transcript", text, {"source": "user", "final": True, "transcript_id": f"typed-{time.monotonic()}"})
                        )
                except Exception as exc:
                    send_error.append(exc)
                    stop_local.set()

            async def receiver() -> None:
                nonlocal reconnect_requested
                async for event in session.receive():
                    if self._stop_event.is_set() or stop_local.is_set():
                        break
                    etype = str(_get_field(event, "event_type", "") or "")

                    if etype == "output.audio.append":
                        raw = _get_field(event, "data", "")
                        if raw:
                            player.push(base64.b64decode(raw))

                    elif etype == "output.interrupted":
                        if not is_duplex:
                            player.clear()

                    elif etype in ("output.transcript.delta", "output.transcript.stop"):
                        text = str(_get_field(event, "text", "") or "")
                        if text:
                            self.on_event(
                                LiveEvent(
                                    "transcript",
                                    text,
                                    {
                                        "source": str(_get_field(event, "source", "model")),
                                        "transcript_id": str(_get_field(event, "transcript_id", "default")),
                                        "final": etype == "output.transcript.stop" or _get_field(event, "transcription_type") == "final",
                                    },
                                )
                            )

                    elif etype == "function_call":
                        call_id = str(_get_field(event, "call_id", "") or _get_field(event, "id", ""))
                        name = str(_get_field(event, "name", "") or "")
                        args = _get_field(event, "arguments", {}) or {}
                        asyncio.create_task(self._handle_tool_call(session, call_id, name, dict(args), settings))

                    elif etype == "interaction.requires_reconnection":
                        reconnect_requested = True
                        self.on_event(LiveEvent("status", "Reconnecting live session..."))
                        break

                    elif etype == "error":
                        err_obj = _get_field(event, "error", {})
                        err_msg = str(_get_field(err_obj, "message", err_obj))
                        err_code = str(_get_field(err_obj, "code", ""))
                        if "rate_limit" in err_code.lower() or "quota" in err_code.lower() or "429" in err_msg:
                            self.on_event(LiveEvent("quota", f"Live rate limit: {err_msg}"))
                        else:
                            self.on_event(LiveEvent("error", f"Live error ({err_code}): {err_msg}"))

                    elif etype in ("interaction.completed", "interaction.cancelled"):
                        break

            async def stop_watcher() -> None:
                while not self._stop_event.is_set() and not stop_local.is_set():
                    await asyncio.sleep(0.15)
                stop_local.set()

            tasks = [
                asyncio.create_task(audio_sender()),
                asyncio.create_task(screen_sender()),
                asyncio.create_task(text_sender()),
                asyncio.create_task(receiver()),
                asyncio.create_task(stop_watcher()),
            ]
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            stop_local.set()
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

            if send_error:
                self.on_event(LiveEvent("error", f"Live stream send error: {send_error[0]}"))
            elif not reconnect_requested:
                try:
                    await session.complete()
                except Exception:
                    pass
            else:
                try:
                    await session.detach()
                except Exception:
                    pass

        return reconnect_requested

    async def _handle_tool_call(
        self,
        session: Any,
        call_id: str,
        name: str,
        args: dict[str, Any],
        settings: AppSettings,
    ) -> None:
        self.on_event(LiveEvent("tool", f"Tool call: {name}({args})", {"name": name, "args": args}))
        result_text = "Done."
        is_error = False
        try:
            if name == "highlight_screen_region":
                from .desktop_actions import denormalize_point  # noqa: PLC0415
                from .screen_capture import get_monitor  # noqa: PLC0415

                mon = get_monitor(settings.monitor_index)
                px, py = denormalize_point(args.get("x", 500), args.get("y", 500), mon)
                label = str(args.get("label", "Look here"))
                style = str(args.get("style", "ring"))
                self.on_highlight(px, py, label, style)
                result_text = f"Highlighted '{label}' at ({px}, {py})."

            elif name == "run_desktop_task":
                goal = str(args.get("goal", "")).strip()
                complexity = args.get("complexity")
                if not goal:
                    result_text = "Missing goal."
                    is_error = True
                else:
                    result_text = await asyncio.to_thread(self.on_run_desktop_task, goal, complexity)

            elif name == "stop_desktop_task":
                self.on_stop_desktop_task()
                result_text = "Stopped active desktop task."

            else:
                result_text = f"Unknown tool: {name}"
                is_error = True
        except Exception as exc:
            result_text = f"Tool error: {exc}"
            is_error = True

        try:
            await session.send(
                {
                    "event_type": "function_result",
                    "call_id": call_id,
                    "name": name,
                    "is_error": is_error,
                    "result": result_text,
                }
            )
        except Exception:
            pass
