#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
إيقاف الترجمة فوراً (3.8.10).

كان «إيقاف» يرفع علماً لا يُفحص إلا بين الدفعات؛ داخل الدفعة يستمر كل شيء: الأسطر المحمية
سطراً سطراً، والرجوع للفردي عند فشل الدفعة (حتى 75 ث لكل طلب)، وانتظار 429 في Google
(حتى 30 ث)، والتأخير بين الدفعات، والطلب الجاري نفسه. فيبقى «جارٍ الإيقاف…» دقائق أحياناً.

الآن لكل تشغيل «رمز إيقاف» (CancelToken) مربوط بخيط الترجمة:
  • check()  — قبل كل طلب: إن أُوقف ⇒ TranslationStopped.
  • sleep()  — انتظار يستيقظ فور الإيقاف (بدل time.sleep).
  • call()   — يشغّل طلب الشبكة في خيط مساعد وينتظره؛ عند الإيقاف يُترك الطلب يكمل وحده
               (تُهمل نتيجته) ويعود خيط الترجمة فوراً.

TranslationStopped مشتقة من BaseException عمداً: كي لا تبتلعها `except Exception` الكثيرة في
مسار الترجمة (التي تعلّم السطر ❌ أو تعيد المحاولة). تُلتقط في translate_batch.
خارج تشغيل له رمز (ترجمة سطر واحد مثلاً) كل الدوال تعمل كما كانت تماماً.
"""
from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from typing import Optional

__all__ = ["TranslationStopped", "CancelToken", "current", "scope", "check", "sleep", "call",
           "is_cancelled"]

_POLL = 0.05
_LOG = logging.getLogger(__name__)


class TranslationStopped(BaseException):
    """أوقف المستخدم الترجمة — ليست خطأ."""


class CancelToken:
    __slots__ = ("_event",)

    def __init__(self):
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def wait(self, seconds: float) -> bool:
        return self._event.wait(seconds)


_tls = threading.local()


def current() -> Optional[CancelToken]:
    return getattr(_tls, "token", None)


def is_cancelled() -> bool:
    t = current()
    return t is not None and t.cancelled


@contextmanager
def scope(token: Optional[CancelToken]):
    """اربط `token` بالخيط الحالي طوال الكتلة."""
    prev = current()
    _tls.token = token
    try:
        yield token
    finally:
        _tls.token = prev


def check() -> None:
    if is_cancelled():
        raise TranslationStopped()


def sleep(seconds: float) -> None:
    """مثل time.sleep لكنه يقطع الانتظار فور الإيقاف (بلا رمز: time.sleep نفسها)."""
    t = current()
    if t is None:
        time.sleep(seconds)
        return
    remaining = max(0.0, float(seconds or 0))
    while remaining > 0:
        if t.cancelled:
            raise TranslationStopped()
        step = min(_POLL, remaining)
        time.sleep(step)
        remaining -= step
    if t.cancelled:
        raise TranslationStopped()


def call(fn, *args, **kwargs):
    """نفّذ `fn` (طلب شبكة) بحيث يمكن التخلّي عنه عند الإيقاف.

    بلا رمز، أو داخل خيط مساعد أصلاً ⇒ يُنفَّذ مباشرة. الخيط المساعد يرث الرمز، فأي
    انتظار/إعادة محاولة بداخله يتوقف هو أيضاً بدل أن يستمر في الخلفية.
    """
    t = current()
    if t is None or getattr(_tls, "in_call", False):
        check()
        return fn(*args, **kwargs)
    check()
    box = {}
    done = threading.Event()

    def _target():
        _tls.in_call = True
        try:
            with scope(t):
                box["r"] = fn(*args, **kwargs)
        except BaseException as exc:          # noqa: BLE001 — تُعاد في خيط الترجمة
            box["e"] = exc
            _LOG.debug("طلب ترجمة فشل في الخيط المساعد (يُعاد للمحرك): %s: %s",
                       type(exc).__name__, exc)
        finally:
            done.set()

    th = threading.Thread(target=_target, name="translate-request", daemon=True)
    th.start()
    while not done.wait(_POLL):
        if t.cancelled:
            raise TranslationStopped()
    if "e" in box:
        raise box["e"]
    return box["r"]
