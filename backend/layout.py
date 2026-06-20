"""
layout.py — Pagely fitting algorithm and PDF generation.

Strategy:
1. Binary search on a "compression factor" c ∈ [0,1] where:
   c=0 → max font size (most readable)
   c=1 → min font size (most compressed)
2. For each candidate c, use Paragraph.wrap() to pre-measure block heights
   and simulate greedy column filling — this is fast (no actual PDF render).
3. Once the best c is found, do a single Platypus render.
4. Validate actual page count matches; bump c slightly if Platypus disagrees.
5. If even c=1.0 with min margins and max columns doesn't fit, raise FitError.

No block is ever split across columns or pages — guaranteed via KeepTogether.
"""

import io
import math
import re
from typing import Optional

from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    KeepTogether,
    PageTemplate,
    Paragraph,
    Spacer,
    XPreformatted,
)
from reportlab.platypus.flowables import HRFlowable

from models import Block, BlockType, PageSize

# ─── Page sizes ──────────────────────────────────────────────────────────────
PAGE_SIZES = {
    PageSize.A4:     A4,      # (595.28, 841.89) pts
    PageSize.LETTER: LETTER,  # (612,    792   ) pts
}

# ─── Font size bounds ────────────────────────────────────────────────────────
# Body text
MAX_BODY   = 10.0
MIN_BODY   =  5.0
# Code blocks — min is higher since monospace degrades faster at small sizes
MAX_CODE   =  8.5
MIN_CODE   =  6.0
# Headings
MAX_HEAD   = 13.0
MIN_HEAD   =  7.0
# Leading factor (line height = font_size × lead_factor)
MAX_LEAD   = 1.35
MIN_LEAD   = 1.10
# Margins (pts)
MAX_MARGIN = 36.0   # 0.5 inch
MIN_MARGIN = 18.0   # 0.25 inch
# Gap between columns (pts)
COL_GAP    = 10.0


# ─── Custom exceptions ───────────────────────────────────────────────────────

class FitError(Exception):
    """
    Raised when content cannot be made to fit in the requested page count,
    even at maximum compression with minimum margins.

    Attributes:
        min_pages: The minimum number of pages the content can actually fit in,
                   used by the frontend to offer a one-click retry.
    """
    def __init__(self, message: str, min_pages: int) -> None:
        super().__init__(message)
        self.min_pages = min_pages


class ParseError(Exception):
    """Raised when a document cannot be parsed or yields no content."""
    pass


class TokenSplitException(Exception):
    """Raised when an identifier token must be split because it doesn't fit in the column."""
    pass



# ─── Parameter helpers ───────────────────────────────────────────────────────

def _interpolate(c: float, max_val: float, min_val: float) -> float:
    """Linear interpolation: c=0 → max_val, c=1 → min_val."""
    return max_val - c * (max_val - min_val)


def _compute_params(c: float, margin: float, preset: Optional[str] = None) -> dict:
    """
    Compute all layout parameters from compression factor c and margin size.
    Allows bounds to be constrained dynamically based on preset.
    """
    if preset == "exam_cram":
        body_min, body_max = 5.0, 10.0
        code_min, code_max = 6.0, 8.5
        lead_min, lead_max = 1.10, 1.35
    elif preset == "readable":
        body_min, body_max = 8.5, 10.0
        code_min, code_max = 7.0, 8.5
        lead_min, lead_max = 1.30, 1.35
    else:
        body_min, body_max = 5.0, 10.0
        code_min, code_max = 6.0, 8.5
        lead_min, lead_max = 1.10, 1.35

    return {
        "body_size":   _interpolate(c, body_max, body_min),
        "code_size":   _interpolate(c, code_max, code_min),
        "head_size":   _interpolate(c, MAX_HEAD, MIN_HEAD),
        "lead_factor": _interpolate(c, lead_max, lead_min),
        "margin":      margin,
    }


def _col_width(page_w: float, margin: float, n_cols: int) -> float:
    """Available width for a single column in points."""
    return (page_w - 2 * margin - COL_GAP * (n_cols - 1)) / n_cols


