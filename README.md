# Circle to Search for Windows

Bring Android’s **Circle to Search** workflow to your Windows laptop or PC. Press a global hotkey anywhere on your desktop, drag a **rectangle** (or hold **`Shift`** for a freehand glowing **circle**) around anything on screen, and get instant **offline OCR with preserved indentation**, **Google Lens**, **web search**, **image copy/save**, and **AI visual answers** — wrapped in a **true black frosted-glass UI**.

---

## Features

- **System-wide global hotkey** — Press `Ctrl + Shift + Space` (customizable) over browsers, PDFs, videos, games, code editors, or desktop apps. Uses native Windows `RegisterHotKey` (no admin privileges required).
- **Rectangle crop by default + freehand glowing circle** — Drag a rounded rectangle with a prismatic halo and dimension badge. Hold **`Shift`** anytime for freehand glowing circle/lasso mode. Right-click or press **`Esc`** to cancel.
- **True black frosted-glass UI** — Native Windows Acrylic blur (`ACCENT_ENABLE_ACRYLICBLURBEHIND` / DWM rounded corners) with obsidian translucency, hairline borders, and crisp inverted controls.
- **Natural window behavior + optional Pin** — Clicking another app or tab sends the popup cleanly behind it (and it shows up in `Alt + Tab`). Click the **`⌖`** pin icon in the header whenever you want to keep a card on top.
- **Tabbed `Copy Text` & `Lens` switcher** — Smooth, unhurried sliding glass toggle between two focused modes:
  - **`Copy Text` (default on open)** — Immediately runs offline OCR (**RapidOCR `PP-OCRv4`**, with Windows WinRT OCR fallback) and copies the text with preserved line breaks, blank lines, and code indentation — **no API key needed**.
  - **`Lens`** — Switching to `Lens` automatically runs AI visual analysis (when an API key is set) and shows **Open in Google Lens** (clipboard + browser), quick chips (`Identify`, `Explain`, `Translate`, `Summarize`), and follow-up Q&A.
- **Multi-monitor & DPI aware** — Accurately crops on 125% / 150% / 200% Windows display scaling and multi-screen setups.
- **Private by design** — Screenshots are never uploaded to third-party file hosts. **Google Lens** only copies the crop to your clipboard so you paste it yourself.
- **System tray app** — Runs quietly in the background with optional silent launch on Windows startup.

---

## How It Works

```mermaid
flowchart LR
    A["Global Hotkey\n(Ctrl+Shift+Space)"] --> B["Frozen Multi-Monitor\nOverlay"]
    B --> C["Rectangle / Shift+Circle\nCrop (DPI-aware)"]
    C --> D["Frosted Black\nResult Sheet"]
    D --> E["Copy Text Tab (Default)\nOffline RapidOCR + Indentation"]
    D --> F["Lens Tab (On Switch)\nAuto AI Vision + Google Lens"]
```

---

## Requirements

- **Windows 10 or Windows 11** *(Windows Transparency Effects enabled for live Acrylic frost)*
- **Python 3.10+** (tested on Python 3.12 — check **"Add Python to PATH"** during install)

Dependencies (installed via `requirements.txt`):
- `PySide6` — overlay, tray icon, frosted glass UI, animations, and settings dialog
- `mss` — fast multi-monitor screen capture
- `Pillow` — image cropping, padding, and format conversion
- `rapidocr-onnxruntime` & `numpy` — accurate offline OCR (works well on dark-mode code)

---

## Installation & Quick Start

### Option A — Clone with Git

```powershell
git clone https://github.com/ukcreations/PC_circle_to_search.git
cd PC_circle_to_search
```

### Option B — Download ZIP (no Git needed)

1. Click **Code → Download ZIP** on this GitHub page.
2. Extract the folder anywhere on your PC.
3. Open PowerShell inside the extracted folder.

