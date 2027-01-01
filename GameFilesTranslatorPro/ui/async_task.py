#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ui/async_task.py
================
مشغّل المهام الخلفي الموحّد (Unified Non-Blocking Background Task Engine — Level 2)
لتشغيل العمليات الثقيلة في نوافذ الأدوات (فحص المجلدات، مقارنة تحديثات الألعاب،
معالجة صور الواجهات PNG، وتوليد أطالس الخطوط) في خيط خلفي مع إبقاء حلقة أحداث Qt
ترسم الواجهة بسلاسة 60 إطاراً/ثانية (16ms) دون تجمّد ("Not Responding").
"""

from __future__ import annotations

import os
import threading
import time
from typing import Any, Callable, Optional, TypeVar

from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtWidgets import QApplication, QProgressDialog, QWidget

from utils.errors import swallowed as _swallowed

T = TypeVar("T")


def run_in_background(
    parent: Optional[QWidget],
    status_text: str,
    fn: Callable[[], T],
    *,
    show_after: float = 0.22,
    window_title: str = "جارٍ المعالجة…",
) -> T:
    """
    ينفّذ `fn()` في خيط خلفي مستقل بينما يضخّ حلقة أحداث الرسم لـ Qt كل 16ms (60 FPS).
    في بيئة الاختبارات غير المرئية (`QT_QPA_PLATFORM == "offscreen"`) ينفّذ بدون نافذة انتظار.
    """
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen" or QApplication.instance() is None:
        return fn()

    box: dict[str, Any] = {}

    def _worker() -> None:
        try:
            box["value"] = fn()
        except BaseException as exc:
            _swallowed()
            box["error"] = exc

    th = threading.Thread(target=_worker, name="gtp-bg-task", daemon=True)
    th.start()

    dlg: Optional[QProgressDialog] = None
    t0 = time.monotonic()
    QApplication.setOverrideCursor(Qt.WaitCursor)
    try:
        while th.is_alive():
            th.join(0.016)  # ~60 FPS frame budget
            if dlg is None and (time.monotonic() - t0) > show_after and th.is_alive():
                dlg = QProgressDialog(status_text, None, 0, 0, parent)
                dlg.setWindowTitle(window_title)
                dlg.setCancelButton(None)
                dlg.setWindowModality(Qt.WindowModal)
                dlg.setMinimumDuration(0)
                dlg.setMinimumWidth(340)
                dlg.show()
            QApplication.processEvents(QEventLoop.ExcludeUserInputEvents, 16)
    finally:
        if dlg is not None:
            dlg.close()
            dlg.deleteLater()
        QApplication.restoreOverrideCursor()

    if "error" in box:
        raise box["error"]
    return box.get("value")


def make_debounced_timer(
    parent: QWidget,
    interval_ms: int,
    callback: Callable[[], Any],
) -> QTimer:
    """ينشئ مؤقت تهدئة (Single-Shot Debounce Timer) لمنع تجمّد الكتابة أو السحب المتكرر."""
    timer = QTimer(parent)
    timer.setSingleShot(True)
    timer.setInterval(max(10, int(interval_ms)))
    timer.timeout.connect(callback)
    return timer
