# FSSAI LabelGuard

FSSAI LabelGuard is a local compliance review tool for food and nutraceutical product labels in India. It reads a label PDF, checks the extracted text against FSSAI rules, and writes an Excel workbook that lists deficiencies.

Reading, checking, and reporting all run on this computer. The stack does not call paid cloud APIs and does not require an API key. Label images stay on the machine.

The workbook is a set of observations for human review. It is not a legal opinion and it is not a certificate of compliance. Confirm every finding against the source document.

## What it does

1. Opens the label PDF and reads the page text.
2. Extracts the product name, nutrition table, licence, net quantity, dates, and other label facts with a box reader, Tesseract OCR, and the local vision model.
3. Suggests a product category. If confidence is low, the review waits until the category is confirmed.
4. Retrieves related provisions from the local store.
5. Runs deterministic checks, then asks the local review model to draft findings.
6. Writes an Excel workbook with Deficiency Review, Risk Guide, Executive Summary, and Extraction Summary. A Language flags sheet is added when grammar flags are present.

The current store contains **903 provisions**, ingested from:

- Food Safety and Standards (Labelling and Display) Regulations, 2020
- Food Safety and Standards (Advertising and Claims) Regulations, 2018
- Health Supplements, Nutraceuticals, Food for Special Dietary Use, Food for Special Medical Purpose, Functional Food and Novel Food Regulations, 2016
- Legal Metrology (Packaged Commodities) Rules, 2011
- Food Safety and Standards Act, 2006 (labelling sections)

## Technologies

| Role | Tool |
| --- | --- |
| Language | Python 3.12 |
| Web app | FastAPI and Uvicorn, default port **8000** |
| PDF inspection | pypdfium2 and PyMuPDF (page text, columns, and page images) |
| OCR | Tesseract (`eng`), with word boxes |
| Vision reading | Local Ollama model `qwen2.5vl:3b-q4_K_M` |
| Review drafting | Local Ollama model `qwen2.5:7b` |
| Excel | openpyxl |
| Tests | pytest |
| UI | `labelguard/web/static/index.html` |

