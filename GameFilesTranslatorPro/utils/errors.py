# -*- coding: utf-8 -*-
"""
الأخطاء لا تُبلع بصمت (3.8.2).

كان في البرنامج مئات `except Exception: pass` — الخطأ يختفي فلا المستخدم يعرف ولا السجل.
هذه الوحدة ثلاث أدوات صغيرة بلا اعتماد على Qt:

  swallowed()            داخل except عريض مقصود (ميزة اختيارية، تجميل واجهة…):
                         يسجّل **أول** مرة لكل موضع (ملف:سطر) مع آخر سطور الـtraceback،
                         ثم يعدّ فقط — حلقة تفشل ألف مرة لا تُغرق السجل.
  save_failed(what, …)   فشل حفظ بيانات المستخدم: خطأ في السجل + إشعار أحمر في النافذة.
  problem(text)          مشكلة يجب أن يعرفها المستخدم (ملف تالف استُعيدت نسخته…).

الإشعار: النافذة تسجّل دالة بـ set_notifier(fn). قبل التسجيل (أثناء الإقلاع) تُحفظ الرسائل
وتظهر عند التسجيل. fn قد تُستدعى من أي خيط — النافذة تمرّرها لخيط الواجهة (إشارة Qt).

لا شيء هنا يرمي استثناءً أبداً.
"""
from __future__ import annotations

import atexit
import logging
import os
import sys
import threading
import time
import traceback

_LOG = logging.getLogger("GameTranslator")
_lock = threading.Lock()
_seen: dict = {}                 # (ملف، سطر) ← عدد المرات
_MAX_SITES = 5000
_notifier = None
_pending: list = []
_last_sent: dict = {}            # نص ← وقت (لا تكرار للرسالة نفسها خلال _REPEAT ثانية)
_REPEAT = 120.0                  # الحفظ التلقائي كل 30ث لا يكرّر الإشعار نفسه كل مرة
_EXPECTED = __import__("re").compile(r"(can_handle|detect|sniff|looks_like|_is_|is_|_probe|probe)")
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _short(path: str) -> str:
    try:
        rel = os.path.relpath(path, _ROOT)
        return path if rel.startswith("..") else rel.replace(os.sep, "/")
    except Exception:            # مسارات على أقراص مختلفة في ويندوز
        return path


def swallowed(note: str = "") -> None:
    """يُستدعى داخل except — يسجّل الخطأ الحالي مرة واحدة لكل موضع ثم يعدّ."""
    try:
        etype, exc, tb = sys.exc_info()
        frame = sys._getframe(1)
        key = (frame.f_code.co_filename, frame.f_lineno)
        with _lock:
            n = _seen.get(key, 0)
            if n == 0 and len(_seen) >= _MAX_SITES:
                return
            _seen[key] = n + 1
        if n:
            return
        where = "{}:{} ({})".format(_short(key[0]), key[1], frame.f_code.co_name)
        if note:
            where += " — " + note
        if etype is None:
            _LOG.debug("تجاوز بلا استثناء في %s", where)
        elif issubclass(etype, ImportError):
            _LOG.debug("ميزة اختيارية غير متاحة في %s: %s", where, exc)
        elif _EXPECTED.match(frame.f_code.co_name):
            # فحص «هل هذا الملف من صيغتي؟» — الفشل جواب لا خطأ
            _LOG.debug("فحص فشل (متوقّع) في %s: %s: %s", where, etype.__name__, exc)
        else:
            stack = "".join(traceback.format_tb(tb)[-3:]).rstrip()
            _LOG.warning("خطأ تم تجاوزه في %s: %s: %s\n%s", where, etype.__name__, exc, stack)
    except BaseException:        # noqa: BLE001, S110 — أداة التسجيل نفسها لا تُسقط البرنامج, S110
        pass                     # noqa: S110 — متعمّد: التسجيل لا يفشل


def counts() -> dict:
    """{"ملف:سطر": عدد} — للتشخيص والاختبارات."""
    with _lock:
        return {"{}:{}".format(_short(f), l): n for (f, l), n in _seen.items()}


def reset() -> None:
    with _lock:
        _seen.clear()
        _pending.clear()
        _last_sent.clear()


def _summary_at_exit() -> None:
    try:
        # عند الخروج قد تكون مجاري السجل أُغلقت (pytest، أو إغلاق مبكّر) — لا رسائل «Logging error»
        for h in list(_LOG.handlers) + list(logging.getLogger().handlers):
            if getattr(getattr(h, "stream", None), "closed", False):
                return
        rep = sorted(((n, k) for k, n in counts().items() if n > 1), reverse=True)[:10]
        if rep:
            _LOG.info("أخطاء متجاوزة تكرّرت: %s", " · ".join("{}×{}".format(k, n) for n, k in rep))
    except BaseException:        # noqa: BLE001, S110 — متعمّد: ملخّص الخروج لا يفشل
        pass


atexit.register(_summary_at_exit)


# ── إشعار المستخدم ───────────────────────────────────────────────
def set_notifier(fn) -> None:
    """fn(text: str) — تعرض رسالة خطأ للمستخدم. None يلغي التسجيل."""
    global _notifier
    with _lock:
        _notifier = fn
        queued, _pending[:] = list(_pending), []
    for text in queued:
        _send(text)


def _send(text: str) -> None:
    try:
        now = time.monotonic()
        with _lock:
            if now - _last_sent.get(text, -1e9) < _REPEAT:
                return
            fn = _notifier
            if fn is None:
                if text not in _pending:
                    _pending.append(text)
                return
            _last_sent[text] = now
        fn(text)
    except BaseException:        # noqa: BLE001, S110 — متعمّد: قناة المكالمة قد تُغلق أثناء الإجهاض
        pass


def problem(text: str) -> None:
    """مشكلة يجب أن يراها المستخدم (تُسجَّل تحذيراً أيضاً)."""
    try:
        _LOG.warning(text)
    except BaseException:        # noqa: BLE001, S110 — متعمّد
        pass
    _send(text)


def save_failed(what: str, path: str = "", exc: BaseException | None = None) -> str:
    """فشل حفظ بيانات المستخدم ⇒ سجل + إشعار. يُرجع نص الرسالة."""
    try:
        if exc is None:
            exc = sys.exc_info()[1]
        reason = _reason(exc)
        text = "تعذّر حفظ {} — {}. التغييرات الأخيرة لم تُحفظ.".format(what, reason)
        detail = traceback.format_exc() if sys.exc_info()[0] else ""
        _LOG.error("%s [%s]\n%s", text, path, detail.rstrip())
    except BaseException:        # noqa: BLE001
        text = "تعذّر حفظ {}.".format(what)
    _send(text)
    return text


def _reason(exc) -> str:
    """سبب مفهوم بالعربية لأشهر أخطاء الملفات."""
    import errno
    if isinstance(exc, PermissionError) and getattr(exc, "errno", None) is None and exc.args:
        return str(exc.args[0])                       # سبب كتبه البرنامج نفسه
    if isinstance(exc, PermissionError):
        return "لا صلاحية كتابة في المجلد (أو الملف مفتوح في برنامج آخر)"
    if isinstance(exc, OSError) and getattr(exc, "errno", None) == errno.ENOSPC:
        return "القرص ممتلئ"
    if isinstance(exc, FileNotFoundError):
        return "المجلد غير موجود"
    return "{}: {}".format(type(exc).__name__, exc) if exc is not None else "خطأ غير معروف"
