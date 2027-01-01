# Gemini Helium Dive (v1.1.0)

A fast, minimal Windows desktop AI assistant inspired by OpenAI Skydive, powered by **Gemini API keys**:
- **Minimal Animated Webcam Orb UI** — launches directly as a tiny glowing camera-lens orb on your desktop showing live status animations (Idle breathing, Listening teal wave, Working spinning orbital arcs, Yielded amber, Error red). Click it to expand quick controls, or open **Studio / Accounts…** anytime.
- **Separate AI Ghost Cursor & Virtual Keyboard HUD** — draws an independent animated cyan/indigo AI cursor with floating keycap chips and uses **Windows UI Automation (`Invoke`/`Value`/`Toggle`/`Select`) + Win32 `PostMessageW` background delivery** where supported so your **real physical mouse stays free**. Immediately yields if you move your real cursor during fallback takeover!
- **Fast Startup & Adaptive Rate Limiter** — lazy-loaded Studio window, HTTPS keep-alive `genai.Client` reuse, parallel screenshot + UIA scan, zero-churn UI updates, and a sliding-window RPM limiter (0 ms wait on the first burst instead of a flat 12 s pause!).
- **Live Voice + 1 FPS Screen Sharing** via `gemini-live-1` (stable) or `gemini-live-duplex-1` (preview).
- **Desktop Computer Use** via `gemini-helium` (with automatic **Guide/Tool fallback** if `computer_use` isn't available on an unpaid Free Tier key).
- **Windows Accessibility Tree (UI Automation) Grounding** — built-in Cua-Driver-inspired UIA inspector attaches named controls + exact `0..999` coordinates alongside screenshots for fewer misclicks and fewer API calls. Optional **Cua Driver** (`github.com/trycua/cua`) detection is built into Settings.
- **Automatic Thinking-Level Switching** across `minimal`, `low`, `medium`, `high`, and `xhigh` — with zero-extra-API-call heuristic routing + automatic stall/error escalation (and optional `gemini-decision-2` AI router).
- **Multi-Account API Key Profiles** — add multiple Google AI Studio API keys (stored securely in **Windows Credential Manager**, never plaintext!), track daily usage (resetting at midnight Pacific Time), switch accounts with one click, and optionally auto-failover on HTTP `429`.
- **Global Emergency STOP (`Ctrl+Shift+Esc`)** + PyAutoGUI corner failsafe.

## Note on Separate Mouse & Keyboard
Windows natively provides a single OS-composited hardware cursor unless a signed virtual HID kernel driver is installed. **Gemini Helium Dive** pairs an animated click-through **AI Ghost Cursor + Virtual Keyboard HUD** with **non-stealing UIA / `PostMessageW` background delivery** (so standard Win32/WPF/UIA apps can be clicked and typed into without hijacking your mouse), plus automatic **user-cursor yielding** if hardware fallback is ever needed. For full driver-level background delivery across Chromium/custom-canvas apps, you can optionally install **Cua Driver** (`irm https://cua.ai/driver/install.ps1 | iex`).

## Getting Started
1. Run `GeminiHeliumDive-Setup-1.1.0.exe` (installs per-user under `%LOCALAPPDATA%\Programs\GeminiHeliumDive` — no admin rights needed).
2. The glowing **Webcam Orb** appears in the bottom-right corner — click it and open **Studio / Accounts…**.
2. Create a Gemini API key at [Google AI Studio](https://aistudio.google.com/apikey).
3. Open **Gemini Helium Dive → Accounts & API Keys → + Add API Key**, paste your key, pick `Free Tier` or `Paid`, and click **OK**.
4. Switch to **Assistant & Live**:
   - Click **Start Live Voice + Screen** to talk and share your screen (headphones recommended!).
   - Or type a desktop command and click **Run with Helium**.
   - Use **Settings → Dry-Run / Highlight-Only Mode** first if you want to test safely without moving the mouse.

## Privacy & Safety Notes
- API keys are stored encrypted in Windows Credential Manager via `keyring`; only non-secret metadata is saved in `%APPDATA%\GeminiHeliumDive\profiles.json`.
- On Google AI Studio's **Free Tier**, screenshots, prompts, and audio sent to the API may be used by Google to improve models — avoid showing passwords or banking pages on a free key.
- Press **`Ctrl+Shift+Esc`** (or slam the cursor into a screen corner for PyAutoGUI fail-safe) to immediately abort any action.

## Build from Source (Windows)
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\generate_icon.py
.\.venv\Scripts\python.exe -m pytest tests\test_core.py -v
.\scripts\build_setup.ps1
```

## License & Disclaimer
Released under the [MIT License](LICENSE). This is an unofficial open-source community project and is not affiliated with, endorsed by, or sponsored by Google or OpenAI. "Gemini" and "Skydive" are trademarks of their respective owners.