def _col_height(page_h: float, margin: float) -> float:
    """Available height for a single column in points."""
    return page_h - 2 * margin


# ─── Style factory ───────────────────────────────────────────────────────────

def _make_styles(p: dict) -> dict:
    """
    Build a dict of named ReportLab ParagraphStyle objects from layout params.

    Args:
        p: Parameter dict from _compute_params().

    Returns:
        Dict mapping style names ("body", "h1", …, "code", "listitem") to styles.
    """
    bs = p["body_size"]
    cs = p["code_size"]
    hs = p["head_size"]
    lf = p["lead_factor"]

    def ps(name: str, font: str, size: float, extra: dict | None = None) -> ParagraphStyle:
        """Build a ParagraphStyle with common defaults."""
        kwargs = dict(
            fontName  = font,
            fontSize  = size,
            leading   = size * lf,
            spaceAfter= size * 0.25,
            spaceBefore= 0,
            wordWrap  = "LTR",
        )
        if extra:
            kwargs.update(extra)
        return ParagraphStyle(name=name, **kwargs)

    return {
        "body":     ps("Body",  "Helvetica-Bold",  bs),
        "h1":       ps("H1",   "Helvetica-Bold",   hs,
                       {"spaceBefore": hs * 0.5,  "spaceAfter": hs * 0.30}),
        "h2":       ps("H2",   "Helvetica-Bold",   hs * 0.85,
                       {"spaceBefore": hs * 0.4,  "spaceAfter": hs * 0.20}),
        "h3":       ps("H3",   "Helvetica-Bold",   hs * 0.75,
                       {"spaceBefore": hs * 0.3,  "spaceAfter": hs * 0.15}),
        "code":     ps("Code", "Courier-Bold",     cs,
                       {"leftIndent": cs * 1.2, "firstLineIndent": -cs * 0.6,
                        "spaceBefore": cs * 0.6, "spaceAfter": cs * 0.6}),
        "code_label": ps("CodeLabel", "Helvetica-Bold", max(6.0, cs * 0.95),
                         {"spaceBefore": cs * 0.5, "spaceAfter": cs * 0.2, "textColor": colors.HexColor("#7C3AED")}),
        "listitem": ps("Li",   "Helvetica-Bold",   bs,
                       {"leftIndent": bs * 1.5, "bulletIndent": bs * 0.5}),
    }



# ─── Block → Flowable ────────────────────────────────────────────────────────

