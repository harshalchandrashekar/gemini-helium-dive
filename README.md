# Gemini Helium Dive

A Windows desktop AI assistant inspired by OpenAI Skydive, powered by **Gemini API keys**:
- **Live Voice + 1 FPS Screen Sharing** via `gemini-live-1` (stable) or `gemini-live-duplex-1` (preview).
- **Desktop Computer Use** via `gemini-helium` (with automatic **Guide/Tool fallback** if `computer_use` isn't available on an unpaid Free Tier key).
- **Windows Accessibility Tree (UI Automation) Grounding** — built-in Cua-Driver-inspired UIA inspector attaches named controls + exact `0..999` coordinates alongside screenshots for fewer misclicks and fewer API calls. Optional **Cua Driver** (`github.com/trycua/cua`) detection is built into Settings.
- **Automatic Thinking-Level Switching** across `minimal`, `low`, `medium`, `high`, and `xhigh` — with zero-extra-API-call heuristic routing + automatic stall/error escalation (and optional `gemini-decision-2` AI router).
- **Multi-Account API Key Profiles** — add multiple Google AI Studio API keys (stored securely in **Windows Credential Manager**, never plaintext!), track daily usage (resetting at midnight Pacific Time), switch accounts with one click, and optionally auto-failover on HTTP `429`.
- **Transparent Click-Through Screen Overlay** + **Floating Mini Pill** + **Global Emergency STOP (`Ctrl+Shift+Esc`)**.

## Getting Started
1. Run `GeminiHeliumDive-Setup-1.0.0.exe` (installs per-user under `%LOCALAPPDATA%\Programs\GeminiHeliumDive` — no admin rights needed).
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
