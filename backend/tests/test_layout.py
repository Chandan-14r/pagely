import sys
import os
import pytest
from unittest.mock import patch, MagicMock, AsyncMock

# Add backend to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from models import Block, BlockType, PageSize
from layout import fit_and_render, FitError, _compute_params
import layout
from fixer import maybe_fix_blocks
import fitz

# ─────────────────────────────────────────────────────────────────────────────
# 1. Normal Content fitting cleanly
# ─────────────────────────────────────────────────────────────────────────────

def test_normal_fit():
    blocks = [
        Block(type=BlockType.HEADING, content="Normal Document Title", level=1),
        Block(type=BlockType.PARAGRAPH, content="This is normal size content. It should fit easily within the requested page target of 1 page without any severe compression or errors."),
    ]
    
    with patch("layout._render_pdf", side_effect=layout._render_pdf) as mock_render:
        pdf_bytes, actual_pages, warnings = fit_and_render(
            blocks=blocks,
            target_pages=1,
            n_cols=2,
            page_size=PageSize.A4
        )
        
        # Verify that a real doc.build() was executed
        assert mock_render.called
        assert len(pdf_bytes) > 0
        assert actual_pages == 1
        assert len(warnings) == 0  # Should fit comfortably without warnings

# ─────────────────────────────────────────────────────────────────────────────
# 2. No block split across column/page boundary verification
# ─────────────────────────────────────────────────────────────────────────────

def test_no_block_splitting():
    # Construct two large blocks:
    # Column height on A4 is 770pt.
    # Block 1 takes ~450pt.
    # Block 2 takes ~400pt and contains a unique string.
    # They cannot fit together in Column 1 (450 + 400 = 850pt > 770pt).
    # Since Block 2 has a height < 770 * 0.95, it must be wrapped in KeepTogether
    # and pushed entirely to Column 2.
    text1 = "Paragraph one filling up space. " * 75
    text2 = "UniqueBlockTwoPhrase Paragraph two filling up space. " * 20


    blocks = [
        Block(type=BlockType.PARAGRAPH, content=text1),
        Block(type=BlockType.PARAGRAPH, content=text2),
    ]

    # Fit into 1 page, 2 columns
    pdf_bytes, actual_pages, warnings = fit_and_render(
        blocks=blocks,
        target_pages=1,
        n_cols=2,
        page_size=PageSize.A4
    )

    assert actual_pages == 1

    # Open PDF with PyMuPDF and extract text blocks/spans
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    page = doc[0]
    
    found_spans = []
    page_dict = page.get_text("dict")
    for block in page_dict.get("blocks", []):
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                if "UniqueBlockTwoPhrase" in span["text"]:
                    found_spans.append(span)

    assert len(found_spans) > 0, "Unique block two content not found in PDF!"
    
    # Verify coordinates: Column 1 ends at x ≈ 300. Column 2 starts at x ≈ 318.
    # If the block was pushed completely, all spans containing Block 2 text must be x > 300.
    for span in found_spans:
        x0, y0, x1, y1 = span["bbox"]
        assert x0 > 300, f"Block 2 was partially split or started in Column 1! x0={x0}"

# ─────────────────────────────────────────────────────────────────────────────
# 3. Impossible-fit raises FitError with right min_pages
# ─────────────────────────────────────────────────────────────────────────────

def test_impossible_fit_raises_error():
    # Replicate blocks many times to guarantee it cannot fit into 1 page
    text = "Lorem ipsum dolor sit amet, consectetur adipiscing elit. " * 30
    blocks = [Block(type=BlockType.PARAGRAPH, content=text)] * 50

    with pytest.raises(FitError) as exc_info:
        fit_and_render(
            blocks=blocks,
            target_pages=1,
            n_cols=2,
            page_size=PageSize.A4
        )
    
    # Assert correct min_pages recommendation (> 1)
    assert exc_info.value.min_pages > 1

# ─────────────────────────────────────────────────────────────────────────────
# 4. Code block minimum font size floor is enforced separately
# ─────────────────────────────────────────────────────────────────────────────

