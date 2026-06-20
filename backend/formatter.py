"""
formatter.py — Idempotent code style formatter for Pagely.

Supports compact (K&R) and expanded (Allman) brace placement styles
for C, C++, Java, JavaScript, and TypeScript.
"""

import re

# Brace-based C-like languages that are supported by the formatter
BRACE_LANGUAGES = {"c", "cpp", "java", "javascript", "typescript"}


def split_code_and_literals(code: str) -> list[tuple[str, str]]:
    """
    Split code text into C-style segments of code vs. comment/string literals.
    This guarantees we never touch or alter braces inside strings/comments.
    """
    segments = []
    current = []
    i = 0
    n = len(code)

    while i < n:
        # Single-line comment
        if code[i:i+2] == "//":
            if current:
                segments.append(("code", "".join(current)))
                current = []
            start = i
            i += 2
            while i < n and code[i] != '\n':
                i += 1
            segments.append(("comment", code[start:i]))
        # Multi-line C-style comment
        elif code[i:i+2] == "/*":
            if current:
                segments.append(("code", "".join(current)))
                current = []
            start = i
            i += 2
            while i < n - 1 and code[i:i+2] != "*/":
                i += 1
            if i < n:
                i += 2
            else:
                i = n
            segments.append(("comment", code[start:i]))
        # Double-quoted string
        elif code[i] == '"':
            if current:
                segments.append(("code", "".join(current)))
                current = []
            start = i
            i += 1
            while i < n and code[i] != '"':
                if code[i] == '\\' and i + 1 < n:
                    i += 2
                else:
                    i += 1
            if i < n:
                i += 1
            segments.append(("string", code[start:i]))
        # Single-quoted string
        elif code[i] == "'":
            if current:
                segments.append(("code", "".join(current)))
                current = []
            start = i
            i += 1
            while i < n and code[i] != "'":
                if code[i] == '\\' and i + 1 < n:
                    i += 2
                else:
                    i += 1
            if i < n:
                i += 1
            segments.append(("string", code[start:i]))
        # Backtick template literal (JS/TS)
        elif code[i] == '`':
            if current:
                segments.append(("code", "".join(current)))
                current = []
            start = i
            i += 1
            while i < n and code[i] != '`':
                if code[i] == '\\' and i + 1 < n:
                    i += 2
                else:
                    i += 1
            if i < n:
                i += 1
            segments.append(("string", code[start:i]))
        else:
            current.append(code[i])
            i += 1

    if current:
        segments.append(("code", "".join(current)))

    return segments


def code_to_lines(code: str) -> list[list[tuple[str, str]]]:
    """Parse code text into lines, where each line is a list of segments."""
    segments = split_code_and_literals(code)
    lines = [[]]
    for seg_type, seg_text in segments:
        parts = seg_text.split('\n')
        for idx, part in enumerate(parts):
            if idx > 0:
                lines.append([])
            if part:
                lines[-1].append((seg_type, part))
    return lines


def lines_to_code(lines: list[list[tuple[str, str]]]) -> str:
    """Reconstruct code text from line segment structures."""
    line_strs = []
    for line in lines:
        line_strs.append("".join(text for _, text in line))
    return "\n".join(line_strs)


def get_line_code(line: list[tuple[str, str]]) -> str:
    """Extract code segment characters on the line and strip outer spaces."""
    return "".join(text for t, text in line if t == "code").strip()


def is_blank_line(line: list[tuple[str, str]]) -> bool:
    """Return True if the line has no code and no comments/strings."""
    return all(not text.strip() for _, text in line)


def apply_compact_braces(lines: list[list[tuple[str, str]]]) -> list[list[tuple[str, str]]]:
    """Format brace placement using compact K&R style."""
    formatted_lines = []
    for line in lines:
        if not formatted_lines:
            formatted_lines.append(line)
            continue

        line_code = get_line_code(line)
        # Move opening { to the preceding code line
        if line_code == "{":
            last_idx = len(formatted_lines) - 1
            while last_idx >= 0 and is_blank_line(formatted_lines[last_idx]):
                last_idx -= 1

            if last_idx >= 0:
                prev_line = formatted_lines[last_idx]
                code_indices = [idx for idx, (t, _) in enumerate(prev_line) if t == "code"]
                if code_indices:
                    last_code_idx = code_indices[-1]
                    t, txt = prev_line[last_code_idx]
                    prev_line[last_code_idx] = (t, txt.rstrip() + " {")
                    formatted_lines = formatted_lines[:last_idx + 1]
                    continue

        # Merge } and else/catch on the same line
        if (line_code.startswith("else") or line_code.startswith("catch")) and formatted_lines:
            last_idx = len(formatted_lines) - 1
            while last_idx >= 0 and is_blank_line(formatted_lines[last_idx]):
                last_idx -= 1

            if last_idx >= 0:
                prev_line = formatted_lines[last_idx]
                if get_line_code(prev_line).endswith("}"):
                    code_indices = [idx for idx, (t, _) in enumerate(prev_line) if t == "code"]
                    if code_indices:
                        last_code_idx = code_indices[-1]
                        t, txt = prev_line[last_code_idx]
                        prev_line[last_code_idx] = (t, txt.rstrip() + " ")

                        current_segs = list(line)
                        if current_segs and current_segs[0][0] == "code":
                            current_segs[0] = (current_segs[0][0], current_segs[0][1].lstrip())

                        prev_line.extend(current_segs)
                        formatted_lines = formatted_lines[:last_idx + 1]
                        continue

        formatted_lines.append(line)
    return formatted_lines


