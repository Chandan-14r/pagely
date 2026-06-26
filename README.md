# Pagely

> Turn documents and source code into dense, print-ready PDFs with intelligent multi-column layout fitting.

Pagely helps you make compact reference sheets, code handouts, study notes, and lecture guides without manually fighting page breaks, font sizes, or column layouts. Paste text or upload a document, choose a page target, and download a neatly fitted PDF.

![Pagely working demo](screenshots/pagely-working-demo.png)

*A verified local run: a two-column A4 PDF generated at the requested one-page target, with extracted code statistics and the parsed document structure visible alongside the preview.*

## What Pagely does

- **Fits content to a page target.** A layout search balances font size and spacing to fit the requested number of pages.
- **Creates printable multi-column layouts.** Choose one, two, or three columns in the app, plus A4 or Letter paper.
- **Understands document structure.** Pagely separates headings, prose, lists, and code; it keeps related blocks together to avoid awkward splits.
- **Extracts and labels code.** It can detect code blocks, split brace-delimited declarations, infer useful labels, and create code-only output.
- **Normalizes brace style safely.** Compact (K&R) and expanded (Allman) formatting are available for supported C-family languages, with safeguards to preserve invalid or unsupported code.
- **Handles common study inputs.** Upload PDF, DOCX, plain text, Markdown, or source-code files—or paste content directly.
- **Shows useful feedback.** The UI reports target versus actual pages, parsing statistics, extraction summaries, warnings, and a downloadable PDF.

## Quick start

### Requirements

- Python 3.10+
- Node.js 18+

### 1. Start the API

```bash
cd backend
python -m venv .venv

# Windows PowerShell
.\.venv\Scripts\Activate.ps1

# macOS / Linux
# source .venv/bin/activate

python -m pip install -r requirements.txt
python -m uvicorn main:app --reload --port 8000
```

The API is then available at `http://localhost:8000`; interactive API documentation is at `http://localhost:8000/docs`.

### 2. Start the web app

Open a second terminal:

```bash
cd frontend
npm ci
npm run dev
```

Open [http://localhost:3000](http://localhost:3000), add a file or pasted text, choose your layout, and select **Generate PDF**.

## Supported input

| Input | Notes |
| --- | --- |
| PDF | Best with digital-text PDFs. Scanned pages are detected and surfaced as a warning; OCR is not included. |
| DOCX | Extracts document text and structure for re-layout. |
| TXT / Markdown | Paste directly or upload a file. |
| Source code | Includes Python, JavaScript, TypeScript, Java, C/C++, Rust, Go, Ruby, PHP, shell, YAML, TOML, JSON, and assembly. Other UTF-8 text files are treated as plain text. |

The browser upload UI accepts files up to 20 MB.

## Layout controls

| Control | Options | Purpose |
| --- | --- | --- |
| Target page count | 1–20 | Fits the output to a practical page limit. |
| Columns | 1, 2, or 3 | Controls information density and reading flow. |
| Page size | A4 or Letter | Matches the intended print paper. |
| Presets | Exam Cram, Readable, Custom | Quickly applies a dense or easy-to-read layout. |
| Group prose and code | On / off | Places notes before code listings when enabled. |
| Extract code only | On / off | Removes prose and renders detected code blocks only. |
| Brace style | Original, Compact (K&R), Expanded (Allman) | Applies safe C-family brace formatting when possible. |

## API

`POST /api/generate` accepts `multipart/form-data` with either `file` or `text`, plus layout parameters. A successful response streams an `application/pdf` body.

```bash
curl -X POST http://localhost:8000/api/generate \
  -F "text=# Pagely\n\nCompact study notes." \
  -F "target_pages=1" \
  -F "columns=2" \
  -F "page_size=A4" \
  --output pagely.pdf
```

Useful response headers include:

- `X-Actual-Pages` — pages rendered in the generated PDF.
- `X-Warnings` — JSON-encoded advisory messages.
- `X-Original-Blocks`, `X-Final-Blocks`, `X-Original-Lines`, and `X-Final-Lines` — processing statistics.
- `X-Extraction-Summary` — code extraction metadata when code-only output is used.

`GET /api/health` reports service status and whether AI correction is configured.

## Optional AI correction

Set `GEMINI_API_KEY` in the API process environment to enable **Fix Errors (AI)** in the app. When this option is enabled, Pagely sends the applicable content to the configured Gemini service for correction before PDF generation. Keep it disabled for material you do not want to share with that service.

## Architecture

| Area | Tools | Responsibility |
| --- | --- | --- |
| Frontend | Next.js, React, TypeScript | Upload/paste workflow, layout controls, status feedback, and PDF preview/download. |
| Backend | FastAPI, Python | Parsing, semantic block classification, fitting, code extraction, and API responses. |
| PDF engine | ReportLab | Multi-column PDF rendering and printable layout. |
| Document parsers | PyMuPDF, python-docx | PDF and DOCX text extraction. |

## Development checks

```bash
# Backend
cd backend
python -m pytest tests -q

# Frontend
cd frontend
npm run build
```

## Example output

These generated pages show the compact print layout Pagely produces:

| Page 1 | Page 2 |
| --- | --- |
| ![Generated print layout, page 1](screenshots/api_output_page1.png) | ![Generated print layout, page 2](screenshots/api_output_page2.png) |

## Notes

- Pagely is currently optimized for local development and local API URLs (`localhost:3000` and `localhost:8000`).
- The project does not currently declare a license. Add one before reusing or distributing the code under specific terms.
