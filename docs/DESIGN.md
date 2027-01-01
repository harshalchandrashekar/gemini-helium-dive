# Gemini Helium Dive — Design Document

A native Windows desktop AI assistant inspired by OpenAI Skydive, powered by Gemini API keys with multi-account profile switching, live voice + screen sharing, a click-through visual pointer overlay, desktop computer use via `gemini-helium`, and automatic thinking-level routing.

## Key Requirements
1. **Windows Desktop App + Installer**: Packaged as a standalone Windows setup file (`GeminiHeliumDive-Setup-1.0.0.exe`) using PyInstaller + Inno Setup (per-user install, no admin required, Start Menu & optional Desktop shortcuts, clean uninstaller).
2. **Multi-Account API Key Management**: Support multiple named API key profiles (stored securely in Windows Credential Manager via `keyring`, never plaintext in JSON). Support manual switching, per-profile local daily request tracking (resetting at midnight Pacific Time), connection testing, and an optional user-enabled auto-failover switch on `429` / quota errors.
3. **Free-Tier Friendly**: Zero extra API calls required for thinking-level routing by default (built-in heuristic + retry escalation; optional `gemini-decision-2` AI router). Built-in max-steps limit, rate-limit throttling, Dry-Run/Highlight-Only mode, and a Guide Mode fallback using `gemini-helium` structured tool calls if `computer_use` is blocked on an unpaid key.
4. **Live Voice & Screen Sharing**: Uses `google-genai` Live Interactions API (`v1beta`, `store=False`) with `gemini-live-1` (stable default) or `gemini-live-duplex-1` (preview option), 16 kHz mic input, 24 kHz audio output, 1 FPS screen streaming, and custom tools (`highlight_screen_region`, `run_desktop_task`, `stop_desktop_task`).
5. **Automatic Thinking-Level Switching**: Routes each `gemini-helium` turn dynamically across `minimal`, `low`, `medium`, `high`, and `xhigh`, escalating automatically on repeated failures or stalled screens.
6. **Safety & User Control**: Always-on-top compact Mini Pill, transparent click-through target/arrow overlay, PyAutoGUI failsafe, global `Ctrl+Shift+Esc` emergency stop, confirmation prompts for risky/destructive actions, and opt-in prompt-injection screenshot scanning.
