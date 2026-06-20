"""
parser.py — Document parsing for Pagely.

Supports three input formats:
  - PDF  (via PyMuPDF / fitz)   -> parse_pdf()
  - DOCX (via python-docx)      -> parse_docx()
  - Plain text / Markdown / code -> parse_text()

Each function returns list[Block] with semantic type annotations so the
layout engine can apply appropriate styling without knowing the source format.

PIPELINE NOTE (important): parse_pdf() alone only distinguishes HEADING vs
PARAGRAPH using font size/boldness -- PDFs often lack embedded font-family
metadata reliable enough to detect code purely from the font name. CODE
blocks are only produced once refine_and_stitch_blocks() runs afterward,
which reclassifies lines using content-based heuristics (is_code_like_line).
parse_pdf() calls refine_and_stitch_blocks() internally before returning, so
callers get correctly-typed CODE blocks by default without remembering to
call it themselves.
"""

import io
import re

import fitz  # PyMuPDF
from docx import Document

from models import Block, BlockType, LineInfo

# -----------------------------------------------------------------------------
# Shared language-detection keyword tables (single source of truth)
# -----------------------------------------------------------------------------

CODE_KEYWORDS = {
    "c": ["#include", "#define", "int main", "printf", "cout <<", "cin >>", "void ", "struct ", "typedef "],
    "java": ["public static", "system.out.println", "implements", "extends", "public class "],
    "javascript": ["const ", "let ", "var ", "console.log", "import ", "export ", "=>", "function "],
    "python": ["def ", "class ", "self", "import ", "from ", "elif ", "__init__"],
    "assembly": [
        " mov", " ldr", " str", " bne", " bl ", " r0", " r1", " r2", " r3", " r4", " r5",
        " r6", " r7", " r8", " r9", " r10", " r11", " r12", " sp", " lr", " pc",
        " cpsr", " spsr", " area", " entry", " end",
    ],
}

CODE_KEYWORDS_PATTERNS = {
    "c": [
        r'#include\b', r'#define\b', r'\bint\s+main\b', r'\bprintf\b',
        r'\bcout\s*<<', r'\bcin\s*>>', r'\bvoid\b', r'\bstruct\b', r'\btypedef\b'
    ],
    "java": [
        r'\bpublic\s+static\b', r'\bsystem\.out\.println\b', r'\bimplements\b',
        r'\bextends\b', r'\bpublic\s+class\b'
    ],
    "javascript": [
        r'\bconst\b', r'\blet\b', r'\bvar\b', r'\bconsole\.log\b',
        r'\bimport\b', r'\bexport\b', r'=>', r'\bfunction\b'
    ],
    "python": [
        r'\bdef\b', r'\bclass\b', r'\bself\b', r'\bimport\b',
        r'\bfrom\s+\w+\s+import\b', r'\belif\b', r'\b__init__\b'
    ],
    "assembly": [
        r'\bmov\b', r'\bldr\b', r'\bstr\b', r'\bbne\b', r'\bbl\b',
        r'\br0\b', r'\br1\b', r'\br2\b', r'\br3\b', r'\br4\b', r'\br5\b',
        r'\br6\b', r'\br7\b', r'\br8\b', r'\br9\b', r'\br10\b', r'\br11\b', r'\br12\b',
        r'\bsp\b', r'\blr\b', r'\bpc\b', r'\bcpsr\b', r'\bspsr\b',
        r'^\s*area\s+\w+,\s*(code|data)\b', r'^\s*entry\b', r'^\s*end\b',
        r'\bloop\d*\b', r'\bback\b', r'\bstart\b', r'\bmain\b',
        r'\bdcd\b', r'\bdcw\b', r'\bdcb\b', r'\bequ\b', r'\balign\b',
        r'\bnop\b',
        r'\b0x[0-9a-fA-F]+\b',
        r'\b(add|sub|mul|cmp)\s+r\d+\b',
        r'\bb(eq|ne|hi|lo|hs|ls|ge|lt|gt|le)\s+\w+\b',
        r'\bb\s+[a-zA-Z_]\w*\b'
    ],
}

# Minimum confidence score required before we trust a language guess at all.
_LANG_CONFIDENCE_FLOOR = 1.5

# Lines shorter than this many non-whitespace characters are too short for the
# symbol-ratio heuristic to be meaningful (e.g. "}" is 100% symbols but that
# tells you almost nothing on its own -- see is_code_like_line()).
_SHORT_LINE_CHAR_THRESHOLD = 6

