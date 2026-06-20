"""
models.py — Pydantic data models for Pagely.

Defines the core data structures shared between the parser, layout engine,
and API layer. Keeping them in one module makes it easy to evolve the schema
without circular imports.
"""

from pydantic import BaseModel, Field
from typing import Literal, Optional
from enum import Enum


class BlockType(str, Enum):
    """Semantic type of a parsed document block."""
    HEADING   = "heading"
    PARAGRAPH = "paragraph"
    CODE      = "code"
    LIST_ITEM = "list_item"
    HR        = "hr"


class LineInfo(BaseModel):
    """Line-level metadata for code extraction and cross-page stitching."""
    text: str
    page: int
    y_top: float
    y_bottom: float
    is_code_like: bool = False


class Block(BaseModel):
    """
    A single semantic unit of content extracted from the source document.

    Attributes:
        type:     Semantic role of the block (heading, paragraph, etc.)
        content:  Raw text content of the block.
        level:    Heading level 1-6 (only meaningful when type == HEADING).
        language: Optional programming language hint for CODE blocks.
        lines:    Optional line-level metadata list.
    """
    type:     BlockType
    content:  str
    level:    int            = Field(default=1, ge=1, le=6)   # 1-6 for headings
    language: Optional[str] = None
    language_confidence: Optional[float] = None
    label:    Optional[str] = None
    lines:    list[LineInfo] = Field(default_factory=list)


class PageSize(str, Enum):
    """Supported output page sizes."""
    A4     = "A4"
    LETTER = "Letter"


class ErrorDetail(BaseModel):
    """
    Structured error payload returned by the API on processing failures.

    Attributes:
        error:      Human-readable error message.
        error_type: Machine-readable category: "FitError" | "ParseError" | "ValidationError"
        min_pages:  For FitError, the minimum achievable page count (for one-click retry).
        details:    Optional additional context or stack trace excerpt.
    """
    error:      str
    error_type: str          # "FitError" | "ParseError" | "ValidationError"
    min_pages:  Optional[int] = None
    details:    Optional[str] = None
