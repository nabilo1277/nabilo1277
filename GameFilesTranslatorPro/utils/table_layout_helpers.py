#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pure-Python helpers for persisting and computing responsive table column widths."""

from __future__ import annotations

from typing import Any, Tuple


DEFAULT_KEY_W = 170
DEFAULT_ORIG_RATIO = 0.50
MIN_KEY_W = 80
MAX_KEY_W = 480
MIN_TEXT_W = 120
MIN_RATIO = 0.20
MAX_RATIO = 0.80


def clamp_key_width(value: Any, default: int = DEFAULT_KEY_W) -> int:
    try:
        w = int(round(float(value)))
    except (TypeError, ValueError):
        w = int(default)
    return max(MIN_KEY_W, min(MAX_KEY_W, w))


def clamp_orig_ratio(value: Any, default: float = DEFAULT_ORIG_RATIO) -> float:
    try:
        r = float(value)
    except (TypeError, ValueError):
        r = float(default)
    if r != r:  # NaN guard
        r = float(default)
    return max(MIN_RATIO, min(MAX_RATIO, r))


def parse_table_layout(raw: Any, default_key_w: int = DEFAULT_KEY_W) -> Tuple[int, float]:
    """Read `{"key_width": int, "orig_ratio": float}` safely from config."""
    if not isinstance(raw, dict):
        return clamp_key_width(default_key_w, default_key_w), DEFAULT_ORIG_RATIO
    key_w = clamp_key_width(raw.get("key_width", default_key_w), default_key_w)
    ratio = clamp_orig_ratio(raw.get("orig_ratio", DEFAULT_ORIG_RATIO), DEFAULT_ORIG_RATIO)
    return key_w, ratio


def ratio_from_drag(orig_w: int, trans_w: int) -> float:
    """Compute bounded Original/(Original+Translation) ratio from live column widths."""
    o = max(0, int(orig_w or 0))
    t = max(0, int(trans_w or 0))
    total = o + t
    if total <= 0:
        return DEFAULT_ORIG_RATIO
    return clamp_orig_ratio(o / total)


def compute_column_widths(
    viewport_w: int,
    col0_w: int,
    col4_w: int,
    key_visible: bool,
    saved_key_w: int,
    orig_ratio: float,
) -> Tuple[int, int, int]:
    """Compute `(key_w, orig_w, trans_w)` given table viewport width and fixed edge columns."""
    vp = max(0, int(viewport_w or 0))
    avail = max(0, vp - max(0, int(col0_w or 0)) - max(0, int(col4_w or 0)))

    if key_visible:
        key_w = clamp_key_width(saved_key_w)
        if avail > 0:
            max_k = max(MIN_KEY_W, avail - 2 * MIN_TEXT_W)
            key_w = min(key_w, max_k)
        flex = max(0, avail - key_w)
    else:
        key_w = 0
        flex = avail

    ratio = clamp_orig_ratio(orig_ratio)
    orig_w = int(round(flex * ratio))
    if flex >= 2 * MIN_TEXT_W:
        orig_w = max(MIN_TEXT_W, min(flex - MIN_TEXT_W, orig_w))
    trans_w = max(0, flex - orig_w)
    return key_w, orig_w, trans_w
