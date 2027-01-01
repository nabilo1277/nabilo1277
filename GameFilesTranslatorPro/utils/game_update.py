#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج «تحديث اللعبة الذكي» (Game Update / Patch Migrator) — بلا اعتماد على Qt.

يعالج العيوب الخمسة المؤجّلة في دفتر العيوب (63-01 .. 63-05):
  • 63-01: اكتشاف تقدم النسخة السابقة حتى لو تغيّرت بصمة الملف أو انتقل إلى مجلد إصدار جديد.
  • 63-02: عدم محو الترجمة اليدوية عند تغيّر النص الأصلي في التحديث؛ يُعلَّم السطر بحالة
           «🔶 تغيّر الأصل» مع الاحتفاظ بالترجمة السابقة والنص الإنجليزي القديم (`old_value`)،
           ولا تدخل هذه الأسطر في الترجمة الآلية حتى يراجعها المستخدم أو يعتمدها.
  • 63-03: حفظ الأسطر المحذوفة والمعتمدة في ذاكرة الترجمة ضمن نطاق المشروع (`game`) وبثقة
           بشرية (`origin='human'`) لمنع تلوّث المشاريع أو طمس الترجمة اليدوية.
  • 63-04: خوارزمية محاذاة رباعية المراحل تدعم الملفات ذات المفاتيح والملفات بلا مفاتيح
           (أو ذات المفاتيح المرقّمة تلقائياً `line_001` / `0` / `[1]`) عبر الفهرس النصي
           والتشابه التقريبي (`SequenceMatcher`) مع مكافأة القرب الموضعي.
  • 63-05: بناء خطة ترحيل كاملة (`UpdatePlan`) تصنّف كل سطر إلى:
           (كما هو · تغيّر موضعه/مفتاحه · الأصل تغيّر · جديد · محذوف) مع تصدير تقرير
           التغييرات (Markdown / CSV / JSON) ودعم التراجع الجماعي بخطوة واحدة (`Ctrl+Z`).
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import csv
import difflib
import html
import io
import json
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

# ══════════════════════════════════════════════════════════════════
#  الثوابت والفئات
# ══════════════════════════════════════════════════════════════════

UNCHANGED = "unchanged"   # نفس الموضع ونفس النص الأصلي
MOVED     = "moved"       # نفس النص الأصلي لكن تغيّر رقم السطر أو المفتاح
CHANGED   = "changed"     # المفتاح ذاته (أو تشابه نصي عالٍ) لكن النص الأصلي تغيّر في التحديث
ADDED     = "added"       # سطر جديد في التحديث لم يسبق ترجمته
REMOVED   = "removed"     # سطر مترجم في النسخة القديمة حُذف من التحديث الجديد

CATEGORIES: Tuple[str, ...] = (CHANGED, MOVED, ADDED, UNCHANGED, REMOVED)

LABELS_AR: Dict[str, str] = {
    UNCHANGED: "كما هو (مطابق 100%)",
    MOVED:     "تغيّر موضعه / مفتاحه",
    CHANGED:   "الأصل تغيّر — للمراجعة",
    ADDED:     "جديد في التحديث",
    REMOVED:   "حُذف من اللعبة",
}

SHORT_LABELS_AR: Dict[str, str] = {
    UNCHANGED: "كما هو",
    MOVED:     "تغيّر موضعه",
    CHANGED:   "الأصل تغيّر",
    ADDED:     "جديد",
    REMOVED:   "محذوف",
}

# قيمة الحالة التي تُكتب في السطر المتغيّر أصله:
# تبدأ بـ 🔶 لتتوافق مع Status.FUZZY في العدّادات القديمة، وتحمل وسم «تغيّر الأصل»
# لتمييزها في مرشح «الأصل تغيّر» ومنع الكتابة الآلية فوقها.
CHANGED_STATUS = "🔶 تغيّر الأصل"

# مفاتيح موضعية/اصطناعية لا تعبّر عن هوية برمجية ثابتة للسطر
_POSITIONAL_KEY_RE = re.compile(
    r"^(?:"
    r"\d+"
    r"|(?:#|line|row|str|string|item|entry|idx|index|seg|segment|txt|text)[_:\-\s.]*\d+"
    r"|\[\d+\]"
    r")$",
    re.IGNORECASE,
)

_WORD_RE = re.compile(r"[^\W_]{2,}", re.UNICODE)
_DIFF_TOK_RE = re.compile(r"\w+|\s+|[^\w\s]", re.UNICODE)
_ARABIC_CH_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFC]")


def is_positional_key(key: str) -> bool:
    """هل المفتاح فارغ أو مجرد رقم تسلسلي يتغيّر عند إدراج سطر في الملف؟"""
    k = (key or "").strip()
    if not k:
        return True
    return bool(_POSITIONAL_KEY_RE.match(k))


def has_changed_marker(entry: Mapping[str, Any]) -> bool:
    """هل السطر معلَّم بأن نصه الأصلي تغيّر في تحديث اللعبة ويحتاج قرار المترجم؟"""
    if not isinstance(entry, Mapping):
        return False
    if entry.get("old_value"):
        return True
    st = str(entry.get("status", "") or "").strip()
    return st.startswith(("🔶 تغيّر", "⚠️"))


# ══════════════════════════════════════════════════════════════════
#  تمثيل عناصر الفروقات وخطة الترحيل
# ══════════════════════════════════════════════════════════════════

