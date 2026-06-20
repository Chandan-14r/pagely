"""
main.py — Pagely FastAPI application.

Routes:
  GET  /api/health    — liveness probe / health check
  POST /api/generate  — parse document + fit layout + stream back PDF

The API accepts either a file upload (PDF, DOCX, TXT, MD, or any source code
file) or raw pasted text via a multipart/form-data body, together with layout
parameters. On success it streams back a PDF with metadata in response headers.
On failure it returns a 422 JSON body with a machine-readable error_type.
"""

import io
import json
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from fixer import maybe_fix_blocks
from layout import FitError, ParseError, fit_and_render
from models import Block, BlockType, PageSize
from parser import parse_docx, parse_pdf, parse_text

# ─────────────────────────────────────────────────────────────────────────────
app = FastAPI(
    title       = "Pagely API",
    version     = "1.0.0",
    description = "Document-to-PDF reformatter with intelligent layout fitting.",
)

# ─── CORS ─────────────────────────────────────────────────────────────────────
# Must be registered BEFORE any route definitions so preflight OPTIONS requests
# are handled correctly.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",   # Next.js dev server (default port)
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Actual-Pages", "X-Warnings", "Content-Disposition", "X-Original-Blocks", "X-Final-Blocks", "X-Original-Lines", "X-Final-Lines", "X-Extraction-Summary"],
)


# ─── Global exception handlers ────────────────────────────────────────────────

@app.exception_handler(FitError)
async def fit_error_handler(request: Request, exc: FitError) -> JSONResponse:
    """
    Convert a FitError into a structured 422 response.

    The frontend uses min_pages to offer a one-click "Retry with N pages" button.
    """
    return JSONResponse(
        status_code=422,
        content={
            "error":      str(exc),
            "error_type": "FitError",
            "min_pages":  exc.min_pages,
        },
    )


@app.exception_handler(ParseError)
async def parse_error_handler(request: Request, exc: ParseError) -> JSONResponse:
    """Convert a ParseError into a structured 422 response."""
    return JSONResponse(
        status_code=422,
        content={
            "error":      str(exc),
            "error_type": "ParseError",
            "min_pages":  None,
        },
    )


# ─── Routes ───────────────────────────────────────────────────────────────────

@app.get("/api/health", summary="Health check")
async def health() -> dict:
    """Liveness probe — returns 200 OK when the service is running."""
    import os
    return {
        "status": "ok",
        "service": "pagely",
        "gemini_available": bool(os.getenv("GEMINI_API_KEY")),
    }



