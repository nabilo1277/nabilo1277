#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
تحليل الملف قبل الترجمة — مثل «Analysis» في memoQ / Trados.

يوزّع كل سطر على فئة واحدة ويحسب الأسطر والكلمات والأحرف لكل فئة:

    مترجم مسبقاً · متجاوز · تطابق 100% من الذاكرة · تكرار داخل الملف
    تقريبي 95–99% · 85–94% · 75–84% · جديد

القاعدة (بترتيب الأسطر في الملف، لما يحتاج ترجمة فقط):
  • أول ظهور لجملة ← يُصنَّف حسب الذاكرة (100% / تقريبي / جديد).
  • كل ظهور لاحق لنفس الجملة حرفياً ← «تكرار» (يُترجم مرة واحدة فقط).

الكلمات تُعدّ بعد حذف الرموز ({player}، <b>، %s…) — فهي لا تُترجم.
البحث التقريبي مفهرس (كلمات مشتركة) بدل مقارنة كل سطر بكل الذاكرة.
بلا PySide6.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import difflib
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from utils.status import Status, get as status_of

# ── الفئات بالترتيب المعروض ──────────────────────────────────────
DONE, SKIP, TM100, REP, F95, F85, F75, NEW = (
    "done", "skip", "tm100", "rep", "f95", "f85", "f75", "new")
CATEGORIES = [DONE, SKIP, TM100, REP, F95, F85, F75, NEW]
LABELS_AR = {
    DONE:  "مترجم مسبقاً",
    SKIP:  "متجاوز",
    TM100: "تطابق 100% من الذاكرة",
    REP:   "تكرار داخل الملف",
    F95:   "تقريبي 95–99%",
    F85:   "تقريبي 85–94%",
    F75:   "تقريبي 75–84%",
    NEW:   "جديد — لا تطابق",
}
FREE = (TM100, REP)                 # لا تحتاج ترجمة جديدة
TODO = (F95, F85, F75, NEW)         # تحتاج عملاً