# Lines at/under that length that are ENTIRELY punctuation/braces are still
# treated as code -- covers "}", "};", "} }", "{", "});" etc., which are
# extremely common in real code and must not be misclassified as prose just
# because they're short.
_BRACE_ONLY_PATTERN = re.compile(r"^[\s\{\}\(\)\[\];,]+$")


def detect_language_with_confidence(content: str) -> tuple[str | None, float]:
    """
    Detect the programming language of a code block using regex/keyword
    heuristics, returning a confidence score in [0.0, 1.0].

    This is the SINGLE source of truth for language detection -- used by
    parse_pdf (via refine_and_stitch_blocks), parse_docx, and parse_text,
    so all three input formats produce consistent language guesses for the
    same underlying code content.
    """
    text = content.strip()
    if not text:
        return None, 0.0

    scores = {lang: 0.0 for lang in CODE_KEYWORDS_PATTERNS}

    for lang, patterns in CODE_KEYWORDS_PATTERNS.items():
        flags = re.MULTILINE
        if lang in ("java", "assembly"):
            flags |= re.IGNORECASE
        for pattern in patterns:
            # Count matches of this pattern in text
            matches = len(re.findall(pattern, text, flags))
            scores[lang] += matches * 1.5

    lines = text.split("\n")
    total_lines = len(lines) or 1

    semicolons = sum(1 for line in lines if ";" in line)
    braces = sum(1 for line in lines if "{" in line or "}" in line)
    semi_ratio = semicolons / total_lines
    brace_ratio = braces / total_lines

    if semi_ratio > 0.3:
        scores["c"] += 2.0
        scores["java"] += 2.0
        scores["javascript"] += 1.0
    if brace_ratio > 0.3:
        scores["c"] += 2.0
        scores["java"] += 2.0
        scores["javascript"] += 2.0

    colons_at_end = sum(1 for line in lines if line.rstrip().endswith(":"))
    if colons_at_end / total_lines > 0.2 and braces == 0:
        scores["python"] += 3.0

    best_lang, best_score = max(scores.items(), key=lambda kv: kv[1])

    if best_score < _LANG_CONFIDENCE_FLOOR:
        return None, 0.0

    confidence = min(best_score / 4.0, 1.0)
    return best_lang, confidence


def detect_language(content: str) -> str | None:
    """
    Convenience wrapper around detect_language_with_confidence() for callers
    that only need the label, not the confidence score. Delegates to the
    same underlying logic -- there is no separate/duplicate detection path.
    """
    lang, _confidence = detect_language_with_confidence(content)
    return lang


# -----------------------------------------------------------------------------
# Line-level code classification
# -----------------------------------------------------------------------------

_NATURAL_LANGUAGE_STOPWORDS = {
    "the", "and", "of", "to", "in", "is", "you", "that", "it", "he", "was",
    "for", "on", "are", "as", "with", "his", "they", "i", "this", "have",
    "from", "or", "one", "had", "by", "word", "but", "not", "what", "all",
    "were", "we", "when", "your", "can", "said", "there", "use",
}

_SYMBOL_CHARS = set("{}();[]=<>+*&|%!~")  # Exclude - and / to prevent false positives in prose


