#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pure-Python helpers for inline table editing, multi-line normalization, and geometry."""

from __future__ import annotations

import re
from typing import Callable, Optional, Tuple


_BIDI_DEFAULT_RE = re.compile(
    "[\u200F\u200E\u202A-\u202E\u2066-\u2069\u200B\u200C\u200D\uFEFF\u061C]"
)


def is_rtl_text(text: str, limit: int = 300) -> bool:
    """Detect Arabic/Hebrew RTL characters within `limit` chars (avoids long-prefix bias)."""
    if not text:
        return False
    for ch in text[:limit]:
        if "\u0600" <= ch <= "\u06FF" or "\u0590" <= ch <= "\u05FF" or "\u0750" <= ch <= "\u077F":
            return True
    return False


def to_inline_edit_text(stored: str) -> str:
    """Convert stored escaped newlines (\\n / \\r\\n) to real newlines for comfortable editing."""
    if not stored:
        return ""
    return (
        str(stored)
        .replace("\\r\\n", "\n")
        .replace("\\r", "\n")
        .replace("\\n", "\n")
    )


def from_inline_edit_text(
    edited: str,
    original_value: str,
    strip_bidi_fn: Optional[Callable[[str], str]] = None,
) -> Tuple[str, str]:
    """Normalize inline-edited text back to storage format and return `(text, status)`.

    • Strips invisible BiDi marks.
    • Converts real newlines back to literal `\\n`.
    • Preserves leading/trailing spaces of `original_value` when non-empty.
    • If cleared to empty (and original wasn't pure whitespace), resets to `("", "...")`.
    """
    raw = str(edited or "")
    raw = strip_bidi_fn(raw) if strip_bidi_fn is not None else _BIDI_DEFAULT_RE.sub("", raw)
    orig = str(original_value or "")
    if not raw.strip():
        if orig and not orig.strip():
            return orig, "edited"
        return "", "..."
    core = raw.strip().replace("\r\n", "\\n").replace("\r", "\\n").replace("\n", "\\n")
    lead = len(orig) - len(orig.lstrip())
    trail = len(orig) - len(orig.rstrip())
    res = core
    if lead > 0:
        res = orig[:lead] + res
    if trail > 0:
        res = res + orig[-trail:]
    return res, "edited"


def calc_inline_editor_rect(
    cell_x: int,
    cell_y: int,
    cell_w: int,
    cell_h: int,
    vp_h: int,
    visual_lines: int,
    line_h: int,
    padding: int = 12,
    max_lines: int = 5,
) -> Tuple[int, int, int, int]:
    """Compute bounded `(x, y, w, h)` for a multi-line inline cell editor inside the table viewport."""
    lines = max(1, min(int(max_lines), int(visual_lines or 1)))
    lh = max(14, int(line_h or 18))
    target_h = max(int(cell_h), lines * lh + int(padding))
    if vp_h > 0:
        target_h = min(target_h, vp_h)
    y = int(cell_y)
    if vp_h > 0 and y + target_h > vp_h:
        y = max(0, vp_h - target_h)
    return int(cell_x), y, max(40, int(cell_w)), target_h


def inline_tag_diff(source_value: str, current_edit_text: str):
    """Compare inline tags between source entry value and live inline-editor text."""
    from translation_engine import inline_tags as _IT
    return _IT.diff_tags(to_inline_edit_text(source_value or ""), str(current_edit_text or ""))
