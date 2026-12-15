# FSSAI LabelGuard startup guide

This guide starts the project on Windows. Follow it in order. You need two PowerShell windows: one for Ollama, and one for the website.

The project folder is:

```text
C:\files\Desktop\FSSAI_LabelGuard
```

Open the site only on this computer:

```text
http://127.0.0.1:8000
```

A phone browser cannot open that address.

## Before you start

These pieces are already on this PC:

| Piece | Where it is |
| --- | --- |
| Python 3.12.4 | `C:\Users\podda\AppData\Local\Programs\Python\Python312` |
| Project virtual environment | `C:\files\Desktop\FSSAI_LabelGuard\.venv` |
| Ollama app | `C:\Users\podda\AppData\Local\Programs\Ollama` |
| Vision model | `qwen2.5vl:3b-q4_K_M` (already downloaded) |
| Review model | `qwen2.5:7b` (already downloaded) |
| Regulatory store | `data\provisions\store.json` |

You do not need an API key. You do not need to download the two models again.

## 1. Open PowerShell in the project folder

1. Open **PowerShell** (not Command Prompt).
2. Go to the project folder:

```powershell
cd C:\files\Desktop\FSSAI_LabelGuard
```

If the prompt starts with `(base)`, that is the Conda base environment. Do not use that Python for this project. The next step switches you to the project virtual environment. After it works, the prompt looks like `(.venv)`.

## 2. Activate the virtual environment

The virtual environment is the `.venv` folder in the project root. It was created with Python **3.12.4**.

Run this in the project folder:

```powershell
.\.venv\Scripts\Activate.ps1
```

The prompt should change to:

```text
(.venv) PS C:\files\Desktop\FSSAI_LabelGuard>
```

Leave this window open. You will start the website here in step 4.

### If activation is blocked

PowerShell may refuse to run scripts. Run this once in that window, then run the activate command again:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

`Process` applies only to this window. It does not change the setting for the whole PC.

### If you skip activation

`python -m labelguard serve --port 8000` fails with:

```text
ModuleNotFoundError: No module named 'pypdfium2'
```

That happens when the `(base)` Conda Python runs the project. Activate `.venv`, then run the command again.

## 3. Start Ollama

Ollama is a separate program. The website checks it on every page load by calling:

```text
GET http://127.0.0.1:11434/api/tags
```

If that call fails, the page says **Ollama is not running**.

Open a **second** PowerShell window. Run:

```powershell
ollama serve
```

Leave that window open. Closing it stops Ollama. Do not type other commands in that window while it is serving.

### If `ollama` is not recognized

The command is not on PATH. Use either of these instead.

**Start menu:** open **Ollama** and leave the tray app running.

**Full path** in PowerShell:

```powershell
& "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe" serve
```

The installed app file is:

```text
C:\Users\podda\AppData\Local\Programs\Ollama\ollama app.exe
```

You can also start that app without a terminal:

```powershell
Start-Process "$env:LOCALAPPDATA\Programs\Ollama\ollama app.exe"
```

### Models

Both models used by this project are already downloaded:

- `qwen2.5vl:3b-q4_K_M` reads label images.
- `qwen2.5:7b` drafts the review.

You do not need `ollama pull` unless a later check says a model is missing.

### Check that Ollama answers

In the website window (the one with `(.venv)`), run:

```powershell
& "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe" list
```

A model list means the server is up. You can also open `http://127.0.0.1:11434/api/tags` in the browser. A JSON page means the same thing.

If `ollama serve` says the address is already in use, Ollama is already running. Leave it running and go to the next step.

## 4. Start the website

Go back to the PowerShell window whose prompt shows `(.venv)`. Confirm you are still in the project folder, then run:

```powershell
python -m labelguard serve --port 8000
```

Wait until the log says:

```text
Uvicorn running on http://127.0.0.1:8000
```

Leave this window open too. Closing it stops the website.

There is no separate `python -m labelguard.web.app` command. `serve` is the project entry point. It starts Uvicorn on `127.0.0.1` port **8000**.

### If port 8000 is already in use

Another LabelGuard window is already running. Use that one, or stop it with Ctrl+C and start `serve` again. You can also pick another port:

```powershell
python -m labelguard serve --port 8001
```

Then open `http://127.0.0.1:8001` instead.

## 5. Open the page

In a browser on this PC, open:

```text
http://127.0.0.1:8000
```

The status line should mention the local store, Tesseract, and a local model name. It should not say **Ollama is not running**.

### If you started Ollama after the page was already open

Refresh the browser page. Do not restart the website. The page checks Ollama again on each load.

Restart the website only when you change project code, or when the `serve` window was closed. `serve` does not reload code by itself.

## Daily startup, short version

When the machine is already set up, do only this:

1. PowerShell: `cd C:\files\Desktop\FSSAI_LabelGuard`
2. Same window: `.\.venv\Scripts\Activate.ps1`
3. Second window: `ollama serve` (or open the Ollama app from the Start menu)
4. First window: `python -m labelguard serve --port 8000`
5. Browser: `http://127.0.0.1:8000`

Keep both windows open while you review labels.

## First-time setup

Skip this section on this PC. The virtual environment, packages, models, and regulatory store are already present. Use it on a new computer, or if `.venv` or `data\provisions\store.json` is missing.

1. Install Python 3.12, Ollama, and Tesseract OCR. The usual Tesseract path is `C:\Program Files\Tesseract-OCR\tesseract.exe`.
2. Install the Ollama app, then pull the models once:

```powershell
ollama pull qwen2.5vl:3b-q4_K_M
ollama pull qwen2.5:7b
```

3. In the project folder, create and activate the virtual environment:

```powershell
cd C:\files\Desktop\FSSAI_LabelGuard
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install pypdfium2 pytesseract Pillow
```

4. Build the regulatory store once. This needs the local PDF library (default `C:\Users\podda\OneDrive\Documents\FSSAI_Regulatory_Library`):

```powershell
python -m labelguard ingest
```

5. Continue from [Start Ollama](#3-start-ollama) and [Start the website](#4-start-the-website).

If the store is missing, the website still opens, but it refuses to start a review until `python -m labelguard ingest` has been run.

## Common problems

| What you see | What to do |
| --- | --- |
| Prompt says `(base)` and serve crashes on `pypdfium2` | Run `.\.venv\Scripts\Activate.ps1`, then start the website again. |
| Page says **Ollama is not running** | Start `ollama serve` or the Start menu app. Refresh the browser. Do not restart the website. |
| `ollama` is not recognized | Use the Start menu app, or `& "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe" serve`. |
| `Activate.ps1` cannot be loaded | Run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`, then activate again. |
| Address already in use on port 8000 | A server is already running. Use that window, or stop it and start `serve` again. |
| Address already in use on port 11434 | Ollama is already running. Refresh the website. |
| Upload returns **Upload a PDF label.** | Choose a `.pdf` file. Other file types are rejected. |
| Upload returns **This file is not a readable PDF.** | The file is empty or damaged. Export the label as a real PDF and upload that file. |

## What each window is doing

| Window | Command | Stop it? |
| --- | --- | --- |
| Ollama | `ollama serve` or the tray app | Only when you are finished. Stopping it makes the page say Ollama is not running. |
| Website | `python -m labelguard serve --port 8000` | Only when you are finished. Ctrl+C stops the site. |
| Browser | `http://127.0.0.1:8000` | Refresh after Ollama starts. |
