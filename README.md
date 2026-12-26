# Circle to Search for Windows

Bring Android’s **Circle to Search** workflow to your Windows laptop or PC. Press a global hotkey anywhere on your desktop, circle (or box-select) anything on screen, and get instant **offline OCR with preserved indentation**, **Google Lens**, **web search**, **image copy/save**, and **AI visual answers**.

---

## Features

- **System-wide global hotkey** — Press `Ctrl + Shift + Space` (customizable) over browsers, PDFs, videos, games, code editors, or desktop apps. Uses native Windows `RegisterHotKey` (no admin privileges required).
- **Glowing freehand overlay** — Android-style animated prismatic halo and sparkles as you circle anything on screen. Hold **`Shift`** to switch to rounded box drag. Right-click or press **`Esc`** to cancel.
- **Multi-monitor & DPI aware** — Accurately crops on 125% / 150% / 200% Windows display scaling and multi-screen setups.
- **Accurate offline OCR with indentation** — Powered by **RapidOCR (`PP-OCRv4`)** with layout reconstruction that preserves line breaks, leading code indentation, blank lines, and column spacing (works great on dark-mode syntax-highlighted code). Automatically falls back to built-in Windows 10/11 WinRT OCR if RapidOCR is unavailable.
- **Private Google Lens integration** — Copies the cropped selection to your clipboard and opens `https://lens.google.com/` so you paste it yourself. Screenshots are **never** uploaded to third-party file hosts.
- **AI Vision sheet & follow-up Q&A** — Built-in quick chips (`Identify`, `Explain`, `Translate`, `Summarize`) plus multi-turn chat about the selected region. Supports:
  - **Gemini** (with optional Google Search grounding & clickable source links)
  - **OpenAI Vision**
  - **Custom / Ollama** (any OpenAI-compatible endpoint)
- **Zero-clutter system tray app** — Runs quietly in the background with optional silent launch on Windows startup.

---

## How It Works

```mermaid
flowchart LR
    A["Global Hotkey\n(Ctrl+Shift+Space)"] --> B["Frozen Multi-Monitor\nOverlay"]
    B --> C["Circle / Shift+Box\nCrop (DPI-aware)"]
    C --> D["Floating Result Sheet"]
    D --> E["Google Lens\n(Clipboard + Browser)"]
    D --> F["Offline OCR\n(RapidOCR + WinRT Fallback)"]
    D --> G["AI Vision Q&A\n(Gemini / OpenAI / Ollama)"]
```

---

## Requirements

- **Windows 10 or Windows 11**
- **Python 3.10+** (tested on Python 3.12)

Dependencies (installed via `requirements.txt`):
- `PySide6` — overlay, tray icon, floating result sheet, and settings UI
- `mss` — fast multi-monitor screen capture
- `Pillow` — image cropping, padding, and format conversion
- `rapidocr-onnxruntime` & `numpy` — accurate offline OCR

---

## Quick Start

### 1. Clone & Install

```powershell
git clone https://github.com/ukcreations/PC_circle_to_search.git
cd PC_circle_to_search
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
```

### 2. Run

Double-click **`run.bat`**, or launch directly:

```powershell
.\.venv\Scripts\python.exe main.py
```

Look for the glowing ring icon in your Windows system tray.

> **No API key required** for **Google Lens**, **Copy Text (offline OCR)**, **Search**, **Save PNG**, or **Copy Img**.

---

## Controls

| Action | Control |
| --- | --- |
| Open Circle to Search | `Ctrl + Shift + Space` (or click the tray icon) |
| Circle anything | Click & drag |
| Switch to Box mode | Hold `Shift` while dragging |
| Cancel overlay / close sheet | `Esc` (or right-click on overlay) |
| Move result sheet | Drag the top header bar |

---

## Enable AI Visual Answers (Optional)

1. Right-click the glowing ring icon in your system tray → **Settings…**
2. Choose an **AI provider**:
   - **Gemini** — Paste your API key (or set the `GEMINI_API_KEY` environment variable). Toggle **Google Search grounding** for live web results with clickable source links.
   - **OpenAI Vision** — Paste your API key (or set `OPENAI_API_KEY`).
   - **Custom / Ollama** — Point **Base URL** to your local server (e.g., `http://localhost:11434/v1`) and pick a vision model (e.g., `llava`).
3. Click **Save Settings**.

Your configuration is stored locally at:

```text
%APPDATA%\CircleToSearch\config.json
```

---

## Project Structure

```text
PC_circle_to_search/
├── main.py              # Entry point, single-instance lock, tray & hotkey controller
├── overlay.py           # Full-screen glowing circle/lasso & Shift-box overlay
├── capture.py           # Multi-monitor, DPI-aware capture and cropping (mss + Pillow)
├── ocr.py               # Offline RapidOCR (PP-OCRv4) + WinRT OCR fallback & layout builder
├── win_ocr.ps1          # Built-in Windows WinRT OCR helper (streams PNG over stdin)
├── ai_client.py         # REST client for Gemini, OpenAI, and custom/Ollama endpoints
├── result_panel.py      # Draggable floating result sheet with OCR, Lens & AI chat
├── settings_dialog.py   # Settings dialog + Windows startup toggle
├── tray.py              # Custom-painted system tray icon and menu
├── hotkey.py            # Native Windows RegisterHotKey wrapper via ctypes
├── config.py            # Persistent JSON settings management
├── run.bat              # One-click Windows launcher
├── launch_silent.vbs    # Zero-console background launcher
├── requirements.txt     # Python dependencies
└── tests/
    └── test_core.py     # Unit tests (config, hotkeys, DPI crop, OCR, response parsing)
```

---

## Running Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

---

## Packaging as a Standalone `.exe` (Optional)

```powershell
.\.venv\Scripts\pip install pyinstaller
.\.venv\Scripts\pyinstaller --noconsole --onefile --name "CircleToSearch" main.py
```

---

## Troubleshooting

- **Hotkey already in use:** If `Ctrl + Shift + Space` is claimed by another app, Circle to Search automatically tries fallback shortcuts (`Alt + Shift + S`, `Ctrl + Alt + C`, `Ctrl + Shift + X`) and notifies you. You can set any custom shortcut in **Settings…**.
- **First offline OCR feels slower:** RapidOCR loads its ONNX models once into memory on the first **Copy Text** click; subsequent captures run much faster.
- **Tiny monospace code OCR quirks:** For very small screenshots with low contrast, zooming slightly before circling or enabling a Gemini API key in **Settings…** gives near-perfect verbatim transcription.
- **App didn’t pick up an update:** Right-click the tray icon → **Quit**, then relaunch `run.bat`.

---

## Privacy

- All OCR runs **100% locally** on your machine.
- Clicking **Google Lens** only copies the cropped image to your clipboard and opens Lens in your default browser — nothing is uploaded anywhere automatically.
- AI requests are sent directly from your PC to the provider you configure using your own API key (or local Ollama server).