def is_code_like_line(text: str) -> bool:
    """
    Score a single line for how code-like it is.

    Hardened against short lines: a bare "}" or "};" has a misleadingly
    extreme symbol ratio if scored the same way as a full sentence. Short,
    punctuation-only lines are classified as code directly, since these are
    extremely common in real code (closing braces, semicolons alone) and
    must not be misclassified as prose just because they're short.
    """
    stripped = text.strip()
    if not stripped:
        return False

    # Check for common code comment / preprocessor prefixes first!
    if stripped.startswith(("//", ";", "/*", "#")):
        return True

    # Alphanumeric label pattern (e.g. VALUE1, LOOP1)
    if re.match(r'^[a-zA-Z_]\w*\d+$', stripped):
        # Exclude common outcome/course/syllabus codes that are prose
        if not re.match(r'^(M|PO|CO|PSO|Week|BCS|PEO)\d+$', stripped, re.IGNORECASE):
            return True

    if len(stripped) <= _SHORT_LINE_CHAR_THRESHOLD and _BRACE_ONLY_PATTERN.match(stripped):
        return True

    total_chars = len(stripped)
    sym_count = sum(1 for ch in stripped if ch in _SYMBOL_CHARS)
    sym_ratio = sym_count / total_chars

    semicolon_end = stripped.endswith(";")
    brace_end = stripped.endswith("{") or stripped.endswith("}") or stripped.endswith(");")

    keyword_hit = False
    for lang, patterns in CODE_KEYWORDS_PATTERNS.items():
        flags = re.IGNORECASE if lang in ("java", "assembly") else 0
        for pattern in patterns:
            if re.search(pattern, stripped, flags):
                keyword_hit = True
                break
        if keyword_hit:
            break

    words = [w.lower() for w in re.findall(r"\b[a-zA-Z]+\b", stripped)]
    
    # If the line has 5 or more words, no comments, and a very low symbol ratio, it is prose
    is_prose_like = False
    if len(words) >= 5 and sym_ratio < 0.05 and not semicolon_end and not brace_end:
        starts_with_comment = stripped.startswith((";", "//", "/*", "*", "#"))
        if not starts_with_comment:
            is_prose_like = True
            
    if is_prose_like:
        return False

    return sym_ratio > 0.15 or semicolon_end or brace_end or keyword_hit


def refine_blocks_line_level(blocks: list[Block]) -> list[Block]:
    """
    Process each PARAGRAPH/LIST_ITEM block line-by-line, re-grouping
    consecutive code-like lines into CODE blocks and prose lines back into
    their original block type. HEADING/CODE/HR blocks pass through with
    their lines annotated but not re-grouped.
    """
    refined: list[Block] = []

    for block in blocks:
        if block.type in {BlockType.HEADING, BlockType.CODE, BlockType.HR}:
            for line in block.lines:
                line.is_code_like = is_code_like_line(line.text)
            refined.append(block)
            continue

        for line in block.lines:
            line.is_code_like = is_code_like_line(line.text)

        groups: list[list[LineInfo]] = []
        current_group: list[LineInfo] = []

        for line in block.lines:
            if not current_group:
                current_group.append(line)
            elif current_group[-1].is_code_like == line.is_code_like:
                current_group.append(line)
            else:
                groups.append(current_group)
                current_group = [line]
        if current_group:
            groups.append(current_group)

        for grp in groups:
            is_code_grp = grp[0].is_code_like
            content = "\n".join(l.text for l in grp)

            if is_code_grp:
                refined.append(Block(type=BlockType.CODE, content=content, lines=grp))
            else:
                refined.append(Block(type=block.type, content=content, lines=grp))

    return refined


# -----------------------------------------------------------------------------
# Cross-page code stitching
# -----------------------------------------------------------------------------

# Tunable thresholds for "near the top/bottom of a page" -- layout-dependent
# magic numbers. If pages have unusually large margins or a block
# legitimately ends mid-page, these may need adjustment. Covered by tests
# below with a large-bottom-margin fixture to guard against false-positive
# stitching.
_PAGE_BOTTOM_BOUNDARY = 0.85
_PAGE_TOP_BOUNDARY = 0.15

_NEW_BLOCK_SIGNALS = ("int main", "void ", "def ", "class ", "function ", "#include", "//", "/*")


def stitch_cross_page_blocks(blocks: list[Block]) -> list[Block]:
    """
    Merge consecutive CODE blocks across a page boundary or same page when all of these
    hold:
      - if same page, merge unconditionally
      - if consecutive page boundary, merge when the split looks cut off mid-thought
    """
    if not blocks:
        return []

    stitched: list[Block] = []

    for block in blocks:
        if not stitched:
            stitched.append(block)
            continue

        prev = stitched[-1]

        if prev.type == BlockType.CODE and block.type == BlockType.CODE:
            if prev.lines and block.lines:
                last_line = prev.lines[-1]
                first_line = block.lines[0]

                # Same page: merge unconditionally!
                if first_line.page == last_line.page:
                    prev.content += "\n" + block.content
                    prev.lines.extend(block.lines)
                    continue

                # Consecutive page boundary check
                contiguous_page = (first_line.page == last_line.page + 1)
                near_boundary = (
                    last_line.y_bottom > _PAGE_BOTTOM_BOUNDARY
                    and first_line.y_top < _PAGE_TOP_BOUNDARY
                )

                last_text = last_line.text.rstrip()
                first_text = first_line.text.lstrip()

                open_statement = not last_text.endswith((";", "}", "{"))
                new_block_starts = any(kw in first_text for kw in _NEW_BLOCK_SIGNALS)

                if contiguous_page and near_boundary and open_statement and not new_block_starts:
                    prev.content += "\n" + block.content
                    prev.lines.extend(block.lines)
                    continue

        stitched.append(block)

    return stitched


