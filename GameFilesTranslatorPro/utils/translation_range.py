#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pure-Python helpers for translation range resolution and resume-skip logic."""

from __future__ import annotations

from typing import List, Sequence, Tuple

from utils.status import Status, get as get_status, is_source_changed


def resolve_entry_range(
    total_entries: int,
    manual_start: int,
    manual_end: int,
    spn_end_max: int = 999999,
) -> Tuple[int, int]:
    """Convert 1-based UI row bounds `(manual_start, manual_end)` to `[start, end)` indices.

    `manual_end <= 0` or `>= spn_end_max` means "through the last entry".
    """
    n = max(0, int(total_entries))
    if n == 0:
        return 0, 0
    s_val = int(manual_start or 1)
    start = max(0, min(n, s_val - 1)) if s_val > 1 else 0
    e_val = int(manual_end or 0)
    if e_val <= 0 or e_val >= int(spn_end_max):
        end = n
    else:
        end = max(start, min(n, e_val))
    return start, end


def collect_pending_entry_indices(
    entries: Sequence[dict],
    start: int = 0,
    end: int | None = None,
) -> List[int]:
    """Return 0-based indices inside `[start, end)` that still need translation.

    Always skips:
    - entries flagged with `skip_translate` or `Status.SKIP`
    - finalized entries (`✅`, `✅ TM`, `✅ GL`, `edited`, `pasted`) with non-empty translation
    - `source_changed` entries with an existing translation awaiting review
    - pre-translated entries (`Status.NEW` + non-empty translation)
    """
    n = len(entries)
    s = max(0, int(start))
    e = n if end is None else min(n, max(s, int(end)))
    todo: List[int] = []
    for i in range(s, e):
        entry = entries[i]
        if entry.get("skip_translate"):
            continue
        st = get_status(entry)
        if st == Status.SKIP:
            continue
        tr = str(entry.get("translated", "") or "").strip()
        if st.is_final and tr:
            continue
        if is_source_changed(entry) and tr:
            continue
        if st == Status.NEW and tr:
            continue
        todo.append(i)
    return todo