def apply_expanded_braces(lines: list[list[tuple[str, str]]]) -> list[list[tuple[str, str]]]:
    """Format brace placement using expanded Allman style."""
    expanded_lines = []
    for line in lines:
        line_code = get_line_code(line)

        # Split } else/catch into separate lines
        if line_code.startswith("}") and any(line_code.startswith(f"}} {k}") or line_code == f"}}{k}" for k in ["else", "catch"]):
            code_indices = [idx for idx, (t, _) in enumerate(line) if t == "code"]
            if code_indices:
                first_code_idx = code_indices[0]
                t, txt = line[first_code_idx]
                brace_pos = txt.find("}")
                if brace_pos != -1:
                    first_part = txt[:brace_pos + 1]
                    second_part = txt[brace_pos + 1:]

                    new_first_line = []
                    new_second_line = []

                    for idx, seg in enumerate(line):
                        if idx == first_code_idx:
                            if first_part.strip():
                                new_first_line.append((seg[0], first_part))
                            if second_part.strip():
                                new_second_line.append((seg[0], second_part))
                        elif idx < first_code_idx:
                            new_first_line.append(seg)
                        else:
                            new_second_line.append(seg)

                    if new_first_line:
                        expanded_lines.extend(apply_expanded_braces([new_first_line]))
                    if new_second_line:
                        expanded_lines.extend(apply_expanded_braces([new_second_line]))
                    continue

        # Split trailing opening { to its own line
        if line_code.endswith("{") and line_code != "{":
            code_indices = [idx for idx, (t, _) in enumerate(line) if t == "code"]
            if code_indices:
                last_code_idx = code_indices[-1]
                t, txt = line[last_code_idx]

                new_first_line = []
                for idx, seg in enumerate(line):
                    if idx == last_code_idx:
                        stripped_txt = seg[1].rstrip()
                        if stripped_txt.endswith("{"):
                            stripped_txt = stripped_txt[:-1].rstrip()
                        new_first_line.append((seg[0], stripped_txt))
                    else:
                        new_first_line.append(seg)

                expanded_lines.extend(apply_expanded_braces([new_first_line]))
                expanded_lines.append([("code", "{")])
                continue

        expanded_lines.append(line)
    return expanded_lines


def reindent_lines(lines: list[list[tuple[str, str]]]) -> list[list[tuple[str, str]]]:
    """Re-indent lines based on brace nesting depths (4 spaces per level)."""
    reindented = []
    current_depth = 0
    for line in lines:
        if is_blank_line(line):
            reindented.append(line)
            continue

        opens = sum(text.count('{') for t, text in line if t == "code")
        closes = sum(text.count('}') for t, text in line if t == "code")
        starts_with_close = get_line_code(line).startswith("}")

        line_depth = current_depth
        if starts_with_close:
            line_depth = max(0, current_depth - closes)

        current_depth = max(0, current_depth + opens - closes)
        indent_str = " " * (line_depth * 4)

        new_line = []
        if line:
            first_t, first_txt = line[0]
            if first_t == "code":
                new_txt = indent_str + first_txt.lstrip()
                new_line.append((first_t, new_txt))
            else:
                new_line.append(("code", indent_str))
                new_line.append((first_t, first_txt))
            new_line.extend(line[1:])
            reindented.append(new_line)
        else:
            reindented.append(line)
    return reindented


def collapse_blank_lines(lines: list[list[tuple[str, str]]]) -> list[list[tuple[str, str]]]:
    """Remove consecutive empty lines inside code blocks (max 1 blank line)."""
    collapsed = []
    prev_was_blank = False
    for line in lines:
        is_blank = is_blank_line(line)
        if is_blank:
            if not prev_was_blank:
                collapsed.append(line)
                prev_was_blank = True
        else:
            collapsed.append(line)
            prev_was_blank = False
    return collapsed


def get_non_whitespace_tokens(text: str) -> list[str]:
    """Extract non-whitespace string sequences."""
    return re.findall(r'\S+', text)


def format_code(code: str, style: str, language: str | None = None) -> str:
    """
    Format curly braces and indentation for C-like languages.
    Idempotent and pure. Returns code untouched if safety checks fail.
    """
    if not code.strip():
        return code

    # Language gate: skip formatting for non-brace languages
    if language is not None and language.lower() not in BRACE_LANGUAGES:
        return code

    # Snippet gate: skip if it doesn't contain braces
    if "{" not in code or "}" not in code:
        return code

    # Safety checks: track brace count and tokens before formatting
    original_opens = code.count('{')
    original_closes = code.count('}')
    original_tokens = get_non_whitespace_tokens(code)

    try:
        lines = code_to_lines(code)
        if style == "compact":
            lines = apply_compact_braces(lines)
            lines = collapse_blank_lines(lines)
        elif style == "expanded":
            lines = apply_expanded_braces(lines)
            lines = collapse_blank_lines(lines)
        else:
            return code

        lines = reindent_lines(lines)
        formatted = lines_to_code(lines)

        # Safety rails: assert braces and token integrity
        if formatted.count('{') != original_opens or formatted.count('}') != original_closes:
            return code

        formatted_tokens = get_non_whitespace_tokens(formatted)
        if not original_tokens or not formatted_tokens:
            return code

        if original_tokens[0] != formatted_tokens[0] or original_tokens[-1] != formatted_tokens[-1]:
            return code

        return formatted

    except Exception:
        # In case of any unexpected failures, return original code to ensure zero corruption
        return code
