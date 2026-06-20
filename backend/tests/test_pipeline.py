import sys
import os
import pytest

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from models import Block, BlockType, LineInfo
from parser import (
    is_code_like_line,
    refine_blocks_line_level,
    detect_language,
    detect_language_with_confidence,
    stitch_cross_page_blocks,
    refine_and_stitch_blocks,
    parse_text,
)

def test_line_level_classification_basic():
    # Code-like lines
    assert is_code_like_line("int main() {") is True
    assert is_code_like_line("    printf(\"hello world\\n\");") is True
    assert is_code_like_line("}") is True
    assert is_code_like_line("MOV R0, #10") is True

    # Prose lines
    assert is_code_like_line("This is the main function of the program.") is False
    assert is_code_like_line("We initialize the registers for execution.") is False


def test_block_splitting_mixed():
    # A block containing both code and prose
    lines = [
        LineInfo(text="First, we include the standard IO header:", page=0, y_top=0.1, y_bottom=0.12),
        LineInfo(text="#include <stdio.h>", page=0, y_top=0.13, y_bottom=0.15),
        LineInfo(text="int main() {", page=0, y_top=0.16, y_bottom=0.18),
        LineInfo(text="    printf(\"hello\");", page=0, y_top=0.19, y_bottom=0.21),
        LineInfo(text="}", page=0, y_top=0.22, y_bottom=0.24),
        LineInfo(text="And then we compile it using gcc.", page=0, y_top=0.25, y_bottom=0.27),
    ]
    block = Block(type=BlockType.PARAGRAPH, content="dummy", lines=lines)
    
    refined = refine_blocks_line_level([block])
    
    # We expect 3 blocks: Paragraph, Code, Paragraph
    assert len(refined) == 3
    assert refined[0].type == BlockType.PARAGRAPH
    assert refined[0].content == "First, we include the standard IO header:"
    
    assert refined[1].type == BlockType.CODE
    assert "#include <stdio.h>" in refined[1].content
    assert "int main() {" in refined[1].content
    
    assert refined[2].type == BlockType.PARAGRAPH
    assert refined[2].content == "And then we compile it using gcc."


def test_cross_page_stitching():
    # Two code blocks on consecutive pages near vertical boundaries
    # Page 0 block near bottom
    lines_a = [
        LineInfo(text="int calculate_sum(int a, int b)", page=0, y_top=0.91, y_bottom=0.93),
        LineInfo(text="{", page=0, y_top=0.94, y_bottom=0.96),
        LineInfo(text="    int result = a + b", page=0, y_top=0.97, y_bottom=0.99), # Open line (no semicolon)
    ]
    block_a = Block(type=BlockType.CODE, content="int calculate_sum(int a, int b)\n{\n    int result = a + b", lines=lines_a)
    
    # Page 1 block near top
    lines_b = [
        LineInfo(text="    return result;", page=1, y_top=0.01, y_bottom=0.03),
        LineInfo(text="}", page=1, y_top=0.04, y_bottom=0.06),
    ]
    block_b = Block(type=BlockType.CODE, content="    return result;\n}", lines=lines_b)
    
    stitched = stitch_cross_page_blocks([block_a, block_b])
    
    # Expect single merged code block
    assert len(stitched) == 1
    assert stitched[0].type == BlockType.CODE
    assert stitched[0].content == "int calculate_sum(int a, int b)\n{\n    int result = a + b\n    return result;\n}"
    assert len(stitched[0].lines) == 5


def test_multi_language_detection():
    # C block
    c_code = """#include <stdio.h>
    int main() {
        printf("sum = %d\\n", 10 + 20);
        return 0;
    }"""
    lang, conf = detect_language_with_confidence(c_code)
    assert lang == "c"
    assert conf > 0.5

    # Python block
    py_code = """def fetch_records(db_conn):
        cursor = db_conn.cursor()
        cursor.execute("SELECT * FROM users")
        return cursor.fetchall()"""
    lang, conf = detect_language_with_confidence(py_code)
    assert lang == "python"
    assert conf > 0.5

    # ARM assembly block
    arm_code = """    AREA reset, CODE, READONLY
        ENTRY
    start
        MOV R0, #12
        LDR R1, =0x20000000
        STR R0, [R1]
        END"""
    lang, conf = detect_language_with_confidence(arm_code)
    assert lang == "assembly"
    assert conf > 0.5


def test_code_line_classification_false_positives():
    assert is_code_like_line("CLO 2: Familiarize with ARM programming modules along with registers, CPSR and Flags.") is False
    assert is_code_like_line("Using Keil software, observe the various registers, dump, CPSR, with a simple ALP programme.") is False
    assert is_code_like_line("PEO-1") is False
    assert is_code_like_line("; repeat till r1 goes 0") is True


def test_user_sanity_checks():
    # 1. Short brace-only lines
    assert is_code_like_line("}") is True
    assert is_code_like_line("};") is True
    assert is_code_like_line("} }") is True
    assert is_code_like_line("{") is True
    assert is_code_like_line("cat") is False

    # 2. detect_language / detect_language_with_confidence are unified
    c_code = "#include <stdio.h>\nint main(){ printf(\"hi\"); return 0; }"
    lang1 = detect_language(c_code)
    lang2, conf2 = detect_language_with_confidence(c_code)
    assert lang1 == lang2
    assert conf2 > 0

    # 3. parse_text routes code through unified language detection
    blocks = parse_text(c_code, is_code=True)
    assert len(blocks) >= 1
    assert blocks[0].language == "c"
    assert blocks[0].language_confidence > 0

    # 4. Cross-page stitching merges a split function
    prev_block = Block(
        type=BlockType.CODE,
        content="int add(int a, int b) {\n    return a",
        lines=[
            LineInfo(text="int add(int a, int b) {", page=0, y_top=0.1, y_bottom=0.2),
            LineInfo(text="    return a", page=0, y_top=0.9, y_bottom=0.95),
        ],
    )
    next_block = Block(
        type=BlockType.CODE,
        content="+ b;\n}",
        lines=[
            LineInfo(text="+ b;", page=1, y_top=0.02, y_bottom=0.05),
            LineInfo(text="}", page=1, y_top=0.06, y_bottom=0.08),
        ],
    )
    result = stitch_cross_page_blocks([prev_block, next_block])
    assert len(result) == 1
    assert "return a" in result[0].content and "+ b;" in result[0].content

    # 5. Cross-page stitching does NOT merge a new function starting on the next page
    prev_block2 = Block(
        type=BlockType.CODE,
        content="    return result;\n}",
        lines=[
            LineInfo(text="    return result;", page=0, y_top=0.8, y_bottom=0.85),
            LineInfo(text="}", page=0, y_top=0.9, y_bottom=0.95),
        ],
    )
    next_block2 = Block(
        type=BlockType.CODE,
        content="int main(void) {\n    return 0;\n}",
        lines=[
            LineInfo(text="int main(void) {", page=1, y_top=0.02, y_bottom=0.05),
            LineInfo(text="    return 0;", page=1, y_top=0.06, y_bottom=0.1),
            LineInfo(text="}", page=1, y_top=0.11, y_bottom=0.14),
        ],
    )
    result2 = stitch_cross_page_blocks([prev_block2, next_block2])
    assert len(result2) == 2


