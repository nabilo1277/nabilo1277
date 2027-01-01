#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""In-file deduplication planning and propagation helpers (pure Python, no Qt)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Sequence, Tuple

from utils.status import Status, get as get_status, is_source_changed

_REUSABLE_STATUSES = (Status.DONE, Status.EDITED, Status.PASTED)
_PROPAGATE_RUN_STATUSES = {"✅", "✅ TM", "⏭️"}


@dataclass
class DedupePlan:
    leader_indices: List[int]
    followers: Dict[int, List[int]] = field(default_factory=dict)
    prefilled_indices: List[int] = field(default_factory=list)
    total_pending: int = 0

    @property
    def unique_to_translate(self) -> int:
        return len(self.leader_indices)

    @property
    def saved_duplicates(self) -> int:
        return max(0, self.total_pending - len(self.leader_indices))


def _matches_key_prefix(entry: dict, key_prefixes: Tuple[str, ...]) -> bool:
    if not key_prefixes:
        return False
    key = str(entry.get("key", "") or "")
    return bool(key) and any(key.startswith(p) for p in key_prefixes if p)


def _collect_existing_translations(
    entries: Sequence[dict],
    key_prefixes: Tuple[str, ...],
) -> Dict[str, str]:
    """Build exact value -> translated map from already-finished rows."""
    known: Dict[str, str] = {}
    for e in entries:
        if e.get("skip_translate") or _matches_key_prefix(e, key_prefixes):
            continue
        if is_source_changed(e):
            continue
        st = get_status(e)
        if st not in _REUSABLE_STATUSES:
            continue
        val = str(e.get("value", "") or "")
        tr = str(e.get("translated", "") or "")
        if val and tr.strip() and val not in known:
            known[val] = tr
    return known


def build_dedupe_plan(
    entries: Sequence[dict],
    indices: Sequence[int],
    *,
    skip_key_prefixes: Sequence[str] = (),
    reuse_existing: bool = True,
    apply_prefill: bool = True,
) -> DedupePlan:
    """Group duplicate pending entries by exact source `value`.

    - Entries whose key starts with any `skip_key_prefixes` are never merged with
      other buckets so per-key skip rules stay isolated.
    - When `reuse_existing=True` and `apply_prefill=True`, pending rows whose exact
      value already has a finalized translation in `entries` are filled immediately.
    """
    kp = tuple(p for p in (skip_key_prefixes or ()) if isinstance(p, str) and p)
    existing_map = _collect_existing_translations(entries, kp) if reuse_existing else {}

    leader_indices: List[int] = []
    followers: Dict[int, List[int]] = {}
    prefilled_indices: List[int] = []
    seen_leader: Dict[str, int] = {}
    n = len(entries)

    for idx in indices:
        if not (0 <= idx < n):
            continue
        entry = entries[idx]
        val = str(entry.get("value", "") or "")

        if _matches_key_prefix(entry, kp):
            leader_indices.append(idx)
            followers[idx] = []
            continue

        if reuse_existing and val in existing_map:
            if apply_prefill:
                entry["translated"] = existing_map[val]
                entry["status"] = Status.DONE.value
            prefilled_indices.append(idx)
            continue

        leader = seen_leader.get(val)
        if leader is None:
            seen_leader[val] = idx
            leader_indices.append(idx)
            followers[idx] = []
        else:
            followers[leader].append(idx)

    return DedupePlan(
        leader_indices=leader_indices,
        followers=followers,
        prefilled_indices=prefilled_indices,
        total_pending=len([i for i in indices if 0 <= i < n]),
    )


def propagate_leader_result(
    entries: Sequence[dict],
    leader_item: dict,
    follower_indices: Sequence[int],
) -> List[int]:
    """Copy a completed leader translation/skip status to its duplicate followers."""
    if not follower_indices:
        return []
    st = str(leader_item.get("status", "") or "")
    if st not in _PROPAGATE_RUN_STATUSES:
        return []
    tr = leader_item.get("translated", "")
    if st != "⏭️" and not str(tr or "").strip():
        return []

    updated: List[int] = []
    n = len(entries)
    for idx in follower_indices:
        if 0 <= idx < n:
            entries[idx]["translated"] = tr
            entries[idx]["status"] = st
            updated.append(idx)
    return updated