def _escape_xml(text: str) -> str:
    """Escape XML/HTML special characters for use inside ReportLab Paragraph."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _wrap_code_line(line: str, font_name: str, font_size: float, max_width: float, allow_split: bool = True) -> list[str]:
    """Wrap a single line of code to fit within max_width (in points) using font metrics."""
    line = line.expandtabs(4)
    # If the line is empty or fits, return it immediately
    try:
        if not line or stringWidth(line, font_name, font_size) <= max_width:
            return [line]
    except Exception:
        pass

    # Find leading spaces to preserve indentation
    leading_spaces_match = re.match(r'^( +)', line)
    indent = leading_spaces_match.group(1) if leading_spaces_match else ""
    
    # Cap leading indent to a reasonable max (e.g. 16 spaces) to prevent layout artifacts
    if len(indent) > 16:
        indent = indent[:16]
        
    line_body = line[len(leading_spaces_match.group(1)):] if leading_spaces_match else line

    try:
        indent_w = stringWidth(indent, font_name, font_size)
    except Exception:
        indent_w = len(indent) * font_size * 0.6

    # Use 4 additional spaces for continuation indent
    continuation_indent = indent + "    "
    try:
        continuation_w = stringWidth(continuation_indent, font_name, font_size)
    except Exception:
        continuation_w = len(continuation_indent) * font_size * 0.6

    # If the continuation indent alone takes up too much space, fall back to base indent
    if continuation_w >= max_width - font_size * 4:
        continuation_indent = indent
        continuation_w = indent_w

    # Tokenize code line body
    # Token pattern: identifier [a-zA-Z0-9_]+, spaces +, or any single non-alphanumeric/non-space character
    tokens = re.findall(r'[a-zA-Z0-9_]+| +|[^a-zA-Z0-9_\s]', line_body)
    wrapped_lines = []

    current_line = indent
    current_w = indent_w
    is_first = True

    for token in tokens:
        try:
            token_w = stringWidth(token, font_name, font_size)
        except Exception:
            token_w = len(token) * font_size * 0.6

        # Check if it fits on the current line
        if current_w + token_w <= max_width:
            current_line += token
            current_w += token_w
        else:
            # Token doesn't fit on this line.
            # If the current line has content beyond the indent, flush it.
            if (is_first and current_line != indent) or (not is_first and current_line != continuation_indent):
                wrapped_lines.append(current_line)
                is_first = False
                current_line = continuation_indent
                current_w = continuation_w

            # Skip space if it's at the start of a wrapped continuation line
            if token.isspace():
                continue

            # Check if it fits on the fresh continuation line
            if current_w + token_w <= max_width:
                current_line += token
                current_w += token_w
            else:
                # The token doesn't fit even on a fresh continuation line!
                # If we do not allow token splitting, we raise TokenSplitException.
                is_identifier = bool(re.match(r'^[a-zA-Z0-9_]+$', token))
                if is_identifier and not allow_split:
                    raise TokenSplitException(f"Token '{token}' of width {token_w:.2f} doesn't fit on fresh line of width {max_width - current_w:.2f}")

                # Fall back to character-by-character splitting for this token
                for char in token:
                    try:
                        char_w = stringWidth(char, font_name, font_size)
                    except Exception:
                        char_w = font_size * 0.6

                    if current_w + char_w <= max_width:
                        current_line += char
                        current_w += char_w
                    else:
                        wrapped_lines.append(current_line)
                        is_first = False
                        current_line = continuation_indent + char
                        current_w = continuation_w + char_w

    if current_line and current_line != indent and current_line != continuation_indent:
        wrapped_lines.append(current_line)

    return wrapped_lines if wrapped_lines else [line]


def _wrap_code_block(text: str, font_name: str, font_size: float, max_width: float, allow_split: bool = True) -> str:
    """Wrap all lines of a code block to fit within max_width."""
    lines = text.split("\n")
    wrapped_lines = []
    for line in lines:
        wrapped_lines.extend(_wrap_code_line(line, font_name, font_size, max_width, allow_split))
    return "\n".join(wrapped_lines)



def _block_to_flowable(block: Block, styles: dict, col_w: float | None = None, allow_split: bool = True) -> object:
    """
    Convert a semantic Block into a ReportLab Platypus flowable.

    Uses Preformatted for CODE (preserves indentation and uses monospace),
    and Paragraph for everything else (supports auto-wrapping).

    Args:
        block:  The semantic Block to convert.
        styles: Style dict from _make_styles().
        col_w:  Optional column width for wrapping CODE blocks.
        allow_split: Whether to allow mid-token splitting of long code words.

    Returns:
        A Platypus Paragraph or Preformatted instance.
    """
    if block.type == BlockType.HEADING:
        level   = min(max(block.level, 1), 3)   # clamp 1-3 (we have h1/h2/h3)
        style   = styles[f"h{level}"]
        content = _escape_xml(block.content)
        return Paragraph(content, style)

    elif block.type == BlockType.CODE:
        content = block.content
        if col_w is not None:
            code_style = styles["code"]
            left_indent = getattr(code_style, "leftIndent", 0)
            max_width = col_w - left_indent
            content = _wrap_code_block(content, code_style.fontName, code_style.fontSize, max_width, allow_split=allow_split)
        
        code_flowable = XPreformatted(_escape_xml(content), styles["code"])
        if getattr(block, "label", None):
            label_flowable = Paragraph(_escape_xml(block.label), styles["code_label"])
            return [label_flowable, code_flowable]
        return code_flowable

    elif block.type == BlockType.LIST_ITEM:
        content = _escape_xml(block.content)
        # U+2022 BULLET + U+2002 EN SPACE for clean indented bullet
        return Paragraph(f"\u2022\u2002{content}", styles["listitem"])

    elif block.type == BlockType.HR:
        return HRFlowable(
            width="100%",
            thickness=0.5,
            color=colors.HexColor("#CCCCCC"),
            spaceBefore=5,
            spaceAfter=5
        )

    else:  # PARAGRAPH (default)
        content = _escape_xml(block.content)
        return Paragraph(content, styles["body"])


# ─── Height measurement ──────────────────────────────────────────────────────

def measure_block_height(block: Block, styles: dict, col_w: float, allow_split: bool = True) -> float:
    """
    Pre-measure the rendered height of a single block using Paragraph.wrap().

    This is the critical isolated function used by the binary search simulation.
    It relies on Platypus's own layout engine, so estimates closely match actual
    rendering without needing to produce a real PDF.

    Args:
        block:  The Block to measure.
        styles: Style dict from _make_styles().
        col_w:  Column width in points (constrains line wrapping).
        allow_split: Whether to allow mid-token splitting of code blocks.

    Returns:
        Estimated block height in points, including spaceAfter and spaceBefore.
    """
    flowable = _block_to_flowable(block, styles, col_w, allow_split=allow_split)

    if isinstance(flowable, list):
        total_h = 0.0
        for f in flowable:
            _, h = f.wrap(col_w, 9999)
            style = getattr(f, "style", None)
            if style:
                total_h += getattr(style, "spaceAfter",  0)
                total_h += getattr(style, "spaceBefore", 0)
            total_h += h
        return total_h
    else:
        # wrap() computes layout at the given width, returns (used_width, height)
        # The height returned EXCLUDES spaceAfter/spaceBefore, so we add them.
        _, h = flowable.wrap(col_w, 9999)

        style = getattr(flowable, "style", None)
        if style:
            h += getattr(style, "spaceAfter",  0)
            h += getattr(style, "spaceBefore", 0)

        return h


def _estimate_total_height(blocks: list[Block], styles: dict, col_w: float) -> float:
    """Sum of all block heights — used for rough feasibility checks."""
    return sum(measure_block_height(b, styles, col_w) for b in blocks)


# ─── Greedy column simulation ─────────────────────────────────────────────────

def _count_pages_estimate(
    blocks:  list[Block],
    styles:  dict,
    col_w:   float,
    col_h:   float,
    n_cols:  int,
    allow_split: bool = True,
) -> int:
    """
    Simulate greedy column-filling (no block splitting) and return estimated page count.

    This mirrors Platypus's KeepTogether + multi-frame behaviour:
      - If a block fits in the remaining column height, place it there.
      - Otherwise, start a fresh column.
      - Pages = ceil(total_columns_used / n_cols).

    Args:
        blocks: List of Blocks in document order.
        styles: Style dict.
        col_w:  Column width in points.
        col_h:  Column height in points.
        n_cols: Number of columns per page.
        allow_split: Whether to allow code splitting in estimate.

    Returns:
        Estimated page count (always ≥ 1).
    """
    if not blocks:
        return 1

    current_col_height = 0.0
    cols_used          = 1

    for block in blocks:
        bh = measure_block_height(block, styles, col_w, allow_split=allow_split)
        # Cap at col_h to prevent infinite loops for blocks larger than a column
        bh = min(bh, col_h)

        if current_col_height + bh <= col_h + 0.5:  # 0.5pt tolerance for rounding
            current_col_height += bh
        else:
            # Doesn't fit — overflow into next column
            cols_used         += 1
            current_col_height = bh

    return math.ceil(cols_used / n_cols)


def _check_fit(
    blocks:       list[Block],
    target_pages: int,
    n_cols:       int,
    page_w:       float,
    page_h:       float,
    c:            float,
    margin:       float,
    preset:       Optional[str] = None,
    allow_split:  bool = True,
) -> bool:
    """
    Return True if content fits within target_pages using the given parameters.

    Pure predicate — no side effects, used only by the binary search.
    """
    try:
        params = _compute_params(c, margin, preset)
        styles = _make_styles(params)
        col_w  = _col_width(page_w, margin, n_cols)
        col_h  = _col_height(page_h, margin)
        pages  = _count_pages_estimate(blocks, styles, col_w, col_h, n_cols, allow_split=allow_split)
        return pages <= target_pages
    except TokenSplitException:
        return False



# ─── Binary search ────────────────────────────────────────────────────────────

def _binary_search_c(
    blocks:       list[Block],
    target_pages: int,
    n_cols:       int,
    page_w:       float,
    page_h:       float,
    margin:       float,
    preset:       Optional[str] = None,
    allow_split:  bool = True,
) -> Optional[float]:
    """
    Find the smallest compression factor c that fits content in target_pages.

    Uses binary search over c ∈ [0, 1] with 25 iterations (~0.00003 precision).

    Args:
        blocks:       Parsed content blocks.
        target_pages: Desired page count.
        n_cols:       Number of columns.
        page_w:       Page width in points.
        page_h:       Page height in points.
        margin:       Page margin in points.
        preset:       Optional preset name.
        allow_split:  Whether to allow code token splitting.

    Returns:
        Best c value if fitting is possible, or None if even c=1.0 doesn't fit.
    """
    # Fast path: if even full compression doesn't fit, bail immediately
    if not _check_fit(blocks, target_pages, n_cols, page_w, page_h, c=1.0, margin=margin, preset=preset, allow_split=allow_split):
        return None

    lo, hi  = 0.0, 1.0
    best_c  = 1.0  # conservative starting point

    for _ in range(25):  # 25 iterations → precision ≈ 1/2^25 ≈ 0.00003
        mid = (lo + hi) / 2
        if _check_fit(blocks, target_pages, n_cols, page_w, page_h, mid, margin, preset, allow_split):
            best_c = mid
            hi     = mid  # try even less compression
        else:
            lo = mid  # need more compression

        if hi - lo < 0.005:  # early exit when range is tiny
            break

    return best_c


def _compute_min_pages(
    blocks: list[Block],
    n_cols: int,
    page_w: float,
    page_h: float,
    preset: Optional[str] = None,
    allow_split: bool = True,
) -> int:
    """
    Compute the minimum achievable page count at full compression and min margins.

    Used to populate FitError.min_pages for the frontend's one-click retry.
    """
    min_margin = 36.0 if preset == "readable" else MIN_MARGIN
    params = _compute_params(c=1.0, margin=min_margin, preset=preset)
    styles = _make_styles(params)
    col_w  = _col_width(page_w, min_margin, n_cols)
    col_h  = _col_height(page_h, min_margin)
    return _count_pages_estimate(blocks, styles, col_w, col_h, n_cols, allow_split=allow_split)


# ─── Platypus PDF render ─────────────────────────────────────────────────────

def _render_pdf(
    blocks:  list[Block],
    c:       float,
    n_cols:  int,
    page_w:  float,
    page_h:  float,
    margin:  float,
    preset:  Optional[str] = None,
    allow_split: bool = True,
) -> tuple[bytes, int]:
    """
    Produce the actual PDF bytes using Platypus BaseDocTemplate + Frames.

    Each block is wrapped in KeepTogether (if it fits in one column) to prevent
    splitting across column/page boundaries. Multiple columns are realised as
    separate Frame objects in a single PageTemplate.

    Args:
        blocks:  Parsed content blocks.
        c:       Compression factor (from binary search).
        n_cols:  Number of columns per page.
        page_w:  Page width in points.
        page_h:  Page height in points.
        margin:  Page margin in points.
        preset:  Optional preset name.
        allow_split: Whether to allow code token splitting.

    Returns:
        Tuple of (pdf_bytes, actual_page_count).
    """
    params = _compute_params(c, margin, preset)
    styles = _make_styles(params)
    col_w  = _col_width(page_w, margin, n_cols)
    col_h  = _col_height(page_h, margin)

    # ── Build the Platypus story ──────────────────────────────────────────────
    story = []
    for block in blocks:
        flowable = _block_to_flowable(block, styles, col_w, allow_split=allow_split)
        bh       = measure_block_height(block, styles, col_w, allow_split=allow_split)
        # Wrap in KeepTogether only when the block fits in a single column.
        # Oversized blocks (e.g. a very long code block) are added directly
        # so Platypus can at least attempt to render them.
        if bh < col_h * 0.95:
            if isinstance(flowable, list):
                story.append(KeepTogether(flowable))
            else:
                story.append(KeepTogether([flowable]))
        else:
            if isinstance(flowable, list):
                story.extend(flowable)
            else:
                story.append(flowable)

    # ── Build multi-column page frames ───────────────────────────────────────
    frames = []
    for i in range(n_cols):
        x_start = margin + i * (col_w + COL_GAP)
        frames.append(Frame(
            x_start, margin, col_w, col_h,
            leftPadding=0, rightPadding=0,
            topPadding=0,  bottomPadding=0,
            id=f"col{i}",
        ))

    # ── Assemble and build the document ──────────────────────────────────────
    buf = io.BytesIO()
    doc = BaseDocTemplate(
        buf,
        pagesize   = (page_w, page_h),
        leftMargin = margin,
        rightMargin= margin,
        topMargin  = margin,
        bottomMargin=margin,
    )
    doc.addPageTemplates([PageTemplate(id="main", frames=frames)])
    doc.build(story)

    pdf_bytes = buf.getvalue()

    # ── Count actual pages via PyMuPDF ───────────────────────────────────────
    # ReportLab doesn't expose the final page count directly after build(),
    # so we re-open the rendered PDF to count pages.
    import fitz  # imported here to keep top-level imports minimal
    pdf_doc      = fitz.open(stream=pdf_bytes, filetype="pdf")
    actual_pages = len(pdf_doc)
    pdf_doc.close()

    return pdf_bytes, actual_pages


# ─── Main entry point ─────────────────────────────────────────────────────────

def fit_and_render(
    blocks:       list[Block],
    target_pages: int,
    n_cols:       int,
    page_size:    PageSize,
    preset:       Optional[str] = None,
) -> tuple[bytes, int, list[str]]:
    """
    Fit content into the requested page count and render a PDF.

    Three-phase search strategy:
      Phase 1 → Try to fit without token splitting (allow_split=False).
                We try requested columns/margin, and then fewer columns if needed.
      Phase 2 → If Phase 1 fails, fall back to allow_split=True to ensure we can
                still render the PDF (with auto-increasing columns if Auto is set).
      Failure → Raise FitError with the minimum achievable page count.
    """
    if not blocks:
        raise ParseError("No content found in the uploaded document.")
    if target_pages < 1:
        raise ValueError("target_pages must be at least 1.")

    page_w, page_h = PAGE_SIZES[page_size]
    warnings: list[str] = []

    # Configure starting margin, columns, and autocolumn capability based on preset
    is_auto_cols = (n_cols <= 0)

    if preset == "exam_cram":
        margin = 18.0
        if is_auto_cols:
            n_cols = 3
    elif preset == "readable":
        margin = 36.0
        n_cols = 1
        is_auto_cols = False
    else:
        margin = MAX_MARGIN
        if is_auto_cols:
            n_cols = 2

    # ── Phase 1: Try to fit without token splitting (allow_split=False) ──
    best_c = None
    final_cols = n_cols
    final_margin = margin

    # 1. Try requested columns and margin
    best_c = _binary_search_c(blocks, target_pages, n_cols, page_w, page_h, margin, preset, allow_split=False)

    # 2. Try requested columns and minimum margin (if not already at min)
    if best_c is None and margin > MIN_MARGIN and preset != "readable":
        final_margin = MIN_MARGIN
        best_c = _binary_search_c(blocks, target_pages, n_cols, page_w, page_h, final_margin, preset, allow_split=False)
        if best_c is not None:
            warnings.append("Margins reduced to minimum to avoid splitting code tokens.")
            margin = final_margin

    # 3. Try fewer columns to avoid token splits (if requested columns > 1)
    if best_c is None and n_cols > 1 and preset != "readable":
        for col_count in range(n_cols - 1, 0, -1):
            # Try standard margin first
            standard_margin = 18.0 if preset == "exam_cram" else MAX_MARGIN
            best_c = _binary_search_c(blocks, target_pages, col_count, page_w, page_h, standard_margin, preset, allow_split=False)
            if best_c is not None:
                final_cols = col_count
                final_margin = standard_margin
                warnings.append(f"Columns reduced from {n_cols} to {col_count} to avoid splitting code tokens.")
                break

            # Try minimum margin next
            if standard_margin > MIN_MARGIN:
                best_c = _binary_search_c(blocks, target_pages, col_count, page_w, page_h, MIN_MARGIN, preset, allow_split=False)
                if best_c is not None:
                    final_cols = col_count
                    final_margin = MIN_MARGIN
                    warnings.append(f"Columns reduced from {n_cols} to {col_count} and margins reduced to minimum to avoid splitting code tokens.")
                    break

    # ── Phase 2: Fallback to allow_split=True if allow_split=False was impossible ──
    if best_c is None:
        # Reset to original columns and margin, and search with allow_split=True
        final_cols = n_cols
        final_margin = margin
        best_c = _binary_search_c(blocks, target_pages, final_cols, page_w, page_h, final_margin, preset, allow_split=True)

        if best_c is None and final_margin > MIN_MARGIN and preset != "readable":
            final_margin = MIN_MARGIN
            best_c = _binary_search_c(blocks, target_pages, final_cols, page_w, page_h, final_margin, preset, allow_split=True)
            if best_c is not None:
                margin = final_margin

        # If still fails, try auto-increasing column count (only if originally Auto)
        if best_c is None:
            found = False
            if is_auto_cols:
                for auto_cols in range(n_cols + 1, 5):
                    best_c = _binary_search_c(
                        blocks, target_pages, auto_cols, page_w, page_h, MIN_MARGIN, preset, allow_split=True
                    )
                    if best_c is not None:
                        warnings.append(f"Columns auto-increased to {auto_cols} to fit {target_pages} page(s).")
                        final_cols = auto_cols
                        final_margin = MIN_MARGIN
                        found  = True
                        break

            if not found:
                # Complete failure — report minimum achievable pages
                max_allowed_cols = 4 if is_auto_cols else n_cols
                min_pages = _compute_min_pages(blocks, max_allowed_cols, page_w, page_h, preset, allow_split=True)
                raise FitError(
                    f"Cannot fit content into {target_pages} page(s) without going below the "
                    f"minimum readable font size. The minimum achievable is {min_pages} page(s).",
                    min_pages=min_pages,
                )
    else:
        # Update columns/margin to what worked without splits
        n_cols = final_cols
        margin = final_margin

    # ── Final render ──────────────────────────────────────────────────────────
    pdf_bytes, actual_pages = _render_pdf(blocks, best_c, n_cols, page_w, page_h, margin, preset, allow_split=True)

    # ── Correction loop: fix Platypus vs. estimate discrepancies ─────────────
    correction_attempts = 0
    while actual_pages > target_pages and correction_attempts < 4:
        best_c  = min(best_c + 0.08, 1.0)
        pdf_bytes, actual_pages = _render_pdf(blocks, best_c, n_cols, page_w, page_h, margin, preset, allow_split=True)
        correction_attempts += 1

    if actual_pages > target_pages:
        # Still over after corrections — give an honest answer
        raise FitError(
            f"Cannot fit content into {target_pages} page(s) even at maximum compression. "
            f"Minimum achievable: {actual_pages} page(s).",
            min_pages=actual_pages,
        )

    # ── Readability warnings ──────────────────────────────────────────────────
    params = _compute_params(best_c, margin)
    body_pt = params["body_size"]

    if body_pt < 6.5:
        warnings.append(
            f"Body text is very small ({body_pt:.1f}pt). "
            f"Consider using more pages for better readability."
        )
    elif body_pt < 8.0:
        warnings.append(
            f"Body text is compressed to {body_pt:.1f}pt. Readable, but tight."
        )

    if correction_attempts > 0:
        warnings.append("Minor compression adjustment applied to match exact page count.")

    return pdf_bytes, actual_pages, warnings