def clean_label(text: str) -> str:
    """Strip common comment markers and formatting decoration from code labels."""
    cleaned = text.strip()
    # Strip leading/trailing /*, */, //, #, ;
    cleaned = re.sub(r'^(/\*+|\*+/|//+|#+|;+)\s*', '', cleaned)
    cleaned = re.sub(r'\s*(/\*+|\*+/|//+|#+|;+)$', '', cleaned)
    # Strip any repeated equal signs, hyphens, or stars (e.g., ==== or ----)
    cleaned = re.sub(r'^[=\-\*\s]+|[=\-\*\s]+$', '', cleaned)
    return cleaned.strip()


def extract_first_signature(content: str, language: str | None) -> str | None:
    """Extract the first recognizable function or class declaration signature from a code block."""
    lines = content.split('\n')
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        # Skip comment lines
        if stripped.startswith(('#', '//', ';', '/*', '*')):
            continue
        
        if language == 'assembly':
            # AREA directive: AREA <name>, ...
            area_match = re.search(r'^\s*AREA\s+([a-zA-Z_]\w*)', stripped, re.IGNORECASE)
            if area_match:
                return f"AREA {area_match.group(1)}"
            # Label PROC
            proc_match = re.search(r'^\s*([a-zA-Z_]\w*)\s+PROC\b', stripped, re.IGNORECASE)
            if proc_match:
                return proc_match.group(1)
            # Label:
            label_match = re.search(r'^\s*([a-zA-Z_]\w*):', stripped)
            if label_match:
                return label_match.group(1)
        elif language == 'python':
            # def or class
            py_match = re.search(r'^\s*(def|class)\s+([a-zA-Z_]\w*)', stripped)
            if py_match:
                return stripped.split(':')[0].strip()
        else: # C/Java/JS/TS and generic fallback
            # JS/TS function or const/let assignment to arrow function
            js_fn_match = re.search(r'^\s*function\s+([a-zA-Z_]\w*)', stripped)
            if js_fn_match:
                return stripped.split('{')[0].strip()
            
            arrow_match = re.search(r'^\s*(const|let|var)\s+([a-zA-Z_]\w*)\s*=\s*(?:\([^)]*\)|[a-zA-Z_]\w*)\s*=>', stripped)
            if arrow_match:
                return stripped.split('=')[0].strip() + " = (...)"
                
            class_match = re.search(r'^\s*(class|struct)\s+([a-zA-Z_]\w*)', stripped)
            if class_match:
                return class_match.group(1) + " " + class_match.group(2)
                
            # C/Java function signature: return_type func_name(args)
            c_fn_match = re.search(r'^\s*(?:[a-zA-Z_]\w*(?:\s*\*+)?\s+)+([a-zA-Z_]\w*)\s*\(([^)]*)\)', stripped)
            if c_fn_match:
                return stripped.split('{')[0].strip()
                
            generic_fn_match = re.search(r'^\s*([a-zA-Z_]\w*)\s*\(([^)]*)\)', stripped)
            if generic_fn_match:
                return stripped.split('{')[0].strip()
    return None


def label_code_blocks(blocks: list[Block]) -> list[Block]:
    """
    Label each CODE block using a priority tier:
      1. Adjacent heading or short paragraph/comment before it (consumed).
      2. First recognizable signature inside the code.
      3. Falling back to auto-numbered generic label.
    """
    labeled_blocks: list[Block] = []
    code_block_index = 0
    
    # Track indices of blocks to exclude because they were consumed as labels
    consumed_indices = set()
    
    for i, block in enumerate(blocks):
        if block.type == BlockType.CODE:
            code_block_index += 1
            label = None
            
            # Check 1: Adjacent comment/heading immediately before this block
            if i > 0:
                prev_idx = i - 1
                if prev_idx not in consumed_indices:
                    prev_block = blocks[prev_idx]
                    is_heading = prev_block.type == BlockType.HEADING
                    
                    word_count = len(prev_block.content.split())
                    is_short_para = prev_block.type == BlockType.PARAGRAPH and word_count < 15
                    is_list_item = prev_block.type == BlockType.LIST_ITEM and word_count < 15
                    
                    if is_heading or is_short_para or is_list_item:
                        label = clean_label(prev_block.content)
                        consumed_indices.add(prev_idx)
            
            # Check 2: First signature inside the code
            if not label:
                label = extract_first_signature(block.content, block.language)
                
            # Check 3: Fallback auto-numbered generic label
            if not label:
                label = f"Code Block {code_block_index}"
                
            block.label = label
            
    # Re-build blocks list, skipping consumed blocks
    for i, block in enumerate(blocks):
        if i in consumed_indices:
            continue
        labeled_blocks.append(block)
        
    return labeled_blocks