@dataclass
class DiffItem:
    category: str
    new_index: Optional[int] = None
    old_index: Optional[int] = None
    key: str = ""
    old_key: str = ""
    new_source: str = ""
    old_source: str = ""
    old_translation: str = ""
    old_status: str = ""
    similarity: float = 0.0
    note: str = ""
    pending_old_value: str = ""     # السطر القديم نفسه كان «🔶 تغيّر الأصل» ولم يُراجَع

    @property
    def similarity_pct(self) -> int:
        sim = max(0.0, min(1.0, self.similarity))
        pct = int(round(sim * 100))
        return 99 if (pct >= 100 and sim < 1.0) else pct

    @property
    def has_translation(self) -> bool:
        return bool((self.old_translation or "").strip()) or self.old_status in ("⏭️", "skip")


@dataclass
class UpdatePlan:
    items: List[DiffItem] = field(default_factory=list)
    old_file_name: str = ""
    new_file_name: str = ""
    old_saved_at: str = ""
    old_total: int = 0
    new_total: int = 0
    matched_by_stem: bool = False
    fingerprint_changed: bool = False
    warnings: List[str] = field(default_factory=list)

    @property
    def by_category(self) -> Dict[str, List[DiffItem]]:
        out: Dict[str, List[DiffItem]] = {c: [] for c in CATEGORIES}
        for it in self.items:
            out.setdefault(it.category, []).append(it)
        return out

    @property
    def unchanged_count(self) -> int:
        return sum(1 for it in self.items if it.category == UNCHANGED)

    @property
    def moved_count(self) -> int:
        return sum(1 for it in self.items if it.category == MOVED)

    @property
    def changed_count(self) -> int:
        return sum(1 for it in self.items if it.category == CHANGED)

    @property
    def added_count(self) -> int:
        return sum(1 for it in self.items if it.category == ADDED)

    @property
    def removed_count(self) -> int:
        return sum(1 for it in self.items if it.category == REMOVED)

    @property
    def reusable_count(self) -> int:
        """أسطر تُنقل ترجمتها بأمان تام (كما هو + تغيّر موضعه)."""
        return self.unchanged_count + self.moved_count

    @property
    def has_differences(self) -> bool:
        """هل يختلف الملف الجديد عن النسخة السابقة في أي سطر أو عدد؟"""
        return bool(self.moved_count or self.changed_count or self.removed_count
                    or (self.old_total and self.old_total != self.new_total))

    def counts(self) -> Dict[str, int]:
        return {
            "all": len(self.items),
            UNCHANGED: self.unchanged_count,
            MOVED: self.moved_count,
            CHANGED: self.changed_count,
            ADDED: self.added_count,
            REMOVED: self.removed_count,
        }

    # ── تقارير التصدير (63-05) ───────────────────────────────────
    def to_markdown(self) -> str:
        _o = lambda x: str(x or "").replace("\r", "").replace("\n", " ↵ ")   # سطر واحد في التقرير
        lines = [
            "# تقرير تحديث اللعبة — Game Files Translator Pro",
            "",
            f"- **الملف الجديد:** `{self.new_file_name or '—'}` ({self.new_total:,} سطر)",
            f"- **النسخة السابقة:** `{self.old_file_name or '—'}` ({self.old_total:,} سطر)",
            *[f"> ⚠ {w}" for w in self.warnings],
            "",
            "## ملخص الفروقات",
            "",
            "| الفئة | العدد | الوصف |",
            "|---|---:|---|",
            f"| 🟢 كما هو | {self.unchanged_count:,} | مطابق 100% في النص والموضع |",
            f"| 🔄 تغيّر موضعه/مفتاحه | {self.moved_count:,} | النص الأصلي مطابق لكن تغيّر رقم السطر أو المفتاح |",
            f"| ⚠️ الأصل تغيّر | {self.changed_count:,} | تغيّر النص الإنجليزي مع الاحتفاظ بترجمتك للمراجعة |",
            f"| 🆕 جديد | {self.added_count:,} | أسطر أُضيفت في التحديث الجديد |",
            f"| 🗑 محذوف | {self.removed_count:,} | أسطر مترجمة سابقاً لم تعد في الملف الجديد |",
            "",
        ]
        for cat in (CHANGED, MOVED, ADDED, REMOVED):
            sub = [it for it in self.items if it.category == cat]
            if not sub:
                continue
            lines.append(f"## {LABELS_AR[cat]} ({len(sub):,})")
            lines.append("")
            for it in sub[:200]:
                loc = f"#{it.new_index + 1}" if it.new_index is not None else f"(كان #{(it.old_index or 0) + 1})"
                k = f" `{it.key}`" if it.key else ""
                if cat == CHANGED:
                    lines.append(f"- **{loc}**{k} — ({it.note or f'تشابه {it.similarity_pct}%'})")
                    lines.append(f"  - **الأصل القديم:** {_o(it.old_source)}")
                    lines.append(f"  - **الأصل الجديد:** {_o(it.new_source)}")
                    lines.append(f"  - **ترجمتك السابقة:** {_o(it.old_translation)}")
                elif cat == MOVED:
                    lines.append(f"- **{loc}**{k} ({it.note}): `{_o(it.new_source)}` ← **{_o(it.old_translation)}**")
                elif cat == ADDED:
                    lines.append(f"- **{loc}**{k}: `{_o(it.new_source)}`")
                elif cat == REMOVED:
                    lines.append(f"- **{loc}**{k}: `{_o(it.old_source)}` — كانت مترجمة: **{_o(it.old_translation)}**")
            if len(sub) > 200:
                lines.append(f"- … و{len(sub) - 200:,} سطراً آخر.")
            lines.append("")
        return "\n".join(lines)

    def to_csv(self) -> str:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "category", "label_ar", "new_line", "old_line", "key", "old_key",
            "old_source", "new_source", "old_translation", "similarity_pct", "note"
        ])
        for it in self.items:
            writer.writerow([
                it.category,
                SHORT_LABELS_AR.get(it.category, it.category),
                (it.new_index + 1) if it.new_index is not None else "",
                (it.old_index + 1) if it.old_index is not None else "",
                it.key,
                it.old_key,
                it.old_source,
                it.new_source,
                it.old_translation,
                it.similarity_pct,
                it.note,
            ])
        return buf.getvalue()

    def to_json(self) -> str:
        payload = {
            "new_file": self.new_file_name,
            "old_file": self.old_file_name,
            "new_total": self.new_total,
            "old_total": self.old_total,
            "counts": self.counts(),
            "warnings": list(self.warnings),
            "items": [
                {
                    "category": it.category,
                    "new_index": it.new_index,
                    "old_index": it.old_index,
                    "key": it.key,
                    "old_key": it.old_key,
                    "old_source": it.old_source,
                    "new_source": it.new_source,
                    "old_translation": it.old_translation,
                    "similarity": round(it.similarity, 4),
                    "note": it.note,
                }
                for it in self.items
            ],
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)


