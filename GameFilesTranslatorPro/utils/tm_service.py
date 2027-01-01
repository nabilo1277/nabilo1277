#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
خدمة ذاكرة الترجمة للّوحة (بلا Qt) — فوق قاعدة البيانات الموجودة utils/translation_memory.py.

  • TmCache: فهرس في الذاكرة لزوج لغتين، يُبنى مرة ثم يتحدّث تلقائياً من add / batch_add / delete
    (لا إعادة قراءة لقاعدة البيانات) — بحث تقريبي في أجزاء من الملّي ثانية حتى مع 100 ألف مدخل.
  • lookup(): أفضل التطابقات للسطر الحالي (100% ثم التقريبي) بنفس مقياس الذاكرة القديم
    (نسبة difflib على مستوى الأحرف بلا حساسية لحالة الأحرف).
  • concordance(): بحث عن كلمة/عبارة في الأصل أو الترجمة — «كيف ترجمتُ هذا سابقاً؟».
  • diff_html(): يُظهر الفرق بين النص الحالي وأصل التطابق التقريبي (مثل memoQ).
  • glossary_hits(): مصطلحات القاموس الموجودة في النص الأصلي.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import difflib
import html
import re
import threading
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

_TOKEN = re.compile(r"[^\W_]{2,}", re.UNICODE)

SMALL_TM = 3000          # ذاكرة صغيرة ⇒ مقارنة كاملة مع كل المدخلات (نفس السلوك القديم حرفياً)
PANE_THRESHOLD = 0.5     # اللوحة تعرض من 50% (مثل الحد الأدنى الافتراضي في memoQ)


@dataclass
class Match:
    ratio: float
    source: str
    target: str
    rowid: int = 0

    @property
    def exact(self) -> bool:
        return self.ratio >= 0.9999

    @property
    def percent(self) -> int:
        return 100 if self.exact else min(99, int(self.ratio * 100))