### Install Dependencies (one time)

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
```

### Run

Double-click **`run.bat`**, or run:

```powershell
.\.venv\Scripts\python.exe main.py
```

Look for the glowing ring icon in your Windows system tray (click `^` near the clock if hidden).

> **No API key required** for **Copy Text (offline OCR)**, **Search Text**, **Google Lens**, **Copy Img**, or **Save**.

---

## Controls & Usage

| Action | Control |
| --- | --- |
| Open Circle to Search | `Ctrl + Shift + Space` (or click the tray icon) |
| Rectangle crop (default) | Click & drag |
| Switch to freehand Circle mode | Hold `Shift` while dragging |
| Switch between `Copy Text` & `Lens` | Click the sliding toggle pill (or arrow keys) |
| Pin / unpin popup above other apps | Click **`⌖`** in the popup header |
| Move result sheet | Drag the top header bar |
| Cancel overlay / close sheet | `Esc` (or right-click on overlay) |

### What happens after you crop?
1. The popup opens on **`Copy Text`** and immediately copies the extracted text (preserving indentation & line breaks) to your clipboard. Use **`Copy Again`**, **`Search Text`**, **`Copy Img`**, or **`Save`** as needed.
2. Click **`Lens`** when you want visual/AI lookup — it smoothly slides over, automatically runs AI analysis (if a key is configured), and gives you **Open in Google Lens** (press `Ctrl + V` in the browser), quick chips, and a follow-up **Ask** bar.
3. Click any other app or tab to send the popup naturally behind it.

---

## Enable AI Answers on the `Lens` Tab (Optional)

Each user adds **their own API key** locally (keys are never stored in the repo or shared between PCs):

1. Get a free Gemini API key at **https://aistudio.google.com/apikey** *(requires a Google account)*.
2. Right-click the glowing ring icon in your system tray → **Settings…** *(or click **⚙** in the popup)*.
3. Choose an **AI provider**:
   - **Gemini** — Paste your key (or set the `GEMINI_API_KEY` environment variable). Defaults to **`gemini-flash-lite-latest`** with **Google Search grounding off** for fast, reliable free-tier responses. *(If you turn grounding on with a free-tier key that hits `429`, the app automatically retries without grounding.)*
   - **OpenAI Vision** — Paste your key (or set `OPENAI_API_KEY`).
   - **Custom / Ollama** — Set **Base URL** (e.g., `http://localhost:11434/v1`) and pick a vision model (e.g., `llava`).
4. Click **Save Settings**.

Your configuration is stored locally at:

```text
%APPDATA%\CircleToSearch\config.json
```

---

## Packaging as a Standalone `.exe` (Optional)

To share the app with users who don’t have Python installed, bundle it with PyInstaller and upload `dist\CircleToSearch.exe` under **GitHub Releases**:

```powershell
.\.venv\Scripts\pip install pyinstaller
.\.venv\Scripts\pyinstaller --noconsole --onefile --name "CircleToSearch" `
  --add-data "assets;assets" `
  --add-data "win_ocr.ps1;." `
  --collect-all rapidocr_onnxruntime `
  main.py
```

---

## Project Structure

```text
PC_circle_to_search/
├── main.py              # Entry point, single-instance lock, tray & hotkey controller
├── overlay.py           # Full-screen rectangle / Shift-circle glowing overlay
├── capture.py           # Multi-monitor, DPI-aware capture and cropping (mss + Pillow)
├── glass.py             # Native Windows Acrylic frosted glass & DWM rounded corners
├── ocr.py               # Offline RapidOCR (PP-OCRv4) + WinRT OCR fallback & layout builder
├── win_ocr.ps1          # Built-in Windows WinRT OCR helper (streams PNG over stdin)
├── ai_client.py         # REST client for Gemini, OpenAI, and custom/Ollama endpoints
├── result_panel.py      # Frosted black popup with sliding Copy Text | Lens tabs & AI chat
├── settings_dialog.py   # Frosted black Settings dialog + Windows startup toggle
├── tray.py              # Custom-painted system tray icon and menu
├── hotkey.py            # Native Windows RegisterHotKey wrapper via ctypes
├── config.py            # Persistent JSON settings management
├── assets/
│   └── check.png        # Custom crisp checkbox checkmark for Settings
├── run.bat              # One-click Windows launcher
├── launch_silent.vbs    # Zero-console background launcher
├── requirements.txt     # Python dependencies
└── tests/
    └── test_core.py     # Unit tests (config, hotkeys, DPI crop, OCR, AI fallback)
```

---

## Running Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

---

## Troubleshooting

- **Hotkey already in use:** If `Ctrl + Shift + Space` is claimed by another app, the app automatically tries `Alt + Shift + S`, `Ctrl + Alt + C`, or `Ctrl + Shift + X` and notifies you. You can set any custom shortcut in **Settings…**.
- **Not seeing frosted glass blur:** Make sure Windows **Settings → Personalization → Colors → Transparency effects** is turned **On**.
- **Gemini quota (`429`) or timeout:** Keep **Model** set to `gemini-flash-lite-latest` and leave **Enable Google Search grounding** unchecked on free-tier keys. You can monitor usage at https://aistudio.google.com/rate-limit.
- **First offline OCR feels slightly slower:** RapidOCR loads its ONNX models into memory once on the first capture; subsequent copies are much faster.
- **Tiny monospace code OCR quirks:** Zooming in slightly before cropping or switching to the **`Lens`** tab with a Gemini key gives near-verbatim transcription.
- **App didn’t pick up an update:** Right-click the tray icon → **Quit**, then relaunch **`run.bat`**.

---

## Privacy

- All OCR runs **100% locally** on your machine.
- Clicking **Open in Google Lens** only copies the cropped image to your clipboard and opens Lens in your default browser — nothing is uploaded automatically.
- AI requests go directly from your PC to the provider you configure using your own API key (or local Ollama server).
- Local configs (`config.json`, `.env`) are excluded by `.gitignore`.
