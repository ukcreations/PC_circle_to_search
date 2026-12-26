# Circle to Search for Windows

A lightweight, native Windows **Circle to Search** desktop app built with Python + PySide6.

## Features
- **Global hotkey anywhere** (`Ctrl + Shift + Space` by default, customizable in Settings) — works over browsers, PDFs, videos, games, and desktop apps.
- **Android-style glowing overlay** — draw a freehand circle/lasso with animated prismatic glow & sparkles, or **hold `Shift` to drag a rounded box**. Right-click or press `Esc` to cancel.
- **Multi-monitor & DPI aware** — accurately crops on 125% / 150% / 200% Windows scaling.
- **Instant Floating Result Sheet**:
  - **Google Lens** (copies image to clipboard and opens `lens.google.com` privately — no third-party file uploads)
  - **Copy Text (Offline OCR)** using **RapidOCR (`PP-OCRv4`)** with exact line & indentation reconstruction (with built-in Windows 10/11 OCR fallback) — zero API key required
  - **Search Text** directly on Google
  - **Save PNG** & **Copy Img**
  - **AI Vision Popup + Follow-up Q&A** with quick chips (`Identify`, `Explain`, `Translate`, `Summarize`)
    - Supports **Gemini** (with optional Google Search grounding & clickable source links), **OpenAI Vision**, or **Custom / Ollama** OpenAI-compatible endpoints.
- **System Tray App** with optional silent **Launch on Windows Startup**.

## Quick Start
```powershell
git clone https://github.com/ukcreations/PC_circle_to_search.git
cd PC_circle_to_search
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
```

Then double-click `run.bat` (or run inside PowerShell):

```powershell
.\.venv\Scripts\python.exe main.py
```

### Enable AI Answers (Optional)
1. Click the glowing ring icon in your Windows system tray → **Settings…**
2. Paste a **Gemini API key** (or set `GEMINI_API_KEY` in your environment), **OpenAI API key**, or local **Ollama** URL.
3. Click **Save Settings**.

> Everything except the AI popup (**Google Lens**, **offline Copy Text OCR**, **Search**, **Save PNG**, **Copy Image**) works out of the box with zero API keys.

## Controls
| Action | Control |
| --- | --- |
| Open Circle to Search | `Ctrl + Shift + Space` (or click tray icon) |
| Circle anything | Click & drag |
| Switch to Box drag | Hold `Shift` while dragging |
| Cancel overlay / close sheet | `Esc` (or right-click on overlay) |

## Optional: Package as a Standalone `.exe`
```powershell
.\.venv\Scripts\pip install pyinstaller
.\.venv\Scripts\pyinstaller --noconsole --onefile --name "CircleToSearch" main.py
```

## Run Tests
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