class TmCache:
    """فهرس مدخلات زوج لغتين: rowid → (source, lower, target, tokens)."""

    # ضبط الترشيح (ذاكرة كبيرة فقط): أندر N كلمات · حد شيوع الكلمة · عدد المرشّحين للنسبة الدقيقة
    RARE_TOKENS = 4
    CAP_DIV = 50
    POOL = 150
    EXACT_TOP = 30

    def __init__(self, tm, source_lang: str, target_lang: str):
        self.tm = tm
        self.source_lang = source_lang
        self.target_lang = target_lang
        self.lock = threading.RLock()
        self.rows: Dict[int, Tuple[str, str, str, frozenset]] = {}
        self.by_source: Dict[str, int] = {}
        self.index: Dict[str, set] = defaultdict(set)
        self.built = False

    # ── البناء والتحديث ─────────────────────────────────────────
    def ensure(self):
        if self.built:
            return
        with self.lock:
            if self.built:
                return
            rows = []
            try:
                with self.tm._lock:
                    rows = self.tm._conn.execute(
                        "SELECT id, source, target FROM tm WHERE source_lang=? AND target_lang=?",
                        (self.source_lang, self.target_lang)).fetchall()
            except Exception:
                _swallowed()
                rows = []
            for rid, s, t in rows:
                self._put(rid, s, t)
            self.built = True

    def _put(self, rid: int, src: str, tgt: str):
        if not src or tgt is None:
            return
        old = self.by_source.get(src)
        if old is not None and old != rid:
            self._drop(old)
        if rid in self.rows:
            self._drop(rid)
        low = src.lower()
        toks = frozenset(_TOKEN.findall(low))
        self.rows[rid] = (src, low, tgt, toks)
        self.by_source[src] = rid
        for tok in toks:
            self.index[tok].add(rid)

    def _drop(self, rid: int):
        row = self.rows.pop(rid, None)
        if row is None:
            return
        if self.by_source.get(row[0]) == rid:
            del self.by_source[row[0]]
        for tok in row[3]:
            ids = self.index.get(tok)
            if ids is not None:
                ids.discard(rid)
                if not ids:
                    del self.index[tok]

    def on_upsert(self, pairs: List[Tuple[str, str]]):
        """تُستدعى من TranslationMemory بعد add / batch_add (المصدر والهدف بعد strip)."""
        if not self.built:
            return
        with self.lock:
            missing = []
            for s, t in pairs:
                rid = self.by_source.get(s)
                if rid is not None:
                    src, low, _old, toks = self.rows[rid]
                    self.rows[rid] = (src, low, t, toks)
                else:
                    missing.append(s)
            if missing:                       # مدخلات جديدة: نحتاج rowid من قاعدة البيانات
                try:
                    with self.tm._lock:
                        for k in range(0, len(missing), 500):
                            chunk = missing[k:k + 500]
                            q = "SELECT id, source, target FROM tm WHERE source_lang=? AND target_lang=? " \
                                "AND source IN ({})".format(",".join("?" * len(chunk)))
                            for rid, s, t in self.tm._conn.execute(
                                    q, [self.source_lang, self.target_lang] + chunk).fetchall():
                                self._put(rid, s, t)
                except Exception:
                    _swallowed()
                    self.built = False        # احتياط: أعد البناء عند الطلب التالي

    def on_delete(self, source: str):
        if not self.built:
            return
        with self.lock:
            rid = self.by_source.get(source)
            if rid is not None:
                self._drop(rid)

    def __len__(self):
        self.ensure()
        return len(self.rows)

    # ── التطابقات ────────────────────────────────────────────────
    def lookup(self, source: str, limit: int = 5, threshold: float = PANE_THRESHOLD) -> List[Match]:
        self.ensure()
        s = (source or "").strip()
        if not s:
            return []
        with self.lock:
            out: List[Match] = []
            rid = self.by_source.get(s)
            if rid is not None:
                out.append(Match(1.0, s, self.rows[rid][2], rid))
            low = s.lower()
            if len(low) >= 3:
                for r, rid2 in self._fuzzy(low, threshold, limit + 1):
                    if rid2 != rid:
                        src, _l, tgt, _t = self.rows[rid2]
                        out.append(Match(min(r, 0.999), src, tgt, rid2))   # يختلف بحالة الأحرف ⇒ 99%
            out.sort(key=lambda m: -m.ratio)
            return out[:limit]

    def _candidates(self, low: str, threshold: float) -> List[int]:
        n = len(self.rows)
        if n <= SMALL_TM:
            return list(self.rows)
        q = set(_TOKEN.findall(low))
        if not q:
            return []
        cap = max(300, n // self.CAP_DIV)
        toks = sorted((t for t in q if 0 < len(self.index.get(t, ())) <= cap),
                      key=lambda t: len(self.index[t]))
        if not toks:
            return []
        hits: Counter = Counter()
        for t in toks[:self.RARE_TOKENS]:
            hits.update(self.index[t])
        L = len(low)
        qn = len(q)
        ranked = []
        for rid, _c in hits.most_common(self.POOL):
            src, sl, _tgt, cs = self.rows[rid]
            if not (0.5 * L <= len(sl) <= 2.0 * L):
                continue
            dice = 2 * len(q & cs) / (qn + len(cs) or 1)
            if dice >= threshold - 0.3:
                ranked.append((dice, rid))
        ranked.sort(reverse=True)
        return [rid for _d, rid in ranked[:self.EXACT_TOP]]

    def _fuzzy(self, low: str, threshold: float, limit: int) -> List[Tuple[float, int]]:
        sm = difflib.SequenceMatcher(None, autojunk=False)
        sm.set_seq1(low)                      # نفس ترتيب المقارنة في fuzzy_match القديمة
        res = []
        for rid in self._candidates(low, threshold):
            sl = self.rows[rid][1]
            if sl == low:                     # مطابق بلا حساسية لحالة الأحرف (المقياس القديم يعطيه 1.0)
                res.append((1.0, rid))
                continue
            sm.set_seq2(sl)
            if sm.real_quick_ratio() < threshold or sm.quick_ratio() < threshold:
                continue
            r = sm.ratio()
            if r >= threshold:
                res.append((r, rid))
        res.sort(key=lambda x: -x[0])
        return res[:limit]

    # ── البحث (Concordance) ─────────────────────────────────────
    def concordance(self, query: str, in_target: bool = False,
                    limit: int = 100) -> Tuple[List[Match], int]:
        """كل المدخلات التي تحتوي العبارة؛ الكلمة الكاملة أولاً ثم الأقصر. يُرجع (النتائج، الإجمالي)."""
        self.ensure()
        q = (query or "").strip()
        if len(q) < 2:
            return [], 0
        ql = q.lower()
        word = re.compile(r"(?<!\w)" + re.escape(ql) + r"(?!\w)")
        found = []
        with self.lock:
            for rid, (src, low, tgt, _t) in self.rows.items():
                hay = tgt.lower() if in_target else low
                if ql in hay:
                    whole = 0 if word.search(hay) else 1
                    found.append((whole, len(src), rid))
            found.sort()
            total = len(found)
            out = [Match(0.0, self.rows[rid][0], self.rows[rid][2], rid) for _w, _l, rid in found[:limit]]
        return out, total


# ── الوصول المشترك ───────────────────────────────────────────────
_REG_LOCK = threading.Lock()


def get_cache(tm, source_lang: str, target_lang: str) -> Optional[TmCache]:
    """فهرس واحد لكل (ذاكرة، زوج لغتين) — يُخزَّن على كائن الذاكرة نفسه ليتحدّث من add/delete."""
    if tm is None:
        return None
    with _REG_LOCK:
        caches = getattr(tm, "_svc_caches", None)
        if caches is None:
            caches = {}
            try:
                tm._svc_caches = caches
            except Exception:
                _swallowed()
                return None
        key = (source_lang, target_lang)
        c = caches.get(key)
        if c is None:
            c = caches[key] = TmCache(tm, source_lang, target_lang)
        return c


def notify_upsert(tm, source_lang: str, target_lang: str, pairs: List[Tuple[str, str]]):
    c = (getattr(tm, "_svc_caches", None) or {}).get((source_lang, target_lang))
    if c is not None and pairs:
        c.on_upsert(pairs)


def notify_delete(tm, source_lang: str, target_lang: str, source: str):
    c = (getattr(tm, "_svc_caches", None) or {}).get((source_lang, target_lang))
    if c is not None:
        c.on_delete(source)


# ── عرض الفرق ────────────────────────────────────────────────────
_DIFF_TOK = re.compile(r"\w+|\s+|[^\w\s]", re.UNICODE)


def diff_html(current: str, tm_source: str, ins_color: str = "#3fb68b",
              del_color: str = "#e5686b") -> str:
    """أصل التطابق مع تمييز الفرق عن النص الحالي:
    مشطوب أحمر = في الذاكرة وليس في نصّك · مسطّر أخضر = في نصّك وليس في الذاكرة."""
    a = _DIFF_TOK.findall(tm_source or "")
    b = _DIFF_TOK.findall(current or "")
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    esc = lambda xs: html.escape("".join(xs))
    out = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            out.append(esc(a[i1:i2]))
            continue
        if i2 > i1:
            out.append("<s style='color:{}'>{}</s>".format(del_color, esc(a[i1:i2])))
        if j2 > j1:
            if i2 > i1:
                out.append(" ")               # فاصل بين المحذوف والمُضاف حتى لا يلتصقا
            out.append("<u style='color:{}'>{}</u>".format(ins_color, esc(b[j1:j2])))
    return "".join(out)


# ── القاموس ──────────────────────────────────────────────────────
def glossary_hits(glossary, text: str, limit: int = 8) -> List[Tuple[str, str]]:
    """مصطلحات القاموس الموجودة في النص (بلا الوسوم والمتغيرات) — بترتيب ظهورها، بلا تكرار."""
    if glossary is None or not text or not getattr(glossary, "_pattern", None):
        return []
    try:
        masked, _codes = glossary._mask_codes(text)
        pairs = getattr(glossary, "_term_pairs", None)
        out, seen = [], set()
        if pairs:
            for m in glossary._pattern.finditer(masked):
                k = m.group(1).casefold()
                if k in seen or k not in pairs:
                    continue
                seen.add(k)
                out.append(pairs[k])
                if len(out) >= limit:
                    break
            return out
        lower_map = {k.lower(): (k, v) for k, v in glossary.terms.items()}
        for m in glossary._pattern.finditer(masked):
            k = m.group(1).lower()
            if k in seen or k not in lower_map:
                continue
            seen.add(k)
            out.append(lower_map[k])
            if len(out) >= limit:
                break
        return out
    except Exception:
        _swallowed()
        return []
