#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pure-Python helpers for fast table sorting and search match highlighting."""

from __future__ import annotations

from typing import Callable, List, Optional, Sequence, Tuple


STATUS_SORT_RANK = {
    "error": 0,
    "source_changed": 1,
    "fuzzy": 2,
    "pending": 3,
    "edited": 4,
    "pasted": 5,
    "done": 6,
    "skip": 7,
    "new": 8,
}


def find_search_match_spans(text: str, query: str) -> List[Tuple[int, int]]:
    """Return non-overlapping `(start, end)` case-insensitive matches of `query` in `text`."""
    if not text or not query:
        return []
    q = query.strip()
    if not q:
        return []
    hay = text.lower()
    needle = q.lower()
    step = len(needle)
    if step == 0:
        return []
    spans: List[Tuple[int, int]] = []
    pos = 0
    while True:
        idx = hay.find(needle, pos)
        if idx < 0:
            break
        spans.append((idx, idx + step))
        pos = idx + step
    return spans


def elide_around_match(
    text: str,
    match_start: int,
    match_end: int,
    measure_fn: Callable[[str], int | float],
    max_width: int,
) -> str:
    """Slice `text` with ellipsis so `[match_start:match_end]` fits visibly within `max_width`."""
    if not text or max_width <= 0:
        return text
    if measure_fn(text) <= max_width:
        return text
    ell = "…"
    n = len(text)
    s = max(0, min(match_start, n))
    e = max(s, min(match_end, n))
    left = max(0, s - 12)
    right = min(n, e + 24)
    # Expand right then left if room remains; shrink left/right if too wide
    while True:
        prefix = ell if left > 0 else ""
        suffix = ell if right < n else ""
        cand = prefix + text[left:right] + suffix
        if measure_fn(cand) <= max_width:
            # Try expanding slightly to use available cell width
            grew = False
            if right < n:
                test = prefix + text[left:min(n, right + 6)] + (ell if right + 6 < n else "")
                if measure_fn(test) <= max_width:
                    right = min(n, right + 6)
                    grew = True
            if left > 0 and not grew:
                test = (ell if left - 4 > 0 else "") + text[max(0, left - 4):right] + suffix
                if measure_fn(test) <= max_width:
                    left = max(0, left - 4)
                    grew = True
            if not grew:
                return cand
        else:
            if right > e + 2:
                right = max(e, right - max(1, (right - e) // 2))
            elif left < s:
                left = min(s, left + max(1, (s - left) // 2))
            else:
                # Even match itself exceeds max_width; trim cleanly with ellipses
                return (ell if left > 0 else "") + text[s:e] + (ell if e < n else "")


def next_sort_state(
    cur_col: Optional[int], cur_desc: bool, clicked_col: int
) -> Tuple[Optional[int], bool]:
    """3-state header click cycle: None -> Ascending -> Descending -> None."""
    if cur_col != clicked_col:
        return int(clicked_col), False
    if not cur_desc:
        return int(clicked_col), True
    return None, False


def sort_visible_indices(
    visible: Sequence[int],
    all_rows: Sequence[dict],
    entries: Sequence[dict],
    col: Optional[int],
    desc: bool,
    status_key_fn: Callable[[object], str],
    is_translating: bool = False,
) -> List[int]:
    """Sort visible `_all_rows` indices quickly without copying model data."""
    vis = list(visible)
    if col is None or len(vis) <= 1:
        if col is None:
            vis.sort()
        return vis

    if col == 0:
        vis.sort(reverse=bool(desc))
        return vis

    n_entries = len(entries)
    if col == 1:
        vis.sort(
            key=lambda ri: (all_rows[ri].get("key") or "").casefold(),
            reverse=bool(desc),
        )
        return vis

    if col == 2:
        vis.sort(
            key=lambda ri: (all_rows[ri].get("value") or "").casefold(),
            reverse=bool(desc),
        )
        return vis

    if col == 3:
        non_empty = []
        empty = []
        for ri in vis:
            eidx = all_rows[ri].get("entry_idx")
            tr = entries[eidx].get("translated", "") if (eidx is not None and 0 <= eidx < n_entries) else ""
            ts = tr if isinstance(tr, str) else str(tr or "")
            if ts.strip():
                non_empty.append((ts.casefold(), ri))
            else:
                empty.append(ri)
        non_empty.sort(key=lambda pair: pair[0], reverse=bool(desc))
        return [ri for _, ri in non_empty] + empty

    if col == 4:
        def _status_rank(ri: int) -> Tuple[int, int]:
            eidx = all_rows[ri].get("entry_idx")
            if eidx is None or not (0 <= eidx < n_entries):
                return (99, ri)
            e = entries[eidx]
            if e.get("old_value") or str(e.get("status", "") or "").startswith(("🔶 تغيّر", "⚠️")):
                return (STATUS_SORT_RANK["source_changed"], ri)
            st = e.get("status", "...")
            tr = e.get("translated", "")
            stk = status_key_fn(st)
            if stk == "pending" and not (tr if isinstance(tr, str) else str(tr or "")).strip() and not is_translating:
                stk = "new"
            return (STATUS_SORT_RANK.get(stk, 50), ri)

        vis.sort(key=_status_rank, reverse=bool(desc))
        return vis

    return vis