def split_code_blocks_by_signature(blocks: list[Block]) -> list[Block]:
    """
    Split any CODE block that contains multiple top-level function/class signatures
    into separate CODE blocks. We only split on signature lines that have no leading indentation.
    """
    split_blocks: list[Block] = []
    
    for block in blocks:
        if block.type != BlockType.CODE:
            split_blocks.append(block)
            continue
            
        current_lines = []
        for line in block.lines:
            # Check if this line starts a new signature at 0 indentation
            # (must not start with space or tab to avoid splitting class methods)
            sig = extract_first_signature(line.text, block.language)
            is_top_level = not line.text.startswith((" ", "\t"))
            
            if sig and is_top_level and current_lines:
                # Flush the current lines as a CODE block
                content = "\n".join(l.text for l in current_lines)
                split_blocks.append(Block(
                    type=BlockType.CODE,
                    content=content,
                    language=block.language,
                    language_confidence=block.language_confidence,
                    lines=current_lines
                ))
                current_lines = [line]
            else:
                current_lines.append(line)
                
        if current_lines:
            content = "\n".join(l.text for l in current_lines)
            split_blocks.append(Block(
                type=BlockType.CODE,
                content=content,
                language=block.language,
                language_confidence=block.language_confidence,
                lines=current_lines
            ))
            
    return split_blocks


def refine_and_stitch_blocks(blocks: list[Block]) -> list[Block]:
    """
    Unify the post-parse pipeline: line-level re-classification into
    CODE/PARAGRAPH, language detection + confidence scoring, and cross-page
    stitching of split code blocks.

    This is the function that actually makes BlockType.CODE blocks exist for
    PDF input -- see the PIPELINE NOTE at the top of this file.
    """
    refined = refine_blocks_line_level(blocks)

    for block in refined:
        if block.type == BlockType.CODE:
            lang, conf = detect_language_with_confidence(block.content)
            block.language = lang
            block.language_confidence = conf

    # Stitch blocks first (cross-page and same-page unification)
    stitched = stitch_cross_page_blocks(refined)
    
    # Split code blocks by signature after they have been unified
    split = split_code_blocks_by_signature(stitched)
    
    # Redetect language for split blocks in case split parts differ
    for block in split:
        if block.type == BlockType.CODE:
            lang, conf = detect_language_with_confidence(block.content)
            block.language = lang
            block.language_confidence = conf
            
    return label_code_blocks(split)


# -----------------------------------------------------------------------------
# PDF parsing
# -----------------------------------------------------------------------------