_WORD = re.compile(r"\d+(?:[.,]\d+)+|[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)
_CJK = re.compile(r"[\u3040-\u30FF\u3400-\u4DBF\u4E00-\u9FFF\uAC00-\uD7AF]")
_TOKEN = re.compile(r"[^\W_]{2,}", re.UNICODE)


_TAG_TRIGGER = re.compile(r"[{}<>\[\]%$\\]")


def _strip_tags(text: str) -> str:
    if not _TAG_TRIGGER.search(text):              # لا رموز ممكنة ← لا حاجة للبحث
        return text
    try:
        from translation_engine.inline_tags import find_tags
    except Exception:
        _swallowed()
        return text
    out, pos = [], 0
    for s, e in find_tags(text):
        out.append(text[pos:s])
        out.append(" ")
        pos = e
    out.append(text[pos:])
    return "".join(out)


def _plain(text: str) -> str:
    return _strip_tags((text or "").replace("\\n", " "))


def _words_of_plain(t: str) -> int:
    cjk = len(_CJK.findall(t))
    if cjk:
        t = _CJK.sub(" ", t)
    return cjk + len(_WORD.findall(t))


def word_count(text: str) -> int:
    """عدد الكلمات بلا الرموز؛ الصينية/اليابانية/الكورية: كل حرف كلمة."""
    if not text:
        return 0
    t = _plain(text)
    cjk = len(_CJK.findall(t))
    if cjk:
        t = _CJK.sub(" ", t)
    return cjk + len(_WORD.findall(t))


def char_count(text: str) -> int:
    return len(_strip_tags((text or "").replace("\\n", " ")).strip())


@dataclass
class Bucket:
    segments: int = 0
    words: int = 0
    chars: int = 0

    def add(self, w: int, c: int):
        self.segments += 1
        self.words += w
        self.chars += c


@dataclass
class AnalysisResult:
    buckets: Dict[str, Bucket] = field(default_factory=lambda: {c: Bucket() for c in CATEGORIES})
    category_of: List[Optional[str]] = field(default_factory=list)   # فئة كل سطر (None = فارغ)
    tm_target: Dict[int, str] = field(default_factory=dict)          # سطر ← ترجمة 100% من الذاكرة
    fuzzy_info: Dict[int, Tuple[float, str, str]] = field(default_factory=dict)
    top_repetitions: List[Tuple[str, int, int]] = field(default_factory=list)  # (نص، مرات، كلمات)
    tm_size: int = 0
    total: Bucket = field(default_factory=Bucket)
    cancelled: bool = False

    def words(self, cats: Iterable[str]) -> int:
        return sum(self.buckets[c].words for c in cats)

    @property
    def todo_words(self) -> int:
        return self.words(TODO)

    @property
    def free_words(self) -> int:
        return self.words(FREE)

    @property
    def remaining_words(self) -> int:
        return self.words(FREE + TODO)

    @property
    def saving_ratio(self) -> float:
        """نسبة ما توفّره الذاكرة والتكرارات من الكلمات المتبقية."""
        r = self.remaining_words
        return self.free_words / r if r else 0.0

    def rows(self):
        """(فئة، تسمية، أسطر، كلمات، أحرف، نسبة الكلمات) لكل فئة + المجموع."""
        tw = self.total.words or 1
        out = []
        for c in CATEGORIES:
            b = self.buckets[c]
            out.append((c, LABELS_AR[c], b.segments, b.words, b.chars, b.words / tw))
        return out

    def to_csv(self) -> str:
        lines = ["الفئة,الأسطر,الكلمات,الأحرف,النسبة"]
        for _c, label, seg, w, ch, pct in self.rows():
            lines.append(f"{label},{seg},{w},{ch},{pct:.1%}")
        t = self.total
        lines.append(f"المجموع,{t.segments},{t.words},{t.chars},100%")
        lines.append("")
        lines.append(f"للترجمة فعلياً (كلمات),{self.todo_words}")
        lines.append(f"توفير الذاكرة والتكرارات,{self.saving_ratio:.1%}")
        if self.top_repetitions:
            lines.append("")
            lines.append("الجملة الأكثر تكراراً,المرات,الكلمات")
            for text, n, w in self.top_repetitions:
                lines.append('"{}",{},{}'.format(text.replace('"', '""'), n, w))
        return "\n".join(lines) + "\n"


# ── فهرس الذاكرة ────────────────────────────────────────────────
class _TmIndex:
    def __init__(self, rows: List[Tuple[str, str]]):
        self.exact: Dict[str, str] = {}
        self.items: List[Tuple[str, str, str]] = []          # (source, lower, target)
        self.words: List[set] = []                            # مجموعة كلمات كل سطر (للترشيح السريع)
        self.index: Dict[str, List[int]] = defaultdict(list)
        for src, tgt in rows:
            if not src or tgt is None:
                continue
            s = src.strip()
            self.exact.setdefault(s, tgt)
            low = s.lower()
            i = len(self.items)
            self.items.append((s, low, tgt))
            toks = set(_TOKEN.findall(low))
            self.words.append(toks)
            for tok in toks:
                self.index[tok].append(i)

    def best_fuzzy(self, source: str, threshold: float = 0.75, max_candidates: int = 15):
        """أفضل تطابق تقريبي ≥ threshold، أو None.
        المرشّحون: الأسطر التي تشارك أندر 3 كلمات في الجملة (الكلمات الشائعة جداً لا تُفهرس)."""
        low = source.strip().lower()
        if len(low) < 3 or not self.items:
            return None
        cap = max(150, len(self.items) // 200)
        toks = [t for t in set(_TOKEN.findall(low)) if 0 < len(self.index.get(t, ())) <= cap]
        if not toks:
            return None
        toks.sort(key=lambda t: len(self.index[t]))
        hits: Counter = Counter()
        for tok in toks[:2]:
            hits.update(self.index[tok])
        L = len(low)
        # ١) ترشيح سريع: تشابه مجموعات الكلمات (Dice) — عمليات مجموعات بلغة C
        qset = set(_TOKEN.findall(low))
        qn = len(qset)
        ranked = []
        for i, _shared in hits.most_common(max_candidates * 4):
            sl = self.items[i][1]
            if not (0.6 * L <= len(sl) <= 1.67 * L):
                continue
            cs = self.words[i]
            dice = 2 * len(qset & cs) / (qn + len(cs))
            if dice >= threshold - 0.25:
                ranked.append((dice, i))
        if not ranked:
            return None
        ranked.sort(reverse=True)
        # ٢) النسبة الدقيقة على مستوى الأحرف (نفس مقياس الذاكرة) للأفضل فقط
        sm = difflib.SequenceMatcher(None, autojunk=False)
        sm.set_seq2(low)
        best = None
        for _wr, i in ranked[:2]:
            s, sl, tgt = self.items[i]
            sm.set_seq1(sl)
            if sm.real_quick_ratio() < threshold or sm.quick_ratio() < threshold:
                continue
            r = sm.ratio()
            if r >= threshold and (best is None or r > best[0]):
                best = (r, s, tgt)
        return best


def load_tm_rows(tm, source_lang: str, target_lang: str) -> List[Tuple[str, str]]:
    """كل أزواج الذاكرة للغتين (قراءة واحدة)."""
    if tm is None:
        return []
    try:
        with tm._lock:
            cur = tm._conn.execute(
                "SELECT source, target FROM tm WHERE source_lang=? AND target_lang=?",
                (source_lang, target_lang))
            return cur.fetchall()
    except Exception:
        _swallowed()
        return []


def analyze(entries: List[dict], tm_rows: Optional[List[Tuple[str, str]]] = None,
            progress: Optional[Callable[[int, int], bool]] = None,
            fuzzy: bool = True) -> AnalysisResult:
    """
    يحلّل الأسطر. progress(i, total) يُستدعى دورياً — يُرجع False للإلغاء.
    """
    res = AnalysisResult()
    idx = _TmIndex(tm_rows or [])
    res.tm_size = len(idx.items)
    seen: Dict[str, int] = {}            # جملة ← أول سطر
    rep_count: Counter = Counter()
    first_cat: Dict[str, str] = {}
    n = len(entries)

    for i, e in enumerate(entries):
        if progress and i % 500 == 0 and progress(i, n) is False:
            res.cancelled = True
            break
        val = e.get("value") or ""
        src = val.strip()
        if not src:
            res.category_of.append(None)
            continue
        plain = _plain(val)
        w, c = _words_of_plain(plain), len(plain.strip())
        res.total.add(w, c)
        st = status_of(e)
        tr = (e.get("translated") or "").strip()
        if st == Status.SKIP:
            cat = SKIP
        elif st.is_final and tr:
            cat = DONE
        elif src in seen:
            cat = REP
            rep_count[src] += 1
            if first_cat.get(src) == TM100:
                res.tm_target[i] = idx.exact[src]
        else:
            seen[src] = i
            if src in idx.exact:
                cat = TM100
                res.tm_target[i] = idx.exact[src]
            else:
                best = idx.best_fuzzy(src) if fuzzy else None
                if best is None:
                    cat = NEW
                else:
                    r = best[0]
                    cat = F95 if r >= 0.95 else F85 if r >= 0.85 else F75
                    res.fuzzy_info[i] = best
            first_cat[src] = cat
        res.buckets[cat].add(w, c)
        res.category_of.append(cat)

    if progress and not res.cancelled:
        progress(n, n)
    # الأكثر توفيراً أولاً: (عدد المرات − 1) × الكلمات، ثم عدد المرات
    top = [(t, k + 1, word_count(t)) for t, k in rep_count.most_common(200)]
    top.sort(key=lambda x: (-(x[1] - 1) * x[2], -x[1], x[0]))
    res.top_repetitions = top[:15]
    return res


# ── التكرارات أثناء التحرير ─────────────────────────────────────
# حالات يجوز أن يُكتب فوقها بالنشر التلقائي (غير مؤكدة)
_OVERWRITABLE = (Status.NEW, Status.ERROR, Status.FUZZY, Status.PENDING)


class RepetitionIndex:
    """فهرس «النص الأصلي → أرقام الأسطر» يُبنى مرة لكل ملف؛ يجعل النشر فورياً حتى في 150 ألف سطر."""

    def __init__(self, entries: List[dict]):
        self.entries = entries
        self.size = len(entries)
        self.groups: Dict[str, List[int]] = {}
        for i, e in enumerate(entries):
            k = (e.get("value") or "").strip()
            if k:
                self.groups.setdefault(k, []).append(i)

    def valid_for(self, entries: List[dict]) -> bool:
        return self.entries is entries and self.size == len(entries)

    def group(self, idx: int) -> List[int]:
        k = (self.entries[idx].get("value") or "").strip()
        return self.groups.get(k, []) if k else []

    def count(self, idx: int) -> int:
        return len(self.group(idx))


def repetition_targets(entries: List[dict], idx: int,
                       index: Optional[RepetitionIndex] = None) -> List[int]:
    """الأسطر الأخرى بنفس النص الأصلي حرفياً، والتي لم تُترجم بعد (أو ترجمتها غير مؤكدة)."""
    src = (entries[idx].get("value") or "").strip()
    if not src:
        return []
    if index is not None and index.valid_for(entries):
        cands = index.group(idx)
    else:
        cands = [j for j, e in enumerate(entries) if (e.get("value") or "").strip() == src]
    return [j for j in cands if j != idx and status_of(entries[j]) in _OVERWRITABLE]


def _rewrap(core: str, original: str) -> str:
    """يُلبس الترجمة مسافات بداية/نهاية الأصل الخاص بهذا السطر (كما يفعل تطبيق التعديل)."""
    lead = len(original) - len(original.lstrip())
    trail = len(original) - len(original.rstrip())
    return (original[:lead] if lead else "") + core + (original[len(original) - trail:] if trail else "")


def propagate(entries: List[dict], idx: int, status: str = "edited",
              index: Optional[RepetitionIndex] = None) -> List[int]:
    """ينشر ترجمة السطر idx إلى تكراراته؛ يُرجع الأسطر التي تغيّرت."""
    tr = entries[idx].get("translated") or ""
    core = tr.strip()
    if not core or tr == entries[idx].get("value"):
        return []
    changed = []
    for j in repetition_targets(entries, idx, index):
        entries[j]["translated"] = _rewrap(core, entries[j].get("value") or "")
        entries[j]["status"] = status
        changed.append(j)
    return changed


def repetition_counts(entries: List[dict]) -> Counter:
    return Counter((e.get("value") or "").strip() for e in entries if (e.get("value") or "").strip())