def test_code_block_min_font():
    # Make a document requiring heavy compression.
    # Code blocks should hit their floor (MIN_CODE = 6.0) and stay there,
    # while body blocks can shrink further down to 5.0 if necessary.
    blocks = [
        Block(type=BlockType.CODE, content="def main():\n    pass\n" * 15, language="python"),
        Block(type=BlockType.PARAGRAPH, content="Heavy body text paragraph. " * 200),
    ]

    with patch("layout._render_pdf", side_effect=layout._render_pdf) as mock_render:
        try:
            fit_and_render(
                blocks=blocks,
                target_pages=1,
                n_cols=1,
                page_size=PageSize.A4
            )
        except FitError:
            pass  # It's fine if it raises FitError, we only want to check the parameters before it failed or when rendering

        assert mock_render.called
        # Check argument c passed to _render_pdf.
        # We check the last call args
        args = mock_render.call_args[0]
        best_c = args[1]
        margin = args[5]
        
        # Calculate params at best_c
        params = _compute_params(best_c, margin)
        
        # If best_c is large, verify that code size stays above or at 6.0
        # while body size goes lower than code size
        assert params["code_size"] >= 6.0
        if best_c > 0.8:
            assert params["body_size"] < params["code_size"]

# ─────────────────────────────────────────────────────────────────────────────
# 5. Gemini corrected text effects on fitting algorithm
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.anyio
async def test_gemini_fix_fitting():
    # Set mock api key
    os.environ["GEMINI_API_KEY"] = "mock_key"
    
    # Create small block
    blocks = [Block(type=BlockType.PARAGRAPH, content="Original short text.")]
    
    # Mock model.generate_content_async to return a corrected text with a unique word
    mock_response = MagicMock()
    mock_response.text = "This is a corrected text containing MockedGeminiCorrectedText."
    
    with patch("google.generativeai.GenerativeModel.generate_content_async", return_value=mock_response) as mock_gen:
        # Run maybe_fix_blocks to simulate fixer stage
        corrected_blocks = await maybe_fix_blocks(blocks)
        
        # Verify the text was updated
        assert "MockedGeminiCorrectedText" in corrected_blocks[0].content
        
        # Run the fitting on corrected blocks
        pdf_bytes, actual_pages, warnings = fit_and_render(
            blocks=corrected_blocks,
            target_pages=1,
            n_cols=2,
            page_size=PageSize.A4
        )
        
        # Verify that the generated PDF contains the corrected text
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        page_text = doc[0].get_text()
        assert "MockedGeminiCorrectedText" in page_text
        assert "Original short text" not in page_text


# ─────────────────────────────────────────────────────────────────────────────
# 6. Parser Code Heuristics & Indentation Preservation
# ─────────────────────────────────────────────────────────────────────────────

def test_is_likely_code_heuristic():
    from parser import is_likely_code, parse_text
    
    c_code = """
    #include <stdint.h>
    void swap(int* a, int* b) {
        int temp = *a;
        *a = *b;
        *b = temp;
    }
    """
    
    asm_code = """
    START
            MRS R1,CPSR
            BIC R1,R1,#0x80
            MSR CPSR_C,R1
    STOP    B STOP
    """
    
    plain_text = """
    Hello, this is just a normal paragraph describing the sorting algorithm.
    It does not contain any compiler instructions or braces.
    """
    
    assert is_likely_code(c_code) is True
    assert is_likely_code(asm_code) is True
    assert is_likely_code(plain_text) is False
    
    # Verify that parse_text classifies C code as BlockType.CODE
    blocks = parse_text(c_code)
    assert len(blocks) > 0
    assert all(b.type == BlockType.CODE for b in blocks)
    
    # Verify that indentation is preserved exactly
    assert "    int temp = *a;" in blocks[0].content


def test_token_based_wrapping():
    from layout import _wrap_code_line, TokenSplitException
    font_name = 'Courier-Bold'
    font_size = 8.5
    
    # Under standard wrapping with maxWidth = 100 pt, 'reset,CODE,READONLY' (width 96.9 pt) fits on one line.
    # But if we force a smaller maxWidth = 50 pt, it must wrap.
    # Tokens: 'reset', ',', 'CODE', ',', 'READONLY'.
    # If wrapped at safe boundaries without split, we should get ['reset,', 'CODE,', 'READONLY']
    # which has no identifiers split.
    res = _wrap_code_line("reset,CODE,READONLY", font_name, font_size, 50.0, allow_split=True)
    assert res == ['reset,', 'CODE,', 'READONLY']
    
    # When allow_split=False, if we have an identifier that is too long for the entire width (e.g. width = 30 pt),
    # it must raise TokenSplitException.
    # 'READONLY' has width 8 * 8.5 * 0.6 = 40.8 pt, which is > 30 pt.
    with pytest.raises(TokenSplitException):
        _wrap_code_line("READONLY", font_name, font_size, 30.0, allow_split=False)