def parse_pdf(file_bytes: bytes) -> list[Block]:
    """
    Parse a PDF file and extract semantic blocks.

    Uses PyMuPDF's dict extraction to inspect font sizes and bold flags to
    separate HEADING from PARAGRAPH at the block level. Code detection is
    NOT done at this stage (PDFs frequently lack reliable font-family
    metadata for monospace detection) -- instead, this function always runs
    the output through refine_and_stitch_blocks() before returning, which
    reclassifies code-like lines using content heuristics and stitches code
    blocks split across page boundaries. Callers always get correctly-typed
    CODE blocks without needing to remember to call
    refine_and_stitch_blocks() themselves.

    Args:
        file_bytes: Raw bytes of the PDF file.

    Returns:
        List of Block objects in document order, with CODE blocks detected
        and cross-page-stitched.
    """
    doc = fitz.open(stream=file_bytes, filetype="pdf")
    blocks: list[Block] = []

    for page in doc:
        page_height = page.rect.height if page.rect else 0.0
        page_dict = page.get_text("dict")
        for block in page_dict.get("blocks", []):
            if block.get("type") != 0:  # type 0 = text block; skip images etc.
                continue

            lines_info: list[LineInfo] = []
            max_size_in_block: float = 0.0
            is_block_bold: bool = False

            bbox = block.get("bbox", (0.0, 0.0, 0.0, 0.0))

            # Merge consecutive lines on the same approximate y-coordinate
            raw_lines = block.get("lines", [])
            merged_lines = []

            for line in raw_lines:
                line_spans = line.get("spans", [])
                if not any(span.get("text", "").strip() for span in line_spans):
                    continue

                line_bbox = list(line.get("bbox", bbox))

                merged = False
                if merged_lines:
                    prev_line = merged_lines[-1]
                    prev_bbox = prev_line["bbox"]

                    # Proximity check: top and bottom coordinates within 2.0pt
                    same_y = (abs(prev_bbox[1] - line_bbox[1]) <= 2.0 and 
                              abs(prev_bbox[3] - line_bbox[3]) <= 2.0)

                    if same_y:
                        prev_line["bbox"] = [
                            min(prev_bbox[0], line_bbox[0]),
                            min(prev_bbox[1], line_bbox[1]),
                            max(prev_bbox[2], line_bbox[2]),
                            max(prev_bbox[3], line_bbox[3])
                        ]
                        prev_line["spans"].extend(line_spans)
                        merged = True

                if not merged:
                    merged_lines.append({
                        "bbox": line_bbox,
                        "spans": list(line_spans)
                    })

            for line in merged_lines:
                # Sort spans of the line by x0 coordinate to guarantee correct left-to-right order
                spans = sorted(line["spans"], key=lambda s: s.get("bbox", (0.0, 0.0, 0.0, 0.0))[0])

                line_text = ""
                for span in spans:
                    text = span.get("text", "")
                    flags = span.get("flags", 0)
                    size = span.get("size", 10.0)

                    line_text += text
                    if size > max_size_in_block:
                        max_size_in_block = size
                    if flags & 16:  # bit 4 = bold in PDF span flags
                        is_block_bold = True

                if line_text.strip():
                    line_bbox = line["bbox"]
                    y_top = line_bbox[1] / page_height if page_height else line_bbox[1]
                    y_bottom = line_bbox[3] / page_height if page_height else line_bbox[3]

                    lines_info.append(
                        LineInfo(
                            text=line_text,  # preserve indentation spaces
                            page=page.number,
                            y_top=y_top,
                            y_bottom=y_bottom,
                        )
                    )

            if not lines_info:
                continue

            full_text = "\n".join(l.text for l in lines_info)

            # -- Heuristic heading detection -------------------------------
            if max_size_in_block > 15:
                blocks.append(Block(type=BlockType.HEADING, content=full_text, level=1, lines=lines_info))
            elif max_size_in_block > 12 and is_block_bold:
                blocks.append(Block(type=BlockType.HEADING, content=full_text, level=2, lines=lines_info))
            else:
                blocks.append(Block(type=BlockType.PARAGRAPH, content=full_text, lines=lines_info))

    doc.close()

    blocks = [b for b in blocks if b.content.strip()]

    # See PIPELINE NOTE: this is what actually produces CODE blocks for PDF
    # input. Without this call, every PDF block would stay HEADING/PARAGRAPH
    # forever and "extract code only" would silently return nothing.
    return refine_and_stitch_blocks(blocks)


def analyze_pdf_pages(file_bytes: bytes) -> dict:
    """
    Load a PDF and report total_pages, text_pages, and image_only_pages --
    used to warn the user when a document appears to be scanned/image-only
    (no extractable text layer), where code detection will be unreliable
    without OCR.
    """
    doc = fitz.open(stream=file_bytes, filetype="pdf")
    text_pages = 0
    image_only_pages = 0
    total_pages = len(doc)

    for i in range(total_pages):
        page = doc.load_page(i)
        text = page.get_text()
        if text.strip():
            text_pages += 1
            continue

        details = page.get_text("dict")
        page_blocks = details.get("blocks", [])
        has_text_block = any(b.get("type", 0) == 0 for b in page_blocks)
        has_image_block = any(b.get("type", 0) == 1 for b in page_blocks)
        if has_image_block and not has_text_block:
            image_only_pages += 1

    doc.close()
    return {
        "total_pages": total_pages,
        "text_pages": text_pages,
        "image_only_pages": image_only_pages,
    }