Model names and roles are listed in [Models](#models).

## Models

Both models run on a local Ollama server. The client never selects a cloud model name. Defaults are set in `labelguard/config.py`.

| Setting | Model name | Role |
| --- | --- | --- |
| `VISION_MODEL` | `qwen2.5vl:3b-q4_K_M` | Local vision model. Reads page images and nutrition-table columns. |
| `REVIEW_MODEL` | `qwen2.5:7b` | Drafts review findings and grammar flags from extracted text. |

`qwen2.5vl:3b-q4_K_M` is the vision model used for label images. The 3B `q4_K_M` weights are about 3.2 GB and are the default so the model can stay on a 4 GB graphics card. The larger `qwen2.5vl:7b` tag is the same family at 7B (about 6 GB) and is not the configured default.

Pull both configured models before a review:

```powershell
ollama pull qwen2.5vl:3b-q4_K_M
ollama pull qwen2.5:7b
```

If a configured name is not installed, the client falls back to another local model and records a note. A vision fallback must advertise a vision capability. Turn vision off to skip `qwen2.5vl:3b-q4_K_M` and read the PDF text layer only. See [Configuration](#configuration).

## Prerequisites

Install these on the same Windows PC:

- **Python 3.12**
- **Ollama**, running at [http://127.0.0.1:11434](http://127.0.0.1:11434)
- **Tesseract OCR**, default path `C:\Program Files\Tesseract-OCR\tesseract.exe`
- The local regulatory PDF library. Default folder:

```text
C:\Users\podda\OneDrive\Documents\FSSAI_Regulatory_Library
```

The site binds to `127.0.0.1`. Open it in a browser on this computer. A phone browser cannot reach that address.

## Installation

From the project folder:

```powershell
cd C:\files\Desktop\FSSAI_LabelGuard
```

Install the pinned packages. The code also imports `pypdfium2`, `pytesseract`, and `Pillow`, which are not all listed in `requirements.txt`:

```powershell
python -m pip install -r requirements.txt
python -m pip install pypdfium2 pytesseract Pillow
```

Pull the models named in [Models](#models), then build the regulatory store once. Ingest reads the library PDFs and writes `data\provisions\store.json`:

```powershell
python -m labelguard ingest
```

If the store is missing, the website refuses to start a review and tells you to run `python -m labelguard ingest` first.

## Run the website

From the project folder:

```powershell
python -m labelguard serve --port 8000
```

Omitting `--port` still uses **8000**. The process keeps running until you stop it in the terminal.

Open this address on this computer:

```text
http://127.0.0.1:8000
```

On the page:

1. Choose a label PDF.
2. Leave category blank to let the tool suggest one, or pick a category yourself.
3. Leave **Use the local vision model** checked when page images should be read by `qwen2.5vl:3b-q4_K_M`. Clear it to read the PDF text layer only. The page image is not sent to the vision model.
4. Watch the status after upload. If the tool asks for a category, choose one and the review continues.
5. Download the Excel workbook when the job is done.

Health check:

```text
http://127.0.0.1:8000/api/health
```

The response reports Ollama, the resolved vision model, the resolved review model, Tesseract, and the provision count.

## Command-line review

Review one PDF without the website:

```powershell
python -m labelguard analyze C:\path\to\label.pdf
```

Pass a known category and an output path:

```powershell
python -m labelguard analyze C:\path\to\label.pdf --category health_supplement --out output\label_review.xlsx
```

Category values:

- `health_supplement`
- `nutraceutical`
- `food_for_special_dietary_use`
- `proprietary_food`
- `general_packaged_food`
- `other`

If the category is unclear, the command exits with code `2` and asks you to rerun with `--category`.

Write a read trace without an Excel workbook:

```powershell
python -m labelguard trace C:\path\to\label.pdf
```

## Tests

From the project root:

```powershell
python -m pytest
```

`pytest.ini` points at the `tests` folder and uses quiet output (`-q`). Run one file:

```powershell
python -m pytest tests\test_checks.py
```

The suite covers local checks, category detection, PDF reading, the vision toggle, review drafts, and Excel output. A full Ollama review is not required for every test.

## Project structure

```text
FSSAI_LabelGuard\
  labelguard\
    extraction\     PDF inspect, OCR, vision, combine, product-name hint
    analysis\       category, checks, grammar, citation, review draft
    knowledge\      regulatory ingest, store, provision retrieval
    llm\            local Ollama client
    report\         Excel workbook
    web\            FastAPI app and static page (port 8000)
    cli.py          ingest, analyze, serve, trace
    pipeline.py     extraction through workbook
    config.py       models, paths, Tesseract, disclaimer
  tests\            pytest suite
  data\
    provisions\     store.json (ingested rules)
    jobs\           website uploads and job files
  output\           CLI and sample workbooks
  requirements.txt
```

Website job files are stored under `data\jobs\<job-id>\`. `analyze` writes the workbook to `output\` unless you pass `--out`.

## Configuration

The tool talks only to local Ollama. Do not set an API key or a cloud token.

Optional `.env` in the project root. Missing keys keep the defaults.

```text
OLLAMA_HOST=http://127.0.0.1:11434
VISION_MODEL=qwen2.5vl:3b-q4_K_M
REVIEW_MODEL=qwen2.5:7b
OLLAMA_TIMEOUT=180
TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe
REGULATORY_LIBRARY=C:\Users\podda\OneDrive\Documents\FSSAI_Regulatory_Library
```

| Setting | Default | Meaning |
| --- | --- | --- |
| `OLLAMA_HOST` | `http://127.0.0.1:11434` | Local Ollama server |
| `VISION_MODEL` | `qwen2.5vl:3b-q4_K_M` | Vision model for label images |
| `REVIEW_MODEL` | `qwen2.5:7b` | Model that drafts findings |
| `OLLAMA_TIMEOUT` | `180` seconds | Wait for one model call |
| `TESSERACT_CMD` | Windows default path, otherwise `tesseract` | OCR binary |
| `REGULATORY_LIBRARY` | OneDrive library path above | Source PDFs for ingest |

The vision toggle has two controls:

- The **Use the local vision model** checkbox on the website. The page remembers the choice. Upload sends `use_vision=true` or `use_vision=false`.
- The pipeline argument `use_vision`. When it is false, `qwen2.5vl:3b-q4_K_M` is not called. The box reader and the Tesseract or PDF text layer still run.

The tool asks for category confirmation when detector confidence is below **0.6**.

## Caveats

- **PDF only.** JPG, PNG, Word, or any other extension returns **HTTP 400** with `Upload a PDF label.` The review does not start.
- **Unreadable PDF.** A stub that is only `%PDF`, a file under 8 bytes, or a document that cannot be opened returns **HTTP 400** before review: `This file is not a readable PDF. Export the label as a PDF and upload that file again.`
- **Restart to load new code.** `serve` runs with reload off. Saving a file does not update the running process. Stop it, then start `python -m labelguard serve --port 8000` again.
- **Port 8000 already in use.** Stop the old process, or pass `--port` and open that port in the browser.
- **The report lists deficiencies.** It does not list passed checks. An empty list does not prove the label complies with the law.
- **Later amendments** that are not in this store are not checked automatically. Match each citation to the source PDF.
- A phone browser cannot open `127.0.0.1:8000`. That address is local to this PC.

## Disclaimer

The workbook and the page include this notice:

> These observations are potential deficiencies for human review. They are not a legal opinion and they are not a certificate of compliance. An empty list does not prove that the label complies with the law. Confirm every citation against the source document, including later amendments that were not part of this review.
