#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
عدّ حالات الأسطر بسرعة للملفات الضخمة (150 ألف سطر وأكثر).

كان العدّاد في شريط الحالة والشريط الجانبي يمرّان على كل الأسطر بعد أي تعديل
(وبعد كل دفعة ترجمة)، مع تطبيع الحالة لكل سطر وفحص الوسوم بتعبير نمطي —
نحو ربع ثانية من التجميد في كل مرة على ملف 150 ألف سطر.

الآن:
  • العدّ الكامل يُجمِّع حسب (نص الحالة، هل توجد ترجمة)، فيُطبَّع كل نص حالة مختلف
    مرة واحدة فقط بدل 150 ألف مرة.
  • وسوم النص الأصلي تُفحص مرة واحدة لكل ملف؛ وسوم الترجمة تُحفظ لكل نص ترجمة.
  • تحديث جزئي: حين يُعرف ما تغيّر (تعديل سطر، دفعة ترجمة) تُحدَّث تلك الأسطر فقط.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Iterable, Optional

from utils.status import Status, normalize

TAG_RE = re.compile(r'\{[^}]+\}|<[^>]+>|\[[^\]]+\]|<<[^>]+>>|\[\[[^\]]+\]\]')

_MEMO_MAX = 400_000


class StatusStats:
    """يحفظ مساهمة كل سطر ويجمعها؛ يُعاد البناء تلقائياً إن تغيّرت قائمة الأسطر نفسها."""

    def __init__(self, tag_re=TAG_RE):
        self._tag_re = tag_re
        self._entries = None
        self._n = -1
        self._keys = []          # (نص الحالة الخام، هل توجد ترجمة) لكل سطر
        self._tagf = []          # هل يحوي السطر وسماً (في الأصل أو الترجمة)
        self._vtag = []          # وسم في النص الأصلي — يُحسب مرة لكل ملف
        self._pairs = Counter()
        self._tags = 0
        self._trtag = {}         # ذاكرة: نص الترجمة ⇒ يحوي وسماً؟
        self._norm = {}          # ذاكرة: نص الحالة ⇒ Status

    # ── أدوات ────────────────────────────────────────────────────
    def _status_of(self, raw) -> Status:
        try:
            st = self._norm.get(raw)
        except TypeError:                     # حالة غير قابلة للتجزئة (نادر)
            return normalize(raw)
        if st is None:
            st = normalize(raw)
            self._norm[raw] = st
        return st

    def _tr_tag(self, tr: str) -> bool:
        r = self._trtag.get(tr)
        if r is None:
            if len(self._trtag) >= _MEMO_MAX:
                self._trtag = {}
            r = self._trtag[tr] = self._tag_re.search(tr) is not None
        return r

    def _contrib(self, i, e):
        raw = e.get("status", "")
        tr = e.get("translated", "")
        if tr.__class__ is str:
            has = bool(tr) and not tr.isspace()
        else:
            has = bool(str(tr or "").strip())
            tr = str(tr or "")
        try:
            hash(raw)
        except TypeError:
            raw = str(raw)
        tag = self._vtag[i] or (has and self._tr_tag(tr))
        return (raw, has), tag

    # ── واجهة ────────────────────────────────────────────────────
    def valid_for(self, entries) -> bool:
        return entries is self._entries and len(entries) == self._n

    def rebuild(self, entries):
        """عدّ كامل (مرة لكل ملف، أو حين لا يُعرف ما تغيّر)."""
        if not (entries is self._entries and len(entries) == self._n):
            search = self._tag_re.search
            self._vtag = [search(e.get("value", "") or "") is not None for e in entries]
        keys, tagf = [], []
        ka, ta = keys.append, tagf.append
        contrib = self._contrib
        for i, e in enumerate(entries):
            k, t = contrib(i, e)
            ka(k)
            ta(t)
        self._keys, self._tagf = keys, tagf
        self._pairs = Counter(keys)
        self._tags = sum(tagf)
        self._entries, self._n = entries, len(entries)

    def update(self, entries, indices: Optional[Iterable[int]] = None):
        """تحديث جزئي لأسطر معروفة؛ بلا indices (أو قائمة مختلفة) ⇒ عدّ كامل."""
        if indices is None or not self.valid_for(entries):
            self.rebuild(entries)
            return
        pairs = self._pairs
        for i in set(indices):
            if not (0 <= i < self._n):
                continue
            k, t = self._contrib(i, entries[i])
            old_k, old_t = self._keys[i], self._tagf[i]
            if k != old_k:
                pairs[old_k] -= 1
                if pairs[old_k] <= 0:
                    del pairs[old_k]
                pairs[k] += 1
                self._keys[i] = k
            if t != old_t:
                self._tags += 1 if t else -1
                self._tagf[i] = t

    def summary(self, is_translating: bool = False) -> dict:
        """نفس تعريفات العدّ القديمة في الشريط الجانبي وشريط الحالة."""
        c = dict.fromkeys(("untranslated", "translated", "fuzzy", "error", "skipped",
                           "pending", "edited", "pasted", "tm_only", "glossary_only"), 0)
        done = 0
        for (raw, has), n in self._pairs.items():
            st = self._status_of(raw)
            if st.is_final:
                done += n
            if st in (Status.DONE, Status.EDITED, Status.PASTED) and has:
                c["translated"] += n
            elif not has and st in (Status.NEW, Status.PENDING):
                c["untranslated"] += n
            if st == Status.FUZZY:
                c["fuzzy"] += n
            elif st == Status.ERROR:
                c["error"] += n
            elif st == Status.SKIP:
                c["skipped"] += n
            elif st == Status.EDITED:
                c["edited"] += n
            elif st == Status.PASTED:
                c["pasted"] += n
            if st == Status.PENDING and is_translating and not has:
                c["pending"] += n
            if str(raw).startswith("✅ TM"):
                c["tm_only"] += n
            elif str(raw).startswith("✅ GL"):
                c["glossary_only"] += n
        c["all"] = max(self._n, 0)
        c["done"] = done
        c["has_tags"] = self._tags
        return c
