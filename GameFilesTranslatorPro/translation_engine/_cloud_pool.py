#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
بنية توازي الطلبات السحابية وتنظيم المعدّل (بلا Qt).

توفّر:
  • `effective_concurrency(...)`: حساب التوازي الآمن حسب المزوّد وإعداد السرعة.
  • `CloudRateGate`: بوابة تزامن مع تأخير متدرج وتراجع تلقائي (AIMD) عند HTTP 429.
  • `parallel_map(...)`: تنفيذ مهام سحابية مستقلة بتوازي محدود وآمن من التداخل.
  • `in_cloud_worker()` / `current_rate_gate()`: منع التداخل الهرمي للـ pools
    وتمرير إشارات 429 من داخل عملاء الشبكة إلى البوابة المشتركة.
"""
from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import contextmanager
import threading
import time
from typing import Callable, List, Optional, Sequence, TypeVar
from urllib.parse import urlparse

from translation_engine import cancel as _cancel

T = TypeVar("T")
R = TypeVar("R")

CONCURRENCY_MIN = 1
CONCURRENCY_MAX = 8
DEFAULT_CONCURRENCY = 4

CLOUD_FREE_PROVIDERS = frozenset({"google", "mymemory", "microsoft"})
LOCAL_PROVIDERS = frozenset({"nllb_local", "argos_local", "lm_studio", "ollama"})

_tls = threading.local()


def in_cloud_worker() -> bool:
    """True إذا كان الخيط الحالي يعمل أصلاً داخل عامل في تجمع التوازي."""
    return bool(getattr(_tls, "in_worker", False))


def current_rate_gate() -> Optional["CloudRateGate"]:
    """البوابة المشتركة للخيط الحالي (إن وُجدت) لتبليغها عن 429."""
    return getattr(_tls, "rate_gate", None)


def notify_rate_limit(retry_after: float = 0.0) -> None:
    """بلّغ البوابة المشتركة (إن وُجدت) بوقوع تقييد طلبات 429."""
    gate = current_rate_gate()
    if gate is not None:
        gate.on_rate_limit(retry_after=retry_after)


def _is_local_url(url: str) -> bool:
    u = (url or "").strip()
    if not u:
        return True
    try:
        host = (urlparse(u).hostname or "").strip().lower()
    except ValueError:
        return True
    return host in ("", "localhost", "127.0.0.1", "::1", "0.0.0.0")


def clamp_concurrency(value, default: int = DEFAULT_CONCURRENCY) -> int:
    try:
        return max(CONCURRENCY_MIN, min(CONCURRENCY_MAX, int(value)))
    except (TypeError, ValueError):
        return default


def effective_concurrency(
    provider: str,
    configured: int = DEFAULT_CONCURRENCY,
    delay: float = 0.5,
    base_url: str = "",
) -> int:
    """عدد الطلبات المتزامنة المسموح بها لهذا المزوّد وإعداد السرعة.

    - المزوّدات المحلية (NLLB / Argos / LM Studio / Ollama / localhost): 1 دائماً.
    - وضع السرعة «آمن» (`delay >= 1.5`): 1 دائماً لتفادي الحظر.
    - المزوّدات المجانية غير المفتاحية (Google / MyMemory / Microsoft): سقف 3.
    - مزوّدات السحابة بمفتاح (OpenAI / Gemini / Claude / DeepL / ...): حتى 8.
    """
    pid = (provider or "google").strip().lower()
    if pid in LOCAL_PROVIDERS:
        return 1
    if pid == "custom_openai" and _is_local_url(base_url):
        return 1
    try:
        d = float(delay if delay is not None else 0.5)
    except (TypeError, ValueError):
        d = 0.5
    if d >= 1.5:
        return 1
    n = clamp_concurrency(configured)
    if pid in CLOUD_FREE_PROVIDERS:
        return min(n, 3)
    return n


def dispatch_gap_for(delay: float, concurrency: int) -> float:
    """فارق زمني لطيف بين انطلاق طلب وآخر في الوضع المتوازي."""
    if concurrency <= 1:
        return 0.0
    try:
        d = max(0.0, float(delay or 0.0))
    except (TypeError, ValueError):
        d = 0.5
    if d <= 0.05:
        return 0.0
    if d <= 0.25:
        return 0.02
    return min(0.12, d * 0.25)


class CloudRateGate:
    """محدّد تزامن وتهدئة تكيّفية (AIMD) للطلبات السحابية."""

    def __init__(self, limit: int, min_gap: float = 0.0):
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._max_limit = max(1, int(limit or 1))
        self._cur_limit = self._max_limit
        self._active = 0
        self._min_gap = max(0.0, float(min_gap or 0.0))
        self._next_at = 0.0
        self._cooldown_until = 0.0
        self._ok_streak = 0

    @property
    def max_limit(self) -> int:
        return self._max_limit

    @property
    def current_limit(self) -> int:
        with self._lock:
            return self._cur_limit

    def acquire(self) -> None:
        wait_gap = 0.0
        while True:
            _cancel.check()
            wait_cool = 0.0
            with self._lock:
                now = time.monotonic()
                if now < self._cooldown_until:
                    wait_cool = self._cooldown_until - now
                elif self._active < self._cur_limit:
                    wait_gap = max(0.0, self._next_at - now) if self._min_gap > 0 else 0.0
                    if self._min_gap > 0:
                        self._next_at = max(now, self._next_at) + self._min_gap
                    self._active += 1
                    break
                else:
                    self._cond.wait(timeout=0.05)
                    continue
            if wait_cool > 0:
                _cancel.sleep(min(0.25, wait_cool))

        if wait_gap > 0:
            try:
                _cancel.sleep(wait_gap)
            except BaseException:
                self.release()
                raise

    def release(self) -> None:
        with self._lock:
            if self._active > 0:
                self._active -= 1
            self._cond.notify_all()

    @contextmanager
    def slot(self):
        self.acquire()
        try:
            yield
        finally:
            self.release()

    def on_success(self) -> None:
        with self._lock:
            self._ok_streak += 1
            threshold = max(4, self._cur_limit * 3)
            if self._cur_limit < self._max_limit and self._ok_streak >= threshold:
                self._cur_limit += 1
                self._ok_streak = 0
                self._cond.notify_all()

    def on_rate_limit(self, retry_after: float = 0.0) -> None:
        with self._lock:
            self._ok_streak = 0
            self._cur_limit = max(1, self._cur_limit // 2)
            try:
                ra = float(retry_after or 0.0)
            except (TypeError, ValueError):
                ra = 0.0
            cooldown = min(15.0, max(1.0, ra))
            self._cooldown_until = max(self._cooldown_until, time.monotonic() + cooldown)
            self._cond.notify_all()


@contextmanager
def worker_context(token, gate: Optional[CloudRateGate]):
    """ربط خيط عامل بتوكن الإيقاف والبوابة المشتركة ومنع التداخل المتكرر."""
    prev_worker = getattr(_tls, "in_worker", False)
    prev_gate = getattr(_tls, "rate_gate", None)
    _tls.in_worker = True
    _tls.rate_gate = gate
    try:
        with _cancel.scope(token):
            yield
    finally:
        _tls.in_worker = prev_worker
        _tls.rate_gate = prev_gate


def parallel_map(
    items: Sequence[T],
    fn: Callable[[T], R],
    *,
    limit: int,
    gate: Optional[CloudRateGate] = None,
    token=None,
    is_stopped: Optional[Callable[[], bool]] = None,
) -> List[R]:
    """تنفيذ `fn(item)` على العناصر بنفس الترتيب مع توازي محكوم وبلا تداخل هرمي.

    إذا كان التنفيذ داخل عامل مسبقاً أو `limit <= 1` أو عنصر واحد فقط، ينفّذ
    تسلسلياً في الخيط الحالي بلا إنشاء ThreadPool.
    """
    n = len(items)
    if n == 0:
        return []
    tok = token if token is not None else _cancel.current()
    if limit <= 1 or n == 1 or in_cloud_worker():
        out: List[R] = []
        for it in items:
            if is_stopped and is_stopped():
                raise _cancel.TranslationStopped()
            _cancel.check()
            if gate is not None:
                with gate.slot():
                    res = fn(it)
                gate.on_success()
            else:
                res = fn(it)
            out.append(res)
        return out

    workers = max(1, min(int(limit), n))
    if gate is None:
        gate = CloudRateGate(workers)
    results: List[Optional[R]] = [None] * n
    pending = {}
    idx_iter = iter(range(n))

    def _run_one(item: T) -> R:
        with worker_context(tok, gate):
            with gate.slot():
                out = fn(item)
            gate.on_success()
            return out

    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="cloud-tr")
    aborted = False
    try:
        max_queued = workers * 2
        while len(pending) < max_queued:
            try:
                idx = next(idx_iter)
            except StopIteration:
                break
            fut = pool.submit(_run_one, items[idx])
            pending[fut] = idx

        while pending:
            if (tok is not None and tok.cancelled) or (is_stopped and is_stopped()):
                aborted = True
                raise _cancel.TranslationStopped()
            done, _ = wait(pending.keys(), timeout=0.05, return_when=FIRST_COMPLETED)
            for fut in done:
                idx = pending.pop(fut)
                results[idx] = fut.result()
                if (tok is not None and tok.cancelled) or (is_stopped and is_stopped()):
                    aborted = True
                    raise _cancel.TranslationStopped()
                try:
                    nxt = next(idx_iter)
                except StopIteration:
                    continue
                pending[pool.submit(_run_one, items[nxt])] = nxt
    except BaseException:
        aborted = True
        for fut in pending:
            fut.cancel()
        pool.shutdown(wait=False, cancel_futures=True)
        raise
    finally:
        if not aborted:
            pool.shutdown(wait=True)

    return results  # type: ignore[return-value]