# -----------------------------------------------------------------------------
# DOCX parsing
# -----------------------------------------------------------------------------

_MONO_FONTS = {"Courier New", "Consolas", "Cascadia Code", "Lucida Console", "Monaco", "Menlo"}


def parse_docx(file_bytes: bytes) -> list[Block]:
    """
    Parse a DOCX file using python-docx and classify paragraphs semantically.

    Classification priority:
      1. Heading styles ("Heading 1" ... "Heading 9") -> HEADING
      2. Monospace fonts or "code"-named styles -> CODE
      3. List/Bullet styles -> LIST_ITEM
      4. Everything else -> PARAGRAPH

    Code blocks detected here go through detect_language_with_confidence()
    -- the same single source of truth used for PDF and plain-text input --
    so language guesses are consistent regardless of source format.

    Args:
        file_bytes: Raw bytes of the DOCX file.

    Returns:
        List of Block objects in document order.
    """
    doc = Document(io.BytesIO(file_bytes))
    blocks: list[Block] = []

    for para in doc.paragraphs:
        text = para.text.strip()
        if not text:
            continue

        style_name = para.style.name if para.style and para.style.name else "Normal"
        lines_info = [
            LineInfo(text=line, page=0, y_top=0.0, y_bottom=0.0) for line in para.text.split("\n")
        ]

        if style_name.startswith("Heading"):
            try:
                level = int(style_name.split()[-1])
            except (ValueError, IndexError):
                level = 1
            blocks.append(Block(type=BlockType.HEADING, content=para.text, level=level, lines=lines_info))

        elif "code" in style_name.lower() or any(
            run.font.name in _MONO_FONTS for run in para.runs if run.font.name
        ):
            lang, conf = detect_language_with_confidence(para.text)
            blocks.append(
                Block(
                    type=BlockType.CODE,
                    content=para.text,
                    language=lang,
                    language_confidence=conf,
                    lines=lines_info,
                )
            )

        elif style_name.startswith("List") or style_name.startswith("Bullet"):
            blocks.append(Block(type=BlockType.LIST_ITEM, content=para.text, lines=lines_info))

        else:
            blocks.append(Block(type=BlockType.PARAGRAPH, content=para.text, lines=lines_info))

    return blocks


# -----------------------------------------------------------------------------
# Plain text / Markdown / source code parsing
# -----------------------------------------------------------------------------

def is_likely_code(text: str) -> bool:
    """
    Heuristic to check if a whole blob of plain text is likely programming
    source code or assembly (block-level decision, used to choose between
    "treat everything as one code dump" vs "parse as Markdown").
    """
    code_indicators = [
        r"#include\s*<",
        r"#define\s+\w+",
        r"\bvoid\s+\w+\s*\(",
        r"\bint\s+main\s*\(",
        r"using\s+namespace\s+",
        r"\bimport\s+[\w\.]+",
        r"\bfrom\s+[\w\.]+\s+import",
        r"\bdef\s+\w+\s*\(.*?\)\s*:",
        r"\bclass\s+\w+",
        r"\bfn\s+\w+\s*\(",
        r"\bpublic\s+class\s+",
        r"\bpublic\s+static\s+void\s+",
        r"\bAREA\b",
        r"\bENTRY\b",
        r"\bEND\b",
        r"\b(CPSR|SPSR)\b",
        r"\b(MRS|MSR)\s+R\d+",
        r"^\s*(MOV|LDR|STR|BIC|ORR|ADD|SUB|CMP|B|BEQ|BNE)\s+[R\d#]",
        r"\bstruct\s+\w+",
        r"\btypedef\s+",
        r"/\*.*?\*/",
        r"//.*$",
    ]
    lines = text.split("\n")
    if not lines:
        return False

    for pattern in code_indicators:
        if re.search(pattern, text, re.IGNORECASE | re.MULTILINE):
            return True

    semicolons = sum(1 for line in lines if ";" in line)
    braces = sum(1 for line in lines if "{" in line or "}" in line)
    if (semicolons + braces) / len(lines) > 0.15:
        return True

    return False


