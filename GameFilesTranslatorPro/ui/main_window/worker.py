#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Background translation worker with coalesced Qt notifications."""

import time

from PySide6.QtCore import QObject, Signal

from utils.errors import swallowed as _swallowed
from utils.progress_store import ProgressStore
from utils.translation_dedupe import build_dedupe_plan, propagate_leader_result


class TranslationWorker(QObject):
    """Translation worker with bounded UI notifications and background checkpoints.

    The engine may finish cached/short rows much faster than Qt can repaint them.
    Coalescing row changes here prevents thousands of queued repaint signals from
    starving the UI event loop.  Checkpoints are also serialized in this worker,
    never on the GUI thread.
    """

    progress = Signal(int, int, int)  # cur, total, offset (kept for UI compatibility)
    status = Signal(str)
    rows_done = Signal(list)           # global entry indices, coalesced
    finished = Signal(float, bool)     # elapsed seconds, checkpoint status
    error = Signal(str)

    UI_FLUSH_ROWS = 32
    UI_FLUSH_SECONDS = 0.12
    CHECKPOINT_SECONDS = 10.0

    def __init__(self, engine, entries, start=0, end=None, entry_indices=None,
                 source_file="", source_identity=None, dedupe_duplicates=False):
        super().__init__()
        self._engine = engine
        self._entries = entries
        self._start = max(0, int(start or 0))
        self._end = len(entries) if end is None else min(len(entries), int(end))
        self._entry_indices = list(entry_indices) if entry_indices is not None else None
        self._source_file = source_file or ""
        self._source_identity = dict(source_identity or {})
        self._dedupe_duplicates = bool(dedupe_duplicates)
        self._checkpoint_ok = True
        self._last_checkpoint_at = time.monotonic()

    def _indices(self):
        if self._entry_indices is not None:
            return [i for i in self._entry_indices if 0 <= i < len(self._entries)]
        return list(range(self._start, max(self._start, self._end)))

    def _write_checkpoint(self, force=False):
        """Persist recovery state in stable per-user storage off the GUI thread."""
        if not self._source_file:
            return True
        # A checkpoint serializes the complete recovery document. Rate-limit it
        # by time so cached/fast translations do not create repeated full writes.
        if not force and time.monotonic() - self._last_checkpoint_at < self.CHECKPOINT_SECONDS:
            return True
        try:
            ProgressStore().save(
                self._source_file,
                self._entries,
                identity=self._source_identity or None,
            )
            self._last_checkpoint_at = time.monotonic()
            return True
        except Exception as exc:  # checkpointing must never stop translation
            _swallowed()
            self._checkpoint_ok = False
            self.status.emit("⚠️ تعذّر الحفظ الاحتياطي في الخلفية: {}".format(exc))
            return False

    def run(self):
        pending_rows = []
        last_ui_flush = last_progress = last_status = time.monotonic()

        def flush_rows():
            nonlocal pending_rows, last_ui_flush
            if pending_rows:
                # Preserve order while removing accidental duplicate notifications.
                self.rows_done.emit(list(dict.fromkeys(pending_rows)))
                pending_rows = []
                last_ui_flush = time.monotonic()

        try:
            started = time.monotonic()
            indices = self._indices()
            total_all = len(indices)

            if self._dedupe_duplicates and indices:
                plan = build_dedupe_plan(
                    self._entries,
                    indices,
                    skip_key_prefixes=getattr(self._engine, "skip_key_prefixes", ()) or (),
                    reuse_existing=True,
                    apply_prefill=True,
                )
                if plan.prefilled_indices:
                    pending_rows.extend(plan.prefilled_indices)
                    flush_rows()
                    self._write_checkpoint()
                run_indices = plan.leader_indices
                followers = plan.followers
                if plan.saved_duplicates > 0:
                    self.status.emit(
                        f"دمج المكررات: {len(run_indices):,} نص فريد يغطي {total_all:,} سطر "
                        f"(توفير {plan.saved_duplicates:,})…"
                    )
                if not run_indices:
                    self.progress.emit(total_all, total_all, 0)
                    flush_rows()
                    self._write_checkpoint(force=True)
                    self.finished.emit(time.monotonic() - started, self._checkpoint_ok)
                    return
            else:
                run_indices = indices
                followers = {}

            subset = [self._entries[index] for index in run_indices]
            total = len(subset)

            def on_progress(current, ignored_total):
                nonlocal last_progress
                now = time.monotonic()
                mapped = total_all if current >= total else int(round(current * total_all / max(1, total)))
                if current >= total or now - last_progress >= self.UI_FLUSH_SECONDS:
                    self.progress.emit(mapped, max(1, total_all), 0)
                    last_progress = now

            def on_status(message):
                nonlocal last_status
                now = time.monotonic()
                # أخطاء المزوّد تُعرض فوراً: الخنق الزمني كان يُسقط أول رسالة
                # («لا توجد حزمة Argos…») لأنها تصل قبل انقضاء نصف ثانية.
                urgent = str(message).startswith(
                    ("Batch failed", "تعذّرت", "فشلت", "خطأ", "لم تُثبّت"))
                if urgent or now - last_status >= self.UI_FLUSH_SECONDS:
                    self.status.emit(message)
                    last_status = now

            def on_row(local_index, item):
                global_index = run_indices[local_index]
                self._entries[global_index] = item
                pending_rows.append(global_index)
                if followers:
                    dups = propagate_leader_result(
                        self._entries, item, followers.get(global_index, ())
                    )
                    if dups:
                        pending_rows.extend(dups)
                now = time.monotonic()
                if (len(pending_rows) >= self.UI_FLUSH_ROWS or
                        now - last_ui_flush >= self.UI_FLUSH_SECONDS):
                    flush_rows()
                self._write_checkpoint()

            self._engine.translate_batch(subset, on_progress, on_status, on_row)
            flush_rows()
            self._write_checkpoint(force=True)
            self.finished.emit(time.monotonic() - started, self._checkpoint_ok)
        except Exception as exc:
            _swallowed()
            flush_rows()
            self._write_checkpoint(force=True)
            self.error.emit(str(exc))