# ══════════════════════════════════════════════════════════════════
#  استخراج السجلات القديمة (من ملف تقدم أو ملف لعبة مترجم سابق)
# ══════════════════════════════════════════════════════════════════

def _records_from_progress(old_data: Mapping[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """الحالة 1: قاموس ملف تقدّم (`.gtp_progress`) ⇒ سجلات مرتَّبة بالفهرس."""
    meta: Dict[str, Any] = {
        "file": str(old_data.get("file", "") or ""),
        "saved_at": str(old_data.get("saved_at", "") or ""),
        "total": int(old_data.get("entry_count") or old_data.get("total") or 0),
    }
    records: List[Dict[str, Any]] = []
    for sidx, item in (old_data.get("translations") or {}).items():
        if not isinstance(item, Mapping):
            continue
        try:
            idx = int(sidx)
        except (TypeError, ValueError):
            idx = len(records)
        tr = str(item.get("translated", "") or "")
        st = str(item.get("status", "") or "")
        if not tr.strip() and st not in ("⏭️", "skip"):
            continue
        if st in ("...", "", "pending") and tr.strip() == str(item.get("value", "") or "").strip():
            continue                      # سطر معلّق ترجمته = أصله: ليس ترجمة تُرحَّل
        rec = {
            "index": idx,
            "key": str(item.get("key", "") or ""),
            "value": str(item.get("value", "") or ""),
            "translated": tr,
            "status": st or "✅",
        }
        if item.get("old_value"):
            rec["old_value"] = str(item.get("old_value") or "")
        records.append(rec)
    records.sort(key=lambda r: r["index"])
    return records, meta


def _unprepare_if_displayed(text: str) -> str:
    """يفكّ «تجهيز العربية للعبة» إن كان الملف القديم محفوظاً بأشكال عرض مقلوبة."""
    try:
        from utils import game_arabic as GA
        if GA.state(text) == GA.PREPARED:
            return GA.unprepare(text)
    except Exception:
        _swallowed()
    return text


def _translation_from_value(item: Mapping[str, Any], idx: int, key: str, val: str,
                            new_by_key: Mapping[str, str],
                            new_entries: Optional[Sequence[Mapping[str, Any]]]):
    """ملف قديم مترجَم (العربية في `value`) ⇒ (النص الأصلي، الترجمة).

    الترجمة هي القيمة العربية، والأصل يُستعاد من الملف الجديد بنفس المفتاح
    البرمجي (موثوق)، وإلا من نفس الموضع (تخمين: يصحّ فقط إن لم تُدرج/تُحذف أسطر).
    يرجع (الأصل، الترجمة، الطريقة) والطريقة: key · pos · none · "".
    """
    if not val.strip() or not _ARABIC_CH_RE.search(val):
        return val, "", ""
    if key and not is_positional_key(key) and key in new_by_key \
            and not _ARABIC_CH_RE.search(new_by_key[key]):
        return new_by_key[key], val, "key"
    if new_entries and idx < len(new_entries):
        cand_val = str(new_entries[idx].get("value", "") or "")
        if cand_val and not _ARABIC_CH_RE.search(cand_val):
            return cand_val, val, "pos"
    return val, val, "none"


def _records_from_entries(old_data: Sequence[Any],
                          new_entries: Optional[Sequence[Mapping[str, Any]]]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """الحالة 2: قائمة أسطر ملف لعبة قديم أُعيد فتحه بمعالج الصيغة."""
    meta: Dict[str, Any] = {"file": "", "saved_at": "", "total": len(old_data)}
    new_by_key: Dict[str, str] = {}
    if new_entries:
        for ne in new_entries:
            k = str(ne.get("key", "") or "")
            if k and k not in new_by_key:
                new_by_key[k] = str(ne.get("value", "") or "")

    records: List[Dict[str, Any]] = []
    for idx, item in enumerate(old_data):
        if not isinstance(item, Mapping):
            continue
        key = str(item.get("key", "") or "")
        val = str(item.get("value", "") or "")
        tr = str(item.get("translated", "") or "")
        st = str(item.get("status", "") or "")
        how = ""
        if not tr.strip():
            val, tr, how = _translation_from_value(item, idx, key, val, new_by_key, new_entries)
            if tr:
                st = "✅"
        if not tr.strip() and st not in ("⏭️", "skip"):
            continue
        rec = {
            "index": idx,
            "key": key,
            "value": val,
            "translated": _unprepare_if_displayed(tr),
            "status": st or "✅",
        }
        if how == "pos":
            rec["guessed"] = True
            meta["guessed"] = meta.get("guessed", 0) + 1
        elif how == "none":
            rec["orphan"] = True
            meta["orphans"] = meta.get("orphans", 0) + 1
        if item.get("old_value"):
            rec["old_value"] = str(item.get("old_value") or "")
        records.append(rec)
    meta["line_count_differs"] = bool(new_entries is not None and len(old_data) != len(new_entries))
    return records, meta


def extract_old_records(
    old_data: Any,
    new_entries: Optional[Sequence[Mapping[str, Any]]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """يحوّل ملف التقدم (`.gtp_progress`) أو قائمة أسطر ملف قديم إلى قائمة سجلات موحّدة.

    يرجع `(records, meta)`:
      كل عنصر في `records`:
        `{"index": int, "key": str, "value": str, "translated": str, "status": str}`
    """
    if isinstance(old_data, Mapping) and isinstance(old_data.get("translations"), Mapping):
        return _records_from_progress(old_data)
    if isinstance(old_data, Sequence) and not isinstance(old_data, (str, bytes)):
        return _records_from_entries(old_data, new_entries)
    return [], {"file": "", "saved_at": "", "total": 0}


# ══════════════════════════════════════════════════════════════════
#  خوارزمية المحاذاة الذكية رباعية المراحل (63-01 .. 63-05)
# ══════════════════════════════════════════════════════════════════

def _similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    al, bl = a.strip().lower(), b.strip().lower()
    if al == bl:
        return 0.995
    return difflib.SequenceMatcher(None, al, bl, autojunk=False).ratio()


@dataclass
class _AlignContext:
    """حالة المحاذاة المشتركة بين المراحل: مَن استُهلك من الجديد ومَن من القديم."""

    new_entries: Sequence[Mapping[str, Any]]
    old_records: List[Dict[str, Any]]
    threshold: float
    used_new: set = field(default_factory=set)
    used_old: set = field(default_factory=set)
    matched: Dict[int, DiffItem] = field(default_factory=dict)
    positional_unreliable: bool = False

    @property
    def n_new(self) -> int:
        return len(self.new_entries)

    @property
    def n_old(self) -> int:
        return len(self.old_records)

    def new_key(self, j: int) -> str:
        return str(self.new_entries[j].get("key", "") or "")

    def new_value(self, j: int) -> str:
        return str(self.new_entries[j].get("value", "") or "")


def _item_from(ctx: _AlignContext, j: int, oi: int, *, category: str, similarity: float,
               note: str, key: Optional[str] = None, old_key: Optional[str] = None,
               new_source: Optional[str] = None) -> DiffItem:
    """يبني عنصر فرق مع تفعيله في الجديد والقديم في آن واحد (لا تكرار للاستهلاك)."""
    orec = ctx.old_records[oi]
    ctx.used_new.add(j)
    ctx.used_old.add(oi)
    item = DiffItem(
        category=category,
        new_index=j,
        old_index=orec["index"],
        key=ctx.new_key(j) if key is None else key,
        old_key=orec["key"] if old_key is None else old_key,
        new_source=ctx.new_value(j) if new_source is None else new_source,
        old_source=orec["value"],
        old_translation=orec["translated"],
        old_status=orec["status"],
        similarity=similarity,
        note=note,
    )
    item.pending_old_value = orec.get("old_value", "")
    ctx.matched[j] = item
    return item


# ── المرحلة 1: تطابق الموضع + النص الأصلي 100% ────────────────────
def _phase_in_place(ctx: _AlignContext) -> None:
    for oi, orec in enumerate(ctx.old_records):
        idx = orec["index"]
        oval = orec["value"]
        okey = orec["key"]
        if not (0 <= idx < ctx.n_new and idx not in ctx.used_new):
            continue
        nval = ctx.new_value(idx)
        nkey = ctx.new_key(idx)
        if orec.get("guessed") and ctx.positional_unreliable:
            if oval and oval == nval:
                _item_from(ctx, idx, oi, category=CHANGED, similarity=0.0,
                           note="مطابقة بالموضع فقط — غير مؤكدة (عدد الأسطر اختلف)",
                           key=nkey, old_key=okey, new_source=nval)
            continue
        if oval and oval == nval and (okey == nkey or is_positional_key(okey) or is_positional_key(nkey)):
            _item_from(ctx, idx, oi, category=UNCHANGED, similarity=1.0,
                       note="مطابق في النص والموضع", key=nkey, old_key=okey, new_source=nval)


def _index_unused_new(ctx: _AlignContext):
    """فهرسان للأسطر الجديدة غير المستهلكة: (مفتاح، نص) والنص وحده."""
    by_kv: Dict[Tuple[str, str], List[int]] = defaultdict(list)
    by_val: Dict[str, List[int]] = defaultdict(list)
    for j in range(ctx.n_new):
        if j in ctx.used_new:
            continue
        nval = ctx.new_value(j)
        if nval:
            by_kv[(ctx.new_key(j), nval)].append(j)
            by_val[nval].append(j)
    return by_kv, by_val


def _nearest(cands: List[int], old_pos: int) -> int:
    """أقرب موضع جديد للموضع القديم — يمنع ربط نص مكرَّر بسطر بعيد."""
    return min(cands, key=lambda j: abs(j - old_pos))


# ── المرحلة 2أ: نفس (المفتاح، النص) في موضع آخر ───────────────────
def _phase_same_pair_moved(ctx: _AlignContext) -> None:
    by_kv, _by_val = _index_unused_new(ctx)
    for oi, orec in enumerate(ctx.old_records):
        if oi in ctx.used_old:
            continue
        oval, okey = orec["value"], orec["key"]
        if not oval or orec.get("guessed") or orec.get("orphan"):
            continue
        target_j = next((j for j in by_kv.get((okey, oval), []) if j not in ctx.used_new), None)
        if target_j is None:
            continue
        _item_from(ctx, target_j, oi, category=MOVED, similarity=1.0,
                   note=f"انتقل من السطر #{orec['index'] + 1} إلى #{target_j + 1}",
                   new_source=oval)


# ── المرحلة 2ب: نفس النص تماماً مع مفتاح مختلف/بلا مفاتيح ──────────
def _phase_same_value_moved(ctx: _AlignContext) -> None:
    _by_kv, by_val = _index_unused_new(ctx)
    for oi, orec in enumerate(ctx.old_records):
        if oi in ctx.used_old:
            continue
        oval, okey = orec["value"], orec["key"]
        if not oval or orec.get("guessed") or orec.get("orphan"):
            continue
        cands = [j for j in by_val.get(oval, []) if j not in ctx.used_new]
        if not cands:
            continue
        old_pos = orec["index"]
        target_j = _nearest(cands, old_pos)
        nkey = ctx.new_key(target_j)
        if okey and nkey and okey != nkey and not is_positional_key(okey):
            note = f"تغيّر المفتاح ({okey} ← {nkey})"
        else:
            note = f"تغيّر الموضع (#{old_pos + 1} ← #{target_j + 1})"
        _item_from(ctx, target_j, oi, category=MOVED, similarity=1.0, note=note, new_source=oval)


# ── المرحلة 3: نفس المفتاح الدلالي مع تغيّر النص ───────────────────
def _phase_semantic_key(ctx: _AlignContext) -> None:
    by_semantic_key: Dict[str, List[int]] = defaultdict(list)
    for j in range(ctx.n_new):
        if j in ctx.used_new:
            continue
        nkey = ctx.new_key(j)
        if nkey and not is_positional_key(nkey) and ctx.new_value(j).strip():
            by_semantic_key[nkey].append(j)

    for oi, orec in enumerate(ctx.old_records):
        if oi in ctx.used_old:
            continue
        okey, oval = orec["key"], orec["value"]
        if not okey or is_positional_key(okey):
            continue
        if orec.get("orphan"):
            oval = ""
        cands = [j for j in by_semantic_key.get(okey, []) if j not in ctx.used_new]
        if not cands:
            continue
        old_pos = orec["index"]
        target_j = _nearest(cands, old_pos)
        sim = _similarity(oval, ctx.new_value(target_j)) if oval else 0.5
        _item_from(ctx, target_j, oi, category=CHANGED, similarity=sim, key=okey, old_key=okey,
                   note=f"نفس المفتاح · تشابه النص {DiffItem(CHANGED, similarity=sim).similarity_pct}%")


# ── المرحلة 4: تشابه نصي (مفاتيح مختلفة أو بلا مفاتيح) ────────────
_SIM_POOL_SMALL = 400          # ملفات صغيرة ⇒ مقارنة كاملة
_SIM_TOP_TOKENS = 6            # كلمات نادرة تُستعمل للتصفية
_SIM_TOKEN_CAP = 500           # كلمة منتشرة أكثر من هذا لا تُصفّي شيئاً
_SIM_NEIGHBOURHOOD = 15        # جوار الموضع القديم يُرشَّح دائماً
_SIM_POOL_CAP = 80             # أقصى مرشّحين لكل سطر قديم
_SIM_DIFFERENT_KEYS_FLOOR = 0.82   # مفتاحان برمجيان مختلفان: لا ربط بتشابه متوسط


def _similarity_pool(ctx: _AlignContext, rem_new: List[int], old_pos: int,
                     otoks: frozenset, token_index: Dict[str, List[int]]) -> List[int]:
    """مرشّحو السطر القديم: الكل في الملفات الصغيرة، وفهرس الكلمات في الكبيرة."""
    if len(rem_new) <= _SIM_POOL_SMALL:
        return rem_new
    hits: Counter = Counter()
    for t in sorted(otoks, key=lambda x: len(token_index.get(x, ())))[:_SIM_TOP_TOKENS]:
        lst = token_index.get(t, ())
        if len(lst) <= _SIM_TOKEN_CAP:
            hits.update(lst)
    for near_j in rem_new:
        if abs(near_j - old_pos) <= _SIM_NEIGHBOURHOOD:
            hits[near_j] += 1
    return [j for j, _ in hits.most_common(_SIM_POOL_CAP)]


def _similarity_pairs(ctx: _AlignContext, rem_old: List[int], rem_new: List[int]):
    """كل أزواج (قديم، جديد) التي تتجاوز العتبة، مع عقوبة خفيفة للبعد الموضعي."""
    token_index: Dict[str, List[int]] = defaultdict(list)
    new_lowers: Dict[int, str] = {}
    for j in rem_new:
        s = ctx.new_value(j).strip().lower()
        new_lowers[j] = s
        for t in frozenset(_WORD_RE.findall(s)):
            token_index[t].append(j)

    pairs: List[Tuple[float, float, int, int]] = []
    matcher = difflib.SequenceMatcher(None, autojunk=False)
    for oi in rem_old:
        orec = ctx.old_records[oi]
        olow = orec["value"].strip().lower()
        old_pos = orec["index"]
        okey = orec["key"]
        old_has_sem_key = bool(okey and not is_positional_key(okey))
        matcher.set_seq1(olow)
        for j in _similarity_pool(ctx, rem_new, old_pos, frozenset(_WORD_RE.findall(olow)), token_index):
            if j in ctx.used_new:
                continue
            nkey = ctx.new_key(j)
            new_has_sem_key = bool(nkey and not is_positional_key(nkey))
            req_sim = (max(ctx.threshold, _SIM_DIFFERENT_KEYS_FLOOR)
                       if (old_has_sem_key and new_has_sem_key and okey != nkey) else ctx.threshold)
            nlow = new_lowers[j]
            if not (0.35 * len(olow) <= len(nlow) <= 2.8 * len(olow)):
                continue
            matcher.set_seq2(nlow)
            if matcher.quick_ratio() < req_sim:
                continue
            sim = matcher.ratio()
            if sim < req_sim:
                continue
            dist_penalty = min(0.03, abs(j - old_pos) / max(1, ctx.n_new) * 0.03)
            pairs.append((sim - dist_penalty, sim, oi, j))
    pairs.sort(reverse=True)
    return pairs


_GAP_MIN_SIM = 0.80            # حد أدنى لقبول المطابقة بالترتيب داخل فجوة متساوية


def _phase_ordered_gaps(ctx: _AlignContext) -> None:
    """بين كل مرساتين مؤكدتين: إن تساوى عدد الأسطر القديمة والجديدة غير المربوطة
    فالأرجح أنها نفس الأسطر بنص معدَّل ⇒ تُربط بالترتيب إن كان التشابه عالياً.

    تختصر الملفات الكبيرة التي تغيّر معظم نصها من دقائق إلى ثوانٍ، ولا تربط إلا
    ما كانت مرحلة التشابه ستربطه غالباً (تشابه ≥ 80%).
    """
    if not ctx.old_records:
        return
    old_to_new: Dict[int, int] = {}
    for j, it in ctx.matched.items():
        old_to_new[it.old_index] = j
    free_new = [j for j in range(ctx.n_new)
                if j not in ctx.used_new and ctx.new_value(j).strip()]
    if not free_new:
        return
    import bisect
    gap: List[int] = []
    prev_j = -1

    def flush(next_j: int) -> None:
        if not gap:
            return
        if next_j <= prev_j:
            return
        lo = bisect.bisect_right(free_new, prev_j)
        hi = bisect.bisect_left(free_new, next_j)
        if hi - lo != len(gap):
            return
        for oi, j in zip(gap, free_new[lo:hi]):
            if j in ctx.used_new or oi in ctx.used_old:
                continue
            orec = ctx.old_records[oi]
            okey, nkey = orec["key"], ctx.new_key(j)
            if (okey and nkey and okey != nkey
                    and not is_positional_key(okey) and not is_positional_key(nkey)):
                continue
            sim = _similarity(orec["value"], ctx.new_value(j))
            if sim >= max(ctx.threshold, _GAP_MIN_SIM) and sim < 1.0:
                _item_from(ctx, j, oi, category=CHANGED, similarity=sim,
                           note=f"تشابه نصي {DiffItem(CHANGED, similarity=sim).similarity_pct}% (تغيّر الأصل)")

    for oi, orec in enumerate(ctx.old_records):
        if oi in ctx.used_old:
            j = old_to_new.get(orec["index"])
            if j is None:
                continue
            flush(j)
            gap = []
            if j > prev_j:
                prev_j = j
            continue
        if (orec["value"] or "").strip() and not orec.get("guessed") and not orec.get("orphan"):
            gap.append(oi)
    flush(ctx.n_new)


def _phase_similarity(ctx: _AlignContext) -> None:
    rem_old = [oi for oi in range(ctx.n_old)
               if oi not in ctx.used_old and (ctx.old_records[oi]["value"] or "").strip()
               and not ctx.old_records[oi].get("guessed") and not ctx.old_records[oi].get("orphan")]
    rem_new = [j for j in range(ctx.n_new)
               if j not in ctx.used_new and ctx.new_value(j).strip()]
    if not (rem_old and rem_new):
        return
    for _score, sim, oi, j in _similarity_pairs(ctx, rem_old, rem_new):
        if oi in ctx.used_old or j in ctx.used_new:
            continue
        _item_from(ctx, j, oi, category=CHANGED, similarity=sim,
                   note=f"تشابه نصي {DiffItem(CHANGED, similarity=sim).similarity_pct}% (تغيّر الأصل)")


# ── المرحلة 5: تجميع أسطر الملف الجديد + الأسطر المحذوفة ───────────
def _phase_collect(ctx: _AlignContext, plan: "UpdatePlan") -> None:
    for j in range(ctx.n_new):
        if j in ctx.matched:
            plan.items.append(ctx.matched[j])
            continue
        nval = ctx.new_value(j)
        if not nval.strip():
            continue
        plan.items.append(DiffItem(
            category=ADDED, new_index=j, old_index=None, key=ctx.new_key(j), old_key="",
            new_source=nval, old_source="", old_translation="", old_status="",
            similarity=0.0, note="سطر جديد في التحديث",
        ))

    for oi, orec in enumerate(ctx.old_records):
        if oi in ctx.used_old:
            continue
        plan.items.append(DiffItem(
            category=REMOVED, new_index=None, old_index=orec["index"],
            key=orec["key"], old_key=orec["key"], new_source="",
            old_source=orec["value"], old_translation=orec["translated"],
            old_status=orec["status"], similarity=0.0,
            note=f"حُذف من الملف الجديد (كان السطر #{orec['index'] + 1})",
        ))


def build_update_plan(
    new_entries: Sequence[Mapping[str, Any]],
    old_data: Any,
    *,
    similarity_threshold: float = 0.62,
    new_file_name: str = "",
    old_file_name: str = "",
    matched_by_stem: bool = False,
    fingerprint_changed: bool = False,
) -> UpdatePlan:
    """يبني خطة ترحيل ذكية: خمس مراحل محاذاة مرتَّبة من الأكيد إلى التقريبي."""
    old_records, meta = extract_old_records(old_data, new_entries=new_entries)
    plan = UpdatePlan(
        old_file_name=old_file_name or os.path.basename(meta.get("file", "")),
        new_file_name=new_file_name,
        old_saved_at=meta.get("saved_at", ""),
        old_total=meta.get("total") or len(old_records),
        new_total=len(new_entries),
        matched_by_stem=matched_by_stem,
        fingerprint_changed=fingerprint_changed,
    )

    ctx = _AlignContext(new_entries=new_entries, old_records=old_records,
                        threshold=similarity_threshold,
                        positional_unreliable=bool(meta.get("guessed") and meta.get("line_count_differs")))
    _phase_in_place(ctx)
    _phase_same_pair_moved(ctx)
    _phase_same_value_moved(ctx)
    _phase_semantic_key(ctx)
    _phase_ordered_gaps(ctx)
    _phase_similarity(ctx)
    _phase_collect(ctx, plan)

    guessed = int(meta.get("guessed") or 0)
    if guessed and ctx.positional_unreliable:
        plan.warnings.append(
            f"الملف القديم مترجَم بلا مفاتيح ثابتة وعدد أسطره ({meta.get('total', 0):,}) يختلف عن "
            f"الملف الجديد ({len(new_entries):,}): لا يمكن معرفة أين أُدرجت/حُذفت الأسطر، لذلك "
            f"وُضعت {guessed:,} ترجمة في «الأصل تغيّر» للمراجعة بدل نقلها كمؤكدة. "
            "الأفضل اختيار ملف التقدم (.gtp_progress) أو ملف اللعبة القديم الأصلي إن وُجد."
        )
    elif guessed:
        plan.warnings.append(
            f"الملف القديم مترجَم بلا مفاتيح ثابتة: رُبطت {guessed:,} ترجمة بحسب رقم السطر فقط "
            "(عدد الأسطر متساوٍ). راجع عيّنة قبل التطبيق."
        )
    if meta.get("orphans"):
        plan.warnings.append(
            f"{int(meta['orphans']):,} سطر مترجَم في الملف القديم لم يُعرف نصه الأصلي — يظهر في «محذوف» ولا يُحفظ في الذاكرة."
        )
    return plan


#  تطبيق خطة الترحيل على أسطر المشروع
# ══════════════════════════════════════════════════════════════════
def _apply_unchanged(ent: Dict[str, Any], tr: str, it: DiffItem) -> None:
    ent["translated"] = tr
    ent["status"] = it.old_status or "✅"
    for k in ("old_value", "old_key", "similarity"):
        ent.pop(k, None)
    # السطر القديم نفسه كان ينتظر المراجعة: أبقِ الشارة وأصلها القديم كي لا تضيع المقارنة
    if str(it.old_status or "").startswith(("🔶 تغيّر", "⚠️")):
        ent["status"] = CHANGED_STATUS
        if getattr(it, "pending_old_value", ""):
            ent["old_value"] = it.pending_old_value


def _keeps_current(ent: Mapping[str, Any], tr: str, edited: bool) -> bool:
    """هل في السطر الحالي ترجمة مختلفة أنجزها المستخدم ولا يجوز الكتابة فوقها بصمت؟"""
    if edited:
        return False
    cur = str(ent.get("translated", "") or "")
    if not cur.strip() or cur == tr:
        return False
    return not has_changed_marker(ent)


def _apply_moved(ent: Dict[str, Any], tr: str, it: DiffItem) -> None:
    _apply_unchanged(ent, tr, it)          # نفس الضمان: الترجمة تُنقل وتُمسح علامات التحديث


def _apply_changed(ent: Dict[str, Any], tr: str, it: DiffItem, *, approved: bool,
                   mark_changed: bool, tm_batch: List[Dict[str, str]]) -> str:
    """يعيد نوع التطبيق: approved · marked · none.

    63-02: بلا اعتماد صريح **لا نمحو الترجمة اليدوية** — نحفظها مع الأصل القديم
    وشارة «🔶 تغيّر الأصل» حتى يراجعها المترجم.
    """
    if approved:
        ent["translated"] = tr
        ent["status"] = "edited"
        for k in ("old_value", "old_key", "similarity"):
            ent.pop(k, None)
        if str(ent.get("value", "") or "").strip() and tr.strip():
            tm_batch.append({"source": ent["value"], "target": tr})
        return "approved"
    if not mark_changed:
        # لا تعليم ⇒ السطر يبقى بلا ترجمة ليُترجم من جديد، لكن الترجمة القديمة
        # لا تُرمى: تُحفظ مع أصلها القديم في ذاكرة الترجمة.
        if it.old_source.strip() and tr.strip() and it.old_source.strip() != tr.strip() \
                and it.similarity > 0.0:
            tm_batch.append({"source": it.old_source, "target": tr})
        return "none"
    ent["translated"] = tr
    ent["status"] = CHANGED_STATUS
    ent["old_value"] = it.old_source
    if it.old_key:
        ent["old_key"] = it.old_key
    ent["similarity"] = round(it.similarity, 3)
    return "marked"


def _removed_to_tm(it: DiffItem, tm_batch: List[Dict[str, str]]) -> None:
    """63-03: السطر المحذوف المترجَم يُحفظ في ذاكرة الترجمة (كتاريخ بشري)."""
    if (it.old_source.strip() and it.old_translation.strip()
            and it.old_status not in ("⏭️", "skip")
            and it.old_source.strip() != it.old_translation.strip()):
        tm_batch.append({"source": it.old_source, "target": it.old_translation})


def _flush_tm(tm, tm_batch: List[Dict[str, str]], *, game_name: str,
              source_lang: str, target_lang: str) -> int:
    if tm is None or not tm_batch:
        return 0
    try:
        return tm.batch_add(tm_batch, source_lang=source_lang, target_lang=target_lang,
                            game=game_name, origin="human")
    except TypeError:
        # توافق احتياطي إن لم تكن origin مضافة في كائن TM وهمي
        try:
            return tm.batch_add(tm_batch, source_lang=source_lang, target_lang=target_lang,
                                game=game_name)
        except Exception:
            _swallowed()
    except Exception:
        _swallowed()
    return 0


def apply_update_plan(
    entries: List[Dict[str, Any]],
    plan: UpdatePlan,
    *,
    apply_unchanged: bool = True,
    apply_moved: bool = True,
    mark_changed: bool = True,
    approve_changed_indices: Optional[Iterable[int]] = None,
    edited_translations: Optional[Mapping[int, str]] = None,
    tm: Any = None,
    save_removed_to_tm: bool = True,
    game_name: str = "",
    source_lang: str = "en",
    target_lang: str = "ar",
) -> Dict[str, int]:
    """يطبّق خطة الترحيل على `entries` ويعيد إحصائيات التطبيق."""
    approved_set = set(approve_changed_indices or ())
    edits = dict(edited_translations or {})
    stats = {
        "applied": 0,
        "unchanged": 0,
        "realigned": 0,
        "changed_marked": 0,
        "changed_approved": 0,
        "added": plan.added_count,
        "removed": plan.removed_count,
        "tm_saved": 0,
        "kept_current": 0,
    }
    tm_batch: List[Dict[str, str]] = []

    for it in plan.items:
        if it.category == REMOVED:
            if save_removed_to_tm:
                _removed_to_tm(it, tm_batch)
            continue

        idx = it.new_index
        if idx is None or not (0 <= idx < len(entries)):
            continue
        ent = entries[idx]
        tr = edits.get(idx, it.old_translation)

        if it.category in (UNCHANGED, MOVED, CHANGED) and idx not in approved_set \
                and _keeps_current(ent, tr, idx in edits):
            stats["kept_current"] += 1
            continue

        if it.category == UNCHANGED:
            if apply_unchanged:
                _apply_unchanged(ent, tr, it)
                stats["unchanged"] += 1
                stats["applied"] += 1
        elif it.category == MOVED:
            if apply_moved:
                _apply_moved(ent, tr, it)
                stats["realigned"] += 1
                stats["applied"] += 1
        elif it.category == CHANGED:
            outcome = _apply_changed(ent, tr, it, approved=idx in approved_set,
                                     mark_changed=mark_changed, tm_batch=tm_batch)
            if outcome == "approved":
                stats["changed_approved"] += 1
                stats["applied"] += 1
            elif outcome == "marked":
                stats["changed_marked"] += 1

    stats["tm_saved"] = _flush_tm(tm, tm_batch, game_name=game_name,
                                  source_lang=source_lang, target_lang=target_lang)
    return stats


def approve_changed_entry(entry: Dict[str, Any], new_translation: Optional[str] = None) -> bool:
    """يعتمد ترجمة سطر كان معلَّماً بـ «🔶 تغيّر الأصل» ويحوّله إلى `edited`."""
    if not isinstance(entry, dict):
        return False
    if new_translation is not None:
        entry["translated"] = new_translation
    if not str(entry.get("translated", "") or "").strip():
        return False
    entry["status"] = "edited"
    entry.pop("old_value", None)
    entry.pop("old_key", None)
    entry.pop("similarity", None)
    return True


# ══════════════════════════════════════════════════════════════════
#  إبراز الفروقات كلمة بكلمة (Inline Word Diff HTML)
# ══════════════════════════════════════════════════════════════════

def word_diff_html(
    old_text: str,
    new_text: str,
    *,
    ins_color: str = "#2fbf71",
    del_color: str = "#f05d5e",
) -> str:
    """يبني HTML يبرز الكلمات المحذوفة من النص القديم بالأحمر المشطوب
    والكلمات المضافة في النص الجديد بالأخضر المسطّر."""
    a = _DIFF_TOK_RE.findall(old_text or "")
    b = _DIFF_TOK_RE.findall(new_text or "")
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    esc = lambda xs: html.escape("".join(xs)).replace("\n", "<br>")
    out: List[str] = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            out.append(esc(a[i1:i2]))
            continue
        if i2 > i1:
            out.append(
                f"<s style='color:{del_color}; background:rgba(240,93,94,0.14);'>"
                f"{esc(a[i1:i2])}</s>"
            )
        if j2 > j1:
            if i2 > i1:
                out.append(" ")
            out.append(
                f"<u style='color:{ins_color}; background:rgba(47,191,113,0.14); font-weight:600;'>"
                f"{esc(b[j1:j2])}</u>"
            )
    return "".join(out)
