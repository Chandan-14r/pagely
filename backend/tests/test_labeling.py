import sys
import os
import pytest

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from models import Block, BlockType, LineInfo
from parser import (
    clean_label,
    extract_first_signature,
    label_code_blocks,
    parse_text,
)

def test_clean_label():
    assert clean_label("/* ===== 7. BUBBLE SORT ===== */") == "7. BUBBLE SORT"
    assert clean_label("// Function to swap two integers") == "Function to swap two integers"
    assert clean_label("# Bubble Sort") == "Bubble Sort"
    assert clean_label("; hello world") == "hello world"
    assert clean_label("Normal Heading text") == "Normal Heading text"


def test_extract_first_signature():
    # Python
    assert extract_first_signature("def add_numbers(x, y):\n    return x + y", "python") == "def add_numbers(x, y)"
    assert extract_first_signature("class DatabaseConnector:\n    def __init__(self):", "python") == "class DatabaseConnector"
    
    # C/C++
    assert extract_first_signature("void swap(int* a, int* b) {\n    int t = *a;\n}", "c") == "void swap(int* a, int* b)"
    assert extract_first_signature("int main(void) { return 0; }", "c") == "int main(void)"

    # JS/TS
    assert extract_first_signature("function solve() {\n}", "javascript") == "function solve()"
    assert extract_first_signature("const calculate = (val) => val * 2;", "javascript") == "const calculate = (...)"

    # Assembly
    assert extract_first_signature(" AREA MULTIPLY, CODE, READONLY\nSTART PROC", "assembly") == "AREA MULTIPLY"
    assert extract_first_signature("start PROC\n    MOV R0, #1", "assembly") == "start"
    assert extract_first_signature("my_label:\n    ADD R1, R2", "assembly") == "my_label"


def test_labeling_priority_flow():
    # Setup blocks:
    # Block 0: Heading block
    # Block 1: Code block (should consume Block 0)
    # Block 2: Paragraph block (long)
    # Block 3: Paragraph block (short comment)
    # Block 4: Code block (should consume Block 3)
    # Block 5: Code block (no preceding comment, has signature)
    # Block 6: Code block (no preceding comment, no signature)
    
    blocks = [
        Block(type=BlockType.HEADING, content="Bubble Sort Implementation", level=2),
        Block(type=BlockType.CODE, content="void bubbleSort(int arr[]) {\n}", language="c"),
        Block(type=BlockType.PARAGRAPH, content="This is a long paragraph block that should not be consumed as a label because it has too many words. " * 5),
        Block(type=BlockType.PARAGRAPH, content="// Quick helper for printing"),
        Block(type=BlockType.CODE, content="void printArray(int arr[]) {\n}", language="c"),
        Block(type=BlockType.CODE, content="int add(int a, int b) {\n}", language="c"),
        Block(type=BlockType.CODE, content="x = 10\ny = 20\nprint(x + y)", language="python"),
    ]
    
    labeled = label_code_blocks(blocks)
    
    # original blocks count: 7. Block 0 and Block 3 are consumed, so final count should be 5
    assert len(labeled) == 5
    
    # 1st code block: consumed heading "Bubble Sort Implementation"
    assert labeled[0].type == BlockType.CODE
    assert labeled[0].label == "Bubble Sort Implementation"
    
    # 2nd block: the long paragraph (Block 2)
    assert labeled[1].type == BlockType.PARAGRAPH
    
    # 3rd block (2nd code block): consumed short comment "Quick helper for printing"
    assert labeled[2].type == BlockType.CODE
    assert labeled[2].label == "Quick helper for printing"
    
    # 4th block (3rd code block): signature extracted "int add(int a, int b)"
    assert labeled[3].type == BlockType.CODE
    assert labeled[3].label == "int add(int a, int b)"
    
    # 5th block (4th code block): fallback numbering (since no comment and no signature in simple python statements)
    assert labeled[4].type == BlockType.CODE
    assert labeled[4].label == "Code Block 4"


def test_plain_python_file_no_comments():
    # A plain Python file with multiple functions and no comments
    file_content = """def calculate_area(width, height):
    return width * height

def calculate_perimeter(width, height):
    return 2 * (width + height)

class Shape:
    def __init__(self, name):
        self.name = name
"""
    # Parse as code
    blocks = parse_text(file_content, is_code=True)
    
    # Refine and stitch (which runs labeling)
    from parser import refine_and_stitch_blocks
    processed = refine_and_stitch_blocks(blocks)
    
    # Verify each block got a correct label from its signature
    assert len(processed) == 3
    assert processed[0].type == BlockType.CODE
    assert processed[0].label == "def calculate_area(width, height)"
    assert processed[1].type == BlockType.CODE
    assert processed[1].label == "def calculate_perimeter(width, height)"
    assert processed[2].type == BlockType.CODE
    assert processed[2].label == "class Shape"