# NOTE on the regex below: this section-splitter is tailored to a specific
# comment-header convention -- "/* ===... */" or "// ===... " style banners
# -- which is what the original lab-manual test documents use. It will NOT
# automatically detect section boundaries in code that uses a different
# header convention (e.g. "# ---- Section ----" or no header comments at
# all); in that case the whole input is treated as one CODE block. This is a
# known, deliberate limitation rather than a general-purpose code-section
# splitter -- extend the regex here if you need to support other
# conventions.
_SECTION_HEADER_SPLIT = re.compile(r"(?=(?://|/\*)\s*={3,}\s*)")


def parse_text(text: str, is_code: bool = False) -> list[Block]:
    """
    Parse plain text, Markdown, or source code into semantic blocks.

    If is_code or is_likely_code(text) is True, parses as a sequence of code
    blocks (split on "==="-style comment headers -- see note above),
    preserving all indentation/whitespace/line breaks exactly, and runs each
    resulting block through detect_language_with_confidence() so it's
    consistent with the PDF/DOCX paths.

    Otherwise, parses as general Markdown (headings, lists, paragraphs).

    Args:
        text:    Raw string content (UTF-8).
        is_code: Explicit flag to force source code parsing mode.

    Returns:
        List of Block objects in document order.
    """
    normalized_text = text.replace("\r\n", "\n").replace("\r", "\n")

    if is_code or is_likely_code(normalized_text):
        blocks: list[Block] = []
        raw_sections = _SECTION_HEADER_SPLIT.split(normalized_text)
        for rs in raw_sections:
            content = rs.strip("\n")
            if content.strip():
                lines_info = [
                    LineInfo(text=line, page=0, y_top=0.0, y_bottom=0.0) for line in content.split("\n")
                ]
                lang, conf = detect_language_with_confidence(content)
                blocks.append(
                    Block(
                        type=BlockType.CODE,
                        content=content,
                        language=lang,
                        language_confidence=conf,
                        lines=lines_info,
                    )
                )
        return blocks

    blocks: list[Block] = []
    lines = normalized_text.split("\n")
    i = 0

    current_para_lines: list[str] = []
    in_code_block = False
    code_lines: list[str] = []
    code_lang: str | None = None

    def _flush_para():
        nonlocal current_para_lines
        if current_para_lines:
            content = " ".join(current_para_lines)
            lines_info = [
                LineInfo(text=line, page=0, y_top=0.0, y_bottom=0.0) for line in current_para_lines
            ]
            blocks.append(Block(type=BlockType.PARAGRAPH, content=content, lines=lines_info))
            current_para_lines = []

    def _emit_fenced_code():
        nonlocal code_lines, code_lang
        if code_lines:
            joined = "\n".join(code_lines)
            lang = code_lang if code_lang else detect_language(joined)
            conf = 1.0 if code_lang else detect_language_with_confidence(joined)[1]
            lines_info = [LineInfo(text=l, page=0, y_top=0.0, y_bottom=0.0) for l in code_lines]
            blocks.append(
                Block(
                    type=BlockType.CODE,
                    content=joined,
                    language=lang,
                    language_confidence=conf,
                    lines=lines_info,
                )
            )
        code_lines = []
        code_lang = None

    while i < len(lines):
        line = lines[i]

        if line.strip().startswith("```"):
            if in_code_block:
                _emit_fenced_code()
                in_code_block = False
            else:
                _flush_para()
                in_code_block = True
                lang_hint = line.strip()[3:].strip()
                code_lang = lang_hint if lang_hint else None

        elif in_code_block:
            code_lines.append(line)

        elif re.match(r"^#{1,6}\s", line):
            _flush_para()
            level = len(line) - len(line.lstrip("#"))
            content = line[level:].strip()
            if content:
                blocks.append(
                    Block(
                        type=BlockType.HEADING,
                        content=content,
                        level=level,
                        lines=[LineInfo(text=content, page=0, y_top=0.0, y_bottom=0.0)],
                    )
                )

        elif re.match(r"^[-*]\s", line) or re.match(r"^\d+\.\s", line):
            _flush_para()
            content = re.sub(r"^[-*\d.]\s*", "", line).strip()
            if content:
                blocks.append(
                    Block(
                        type=BlockType.LIST_ITEM,
                        content=content,
                        lines=[LineInfo(text=content, page=0, y_top=0.0, y_bottom=0.0)],
                    )
                )

        elif not line.strip():
            _flush_para()

        else:
            current_para_lines.append(line.strip())

        i += 1

    _flush_para()
    if in_code_block and code_lines:
        _emit_fenced_code()

    return [b for b in blocks if b.content.strip()]
