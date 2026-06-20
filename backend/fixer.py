"""
fixer.py — Stub for the AI-powered block fixing step.

Designed with a clean seam so a Gemini API call can be dropped in later
without touching the rest of the pipeline.

When GEMINI_API_KEY is set in the environment and fix_errors is requested
by the user, this module will be the only one that changes.

Future implementation notes:
  - For CODE blocks: detect and fix obvious syntax errors/bugs via Gemini.
  - For PARAGRAPH/HEADING/LIST_ITEM blocks: fix typos and improve grammar.
  - Consider returning a (fixed_block, list_of_changes) tuple to let the
    frontend show a diff of what was corrected.
  - Rate-limit or batch requests to avoid burning API quota on large docs.
"""

import os

from models import Block


import logging

logger = logging.getLogger("pagely.fixer")

_configured_api_key = None

def _get_model(api_key: str) -> "genai.GenerativeModel":
    global _configured_api_key
    import google.generativeai as genai
    if _configured_api_key != api_key:
        genai.configure(api_key=api_key)
        _configured_api_key = api_key
    return genai.GenerativeModel("gemini-1.5-flash")


async def maybe_fix_block(block: Block) -> Block:
    """
    Optionally apply AI-powered error fixing to a single block using Gemini.

    If GEMINI_API_KEY is not set or the API call fails, it falls back to
    the original block content.

    Args:
        block: The Block to (potentially) fix.

    Returns:
        A corrected Block, or the original Block if no fix was applied.
    """
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return block

    # Skip empty or spacer-like blocks
    if not block.content.strip():
        return block

    try:
        model = _get_model(api_key)
        if block.type.value == "code":
            prompt = (
                f"You are a developer assistant. Correct any syntax errors, compiler issues, "
                f"or obvious bugs in the following {block.language or 'code'} snippet. "
                f"Maintain the exact functionality and logic. "
                f"Output ONLY the corrected code snippet. Do NOT wrap the output in markdown code blocks or add explanations.\n\n"
                f"{block.content}"
            )
        else:
            prompt = (
                f"Correct any typographical errors, spelling, punctuation, or grammar mistakes in the following text. "
                f"Maintain the exact meaning and tone. Do NOT rewrite the content. "
                f"Output ONLY the corrected text, with no explanations or metadata.\n\n"
                f"{block.content}"
            )

        response = await model.generate_content_async(prompt)
        fixed_content = response.text.strip()

        if fixed_content:
            if hasattr(block, "model_copy"):
                return block.model_copy(update={"content": fixed_content})
            else:
                return block.copy(update={"content": fixed_content})
    except Exception as e:
        logger.error(f"Gemini API error during block correction: {e}")
        return block

    return block


async def maybe_fix_blocks(blocks: list[Block]) -> list[Block]:
    """
    Apply maybe_fix_block to every block in the document.

    Processes blocks sequentially to respect API rate limits and preserve
    document order.
    """
    return [await maybe_fix_block(b) for b in blocks]

