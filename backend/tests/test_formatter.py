import sys
import os
import pytest

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from formatter import format_code

def test_formatter_c_compact():
    code = """void swap(int* a,int* b)
{
    int temp=*a;
    *a=*b;
    *b=temp;
}"""
    expected = """void swap(int* a,int* b) {
    int temp=*a;
    *a=*b;
    *b=temp;
}"""
    result = format_code(code, "compact", "c")
    assert result == expected

def test_formatter_c_expanded():
    code = """void swap(int* a,int* b) {
    int temp=*a;
    *a=*b;
    *b=temp;
}"""
    expected = """void swap(int* a,int* b)
{
    int temp=*a;
    *a=*b;
    *b=temp;
}"""
    result = format_code(code, "expanded", "c")
    assert result == expected

def test_formatter_else_compact():
    code = """if (x) {
    do_something();
}
else {
    do_nothing();
}"""
    expected = """if (x) {
    do_something();
} else {
    do_nothing();
}"""
    result = format_code(code, "compact", "c")
    assert result == expected

def test_formatter_else_expanded():
    code = """if (x) {
    do_something();
} else {
    do_nothing();
}"""
    expected = """if (x)
{
    do_something();
}
else
{
    do_nothing();
}"""
    result = format_code(code, "expanded", "c")
    assert result == expected

def test_formatter_language_gate():
    assembly_code = """START
        MRS R1,CPSR
        BIC R1,R1,#0x80
        MSR CPSR_C,R1"""
    # Should skip assembly entirely
    assert format_code(assembly_code, "compact", "assembly") == assembly_code
    assert format_code(assembly_code, "compact", "python") == assembly_code

def test_formatter_safety_unbalanced_braces():
    code = """void swap(int* a) {
    int temp = *a;
    // Missing closing brace!"""
    # Should return code untouched due to safety checks
    assert format_code(code, "compact", "c") == code

def test_formatter_idempotency():
    code = """void swap(int* a,int* b)
{
    int temp=*a;
    *a=*b;
    *b=temp;
}"""
    first_pass = format_code(code, "compact", "c")
    second_pass = format_code(first_pass, "compact", "c")
    assert first_pass == second_pass