@app.post(
    "/api/generate",
    summary="Parse document and generate fitted PDF",
    responses={
        200: {"description": "application/pdf stream with X-Actual-Pages and X-Warnings headers"},
        400: {"description": "Bad request (missing input, out-of-range params)"},
        422: {"description": "FitError or ParseError — see error_type in body"},
    },
)
async def generate(
    file:              Optional[UploadFile] = File(default=None,   description="Uploaded document (PDF/DOCX/TXT/MD/code)"),
    text:              Optional[str]        = Form(default=None,   description="Pasted text or Markdown"),
    target_pages:      int                  = Form(...,            description="Desired page count (1–20)"),
    columns:           int                  = Form(default=2,      description="Number of columns per page (0–4, 0 = Auto)"),
    fix_errors:        bool                 = Form(default=False,  description="Apply AI error fixing (requires GEMINI_API_KEY)"),
    page_size:         PageSize             = Form(default=PageSize.A4, description="Output page size"),
    preset:            Optional[str]        = Form(default=None,   description="Layout preset (exam_cram, readable, or none)"),
    group_sections:    bool                 = Form(default=False,  description="Group prose blocks before code blocks"),
    code_style:        str                  = Form(default="none", description="Code formatting style (compact, expanded, or none)"),
    extract_code_only: bool                 = Form(default=False,  description="Filter document blocks to only include code blocks"),
) -> StreamingResponse:
    """
    Parse the input document, run the fitting algorithm, and return a PDF.

    Accepts **either** a file upload OR pasted text, not both.
    Supported file types: .pdf, .docx, .txt, .md, .py, .js, .ts, .java, .cpp, .c, .rs
    (and any other UTF-8 text format, which will be parsed as plain text).

    **Response headers on success:**
    - `X-Actual-Pages` — integer page count of the rendered PDF
    - `X-Warnings` — JSON-encoded list of human-readable advisory strings
    - `Content-Disposition` — inline filename hint

    **Error response body (422):**
    ```json
    { "error": "...", "error_type": "FitError|ParseError", "min_pages": null|int }
    ```
    """
    # ── Parameter validation ───────────────────────────────────────────────────
    if not 1 <= target_pages <= 20:
        raise HTTPException(
            status_code=400,
            detail="target_pages must be between 1 and 20."
        )
    if not 0 <= columns <= 4:
        raise HTTPException(
            status_code=400,
            detail="columns must be between 0 and 4 (0 = Auto)."
        )

    # ── Parse document ─────────────────────────────────────────────────────────
    blocks = []

    if file and file.filename:
        content = await file.read()
        fname   = file.filename.lower()

        try:
            if fname.endswith(".pdf"):
                blocks = parse_pdf(content)
            elif fname.endswith(".docx"):
                blocks = parse_docx(content)
            else:
                # Classify code files explicitly by extension, including assembly (.asm, .s)
                is_code_file = fname.endswith((
                    ".py", ".js", ".ts", ".jsx", ".tsx",
                    ".java", ".cpp", ".c", ".h", ".rs",
                    ".go", ".rb", ".php", ".sh", ".yaml", ".yml", ".toml", ".json",
                    ".asm", ".s"
                ))
                blocks = parse_text(
                    content.decode("utf-8", errors="replace"),
                    is_code=is_code_file
                )
        except ParseError:
            raise  # re-raise so the global handler catches it
        except Exception as e:
            # Wrap unexpected parse exceptions in a ParseError for uniform handling
            raise ParseError(f"Failed to parse '{file.filename}': {e}") from e

    elif text and text.strip():
        blocks = parse_text(text)

    else:
        raise HTTPException(
            status_code=400,
            detail="Provide either a file upload or pasted text."
        )

    if not blocks:
        raise ParseError(
            "No readable content found in the document. Is the file empty or image-based?"
        )

    # ── PDF scanned warning detection ──────────────────────────────────────────
    api_warnings = []
    if file and file.filename and file.filename.lower().endswith(".pdf"):
        from parser import analyze_pdf_pages
        try:
            scan_stats = analyze_pdf_pages(content)
            if scan_stats["text_pages"] == 0:
                api_warnings.append("This PDF appears to be entirely scanned images. Code extraction will not work without OCR.")
            elif scan_stats["image_only_pages"] > 0:
                api_warnings.append("Some pages appear to be scans; code from those pages may be missing.")
        except Exception:
            pass

    # ── Line-level classification & coordinate stitching pipeline ──────────────
    from parser import refine_and_stitch_blocks
    blocks = refine_and_stitch_blocks(blocks)

    # Calculate original stats
    orig_blocks_count = len(blocks)
    orig_lines_count = sum(len(b.content.split('\n')) for b in blocks)

    # ── Optional Extract Code Only ─────────────────────────────────────────────
    dropped_prose = 0
    dropped_headings = 0
    if extract_code_only:
        dropped_prose = sum(1 for b in blocks if b.type != BlockType.CODE and b.type != BlockType.HEADING)
        dropped_headings = sum(1 for b in blocks if b.type == BlockType.HEADING)
        
        blocks = [b for b in blocks if b.type == BlockType.CODE]
        
        if not blocks:
            raise ParseError(
                "No code blocks detected with current heuristics. Try disabling 'Extract Code Only' or check if the PDF is scanned."
            )

    # ── Optional AI fix step (stub — see fixer.py) ────────────────────────────
    if fix_errors:
        blocks = await maybe_fix_blocks(blocks)

    # ── Optional Section Grouping ──────────────────────────────────────────────
    if group_sections:
        prose_blocks = [b for b in blocks if b.type != BlockType.CODE]
        code_blocks = [b for b in blocks if b.type == BlockType.CODE]
        new_blocks = []
        if prose_blocks:
            new_blocks.append(Block(type=BlockType.HEADING, level=1, content="Notes"))
            new_blocks.extend(prose_blocks)
        if code_blocks:
            if prose_blocks:
                new_blocks.append(Block(type=BlockType.HR, content=""))
            new_blocks.append(Block(type=BlockType.HEADING, level=1, content="Code Listings"))
            new_blocks.extend(code_blocks)
        blocks = new_blocks

    # ── Optional Code Formatting ──────────────────────────────────────────────
    if code_style in {"compact", "expanded"}:
        from formatter import format_code
        for block in blocks:
            if block.type == BlockType.CODE:
                block.content = format_code(block.content, code_style, block.language)

    # Calculate final stats
    final_blocks_count = len(blocks)
    final_lines_count = sum(len(b.content.split('\n')) for b in blocks)

    # Calculate extraction summary stats
    summary_data = {
        "code_blocks": sum(1 for b in blocks if b.type == BlockType.CODE),
        "languages": list(set(b.language for b in blocks if b.type == BlockType.CODE and b.language)),
        "lines": sum(len(b.content.split('\n')) for b in blocks if b.type == BlockType.CODE),
        "dropped_prose": dropped_prose,
        "dropped_headings": dropped_headings,
    }

    # ── Fit layout and render PDF ──────────────────────────────────────────────
    pdf_bytes, actual_pages, pdf_warnings = fit_and_render(
        blocks       = blocks,
        target_pages = target_pages,
        n_cols       = columns,
        page_size    = page_size,
        preset       = preset,
    )

    combined_warnings = api_warnings + pdf_warnings

    # ── Stream PDF back to client ──────────────────────────────────────────────
    headers = {
        "Content-Disposition": 'inline; filename="pagely_output.pdf"',
        "X-Actual-Pages":      str(actual_pages),
        "X-Warnings":          json.dumps(combined_warnings),
        "X-Original-Blocks":   str(orig_blocks_count),
        "X-Final-Blocks":      str(final_blocks_count),
        "X-Original-Lines":    str(orig_lines_count),
        "X-Final-Lines":       str(final_lines_count),
        "X-Extraction-Summary": json.dumps(summary_data),
    }

    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type = "application/pdf",
        headers    = headers,
    )
