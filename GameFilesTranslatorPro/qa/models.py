#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
نماذج البيانات لفحص الجودة — بلا أي اعتماد على PySide6.
تُستخدم من الواجهة الرسومية ومن سطر الأوامر معاً.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections import Counter
from dataclasses import dataclass, field, asdict
from enum import IntEnum
from typing import Dict, Iterable, List, Optional


# ══════════════════════════════════════════════════════════════════
#  الخطورة
# ══════════════════════════════════════════════════════════════════

class Severity(IntEnum):
    """خطورة المشكلة. القيمة العددية تُستخدم للترتيب والتصفية."""
    INFO  = 1
    WARN  = 2
    ERROR = 3

    @property
    def ar(self) -> str:
        return {1: "معلومة", 2: "تحذير", 3: "خطأ"}[int(self)]

    @property
    def en(self) -> str:
        return {1: "Info", 2: "Warning", 3: "Error"}[int(self)]

    @property
    def glyph(self) -> str:
        # رموز موجودة في كل الخطوط (لا emoji ⇒ لا مربعات)
        return {1: "i", 2: "!", 3: "×"}[int(self)]

    @property
    def color(self) -> str:
        return {1: "#5ac8ff", 2: "#fbbf24", 3: "#f87171"}[int(self)]

    @classmethod
    def parse(cls, value) -> "Severity":
        if isinstance(value, cls):
            return value
        text = str(value or "").strip().lower()
        return {
            "error": cls.ERROR, "err": cls.ERROR, "خطأ": cls.ERROR,
            "warn": cls.WARN, "warning": cls.WARN, "تحذير": cls.WARN,
            "info": cls.INFO, "معلومة": cls.INFO,
        }.get(text, cls.WARN)


# ══════════════════════════════════════════════════════════════════
#  تصنيفات القواعد
# ══════════════════════════════════════════════════════════════════

CATEGORIES = {
    "completeness": ("الاكتمال", "Completeness"),
    "placeholders": ("المتغيّرات والوسوم", "Placeholders & Tags"),
    "structure":    ("البنية", "Structure"),
    "arabic":       ("جودة العربية", "Arabic Quality"),
    "consistency":  ("الاتساق", "Consistency"),
    "format":       ("التنسيق والطول", "Format & Length"),
}


def category_ar(cat: str) -> str:
    return CATEGORIES.get(cat, (cat, cat))[0]


def category_en(cat: str) -> str:
    return CATEGORIES.get(cat, (cat, cat))[1]


# ══════════════════════════════════════════════════════════════════
#  المشكلة
# ══════════════════════════════════════════════════════════════════

@dataclass
class Issue:
    """مشكلة واحدة في سطر واحد."""
    rule_id:  str
    severity: Severity
    message:  str                     # شرح عربي مختصر
    entry_index: int = -1
    key:      str = ""
    source:   str = ""
    target:   str = ""
    detail:   str = ""                # شرح إنجليزي/تفصيلي للتصدير
    hint:     str = ""                # ما الذي تفعله
    category: str = ""
    fixable:  bool = False
    fixed_text: Optional[str] = None  # النص بعد الإصلاح الآمن (إن أمكن)
    rule_name: str = ""               # اسم القاعدة بالعربية
    waived:   bool = False

    # ── بصمة ثابتة: تتغيّر إذا تغيّر النص ⇒ الإعفاء القديم لا يخفي مشكلة جديدة
    @property
    def signature(self) -> str:
        raw = "\x1f".join([self.rule_id, self.key, self.source, self.target])
        return hashlib.sha1(raw.encode("utf-8", "replace")).hexdigest()[:16]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["severity"] = int(self.severity)
        d["severity_name"] = self.severity.ar
        d["signature"] = self.signature
        return d


# ══════════════════════════════════════════════════════════════════
#  التقرير
# ══════════════════════════════════════════════════════════════════

@dataclass
class QAReport:
    """نتيجة فحص كاملة + إحصاءات جاهزة للعرض والتصدير."""
    issues: List[Issue] = field(default_factory=list)
    entries_total: int = 0
    entries_checked: int = 0
    entries_skipped: int = 0
    entries_clean: int = 0
    waived: int = 0
    duration_ms: int = 0
    file_name: str = ""
    app_version: str = ""
    timestamp: float = field(default_factory=time.time)
    rules_run: int = 0
    disabled_rules: List[str] = field(default_factory=list)
    truncated: bool = False                     # تجاوزنا سقف تخزين المشاكل
    # عقوبة كل سطر (1.0 نظيف · 0.6 تحذير · 0.0 خطأ) — تُحسب لكل الأسطر
    # حتى لو لم تُخزَّن كل المشاكل، فالدرجة تبقى صحيحة مع سقف التخزين.
    penalty: Dict[int, float] = field(default_factory=dict)
    affected: set = field(default_factory=set)
    skipped_idx: set = field(default_factory=set)               # للفحص الجزئي (recheck)
    waived_idx: Dict[int, int] = field(default_factory=dict)

    # ── إحصاءات مشتقّة ───────────────────────────────────────────
    def count(self, severity: Severity) -> int:
        return sum(1 for i in self.issues if i.severity == severity)

    @property
    def errors(self) -> int:
        return self.count(Severity.ERROR)

    @property
    def warnings(self) -> int:
        return self.count(Severity.WARN)

    @property
    def infos(self) -> int:
        return self.count(Severity.INFO)

    @property
    def total(self) -> int:
        return len(self.issues)

    @property
    def affected_entries(self) -> int:
        if self.affected:
            return len(self.affected)
        return len({i.entry_index for i in self.issues if i.entry_index >= 0})

    def by_rule(self) -> Dict[str, int]:
        c: Counter = Counter()
        for i in self.issues:
            c[i.rule_id] += 1
        return dict(c.most_common())

    def by_category(self) -> Dict[str, int]:
        c: Counter = Counter()
        for i in self.issues:
            c[i.category] += 1
        return dict(c.most_common())

    @property
    def score(self) -> int:
        """
        درجة الجودة 0–100 = متوسط سلامة الأسطر المفحوصة.
          سطر نظيف = 1.0 · تحذير = 0.6 · خطأ = 0.0  (الأسوأ يحكم السطر)

        تُحسب من `penalty` الذي يبنيه الفاحص لكل سطر فعلي، لا من قائمة
        المشاكل المخزّنة — وإلا صار السقف (max_issues) يُجمّل الدرجة كذباً.
        """
        n = max(self.entries_checked, 1)
        penalty = self.penalty
        if not penalty:
            penalty = {}
            for i in self.issues:
                if i.entry_index < 0:
                    continue
                if i.severity == Severity.ERROR:
                    penalty[i.entry_index] = 0.0
                elif i.severity == Severity.WARN:
                    penalty.setdefault(i.entry_index, 0.6)
        got = sum(penalty.get(idx, 1.0) for idx in range(n))
        return max(0, min(100, round(100.0 * got / n)))

    @property
    def grade(self) -> str:
        s = self.score
        return "A+" if s >= 98 else "A" if s >= 94 else "B" if s >= 85 \
            else "C" if s >= 72 else "D" if s >= 60 else "E"

    @property
    def pass_rate(self) -> float:
        """نسبة الأسطر الخالية تماماً من المشاكل."""
        if not self.entries_checked:
            return 100.0
        return round(100.0 * self.entries_clean / self.entries_checked, 1)

    @property
    def verdict_ar(self) -> str:
        s = self.score
        if s >= 94:
            return "جاهزة للإصدار"
        if s >= 85:
            return "جيدة — تحتاج مراجعة بسيطة"
        if s >= 72:
            return "مقبولة — راجع التحذيرات"
        if s >= 60:
            return "تحتاج عملاً قبل الإصدار"
        return "غير جاهزة — أخطاء حرجة"

    def sorted_issues(self) -> List[Issue]:
        """الأخطر أولاً، ثم الأقدم في الملف."""
        return sorted(self.issues, key=lambda i: (-int(i.severity), i.entry_index))

    def to_dict(self) -> dict:
        return {
            "meta": {
                "file": self.file_name,
                "app_version": self.app_version,
                "timestamp": self.timestamp,
                "duration_ms": self.duration_ms,
                "rules_run": self.rules_run,
                "disabled_rules": self.disabled_rules,
            },
            "summary": {
                "entries_total": self.entries_total,
                "entries_checked": self.entries_checked,
                "entries_skipped": self.entries_skipped,
                "entries_clean": self.entries_clean,
                "affected_entries": self.affected_entries,
                "errors": self.errors,
                "warnings": self.warnings,
                "infos": self.infos,
                "waived": self.waived,
                "truncated": self.truncated,
                "score": self.score,
                "grade": self.grade,
                "pass_rate": self.pass_rate,
                "verdict": self.verdict_ar,
                "by_rule": self.by_rule(),
                "by_category": self.by_category(),
            },
            "issues": [i.to_dict() for i in self.sorted_issues()],
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)


# ══════════════════════════════════════════════════════════════════
#  الإعفاءات (Waivers)
# ══════════════════════════════════════════════════════════════════

class WaiverStore:
    """
    إعفاءات محفوظة بين الجلسات: «هذه المشكلة مقصودة، لا تُظهرها».
    المفتاح = بصمة المشكلة (قاعدة + مفتاح + نص المصدر + الترجمة)،
    فأي تعديل على النص يُلغي الإعفاء تلقائياً ويعيد المشكلة للظهور.
    """

    def __init__(self, path: Optional[str] = None):
        self.path = path
        self._data: Dict[str, dict] = {}
        if path:
            self.load()

    def load(self) -> None:
        """ملف تالف ⇒ نسخة منه + ‎.bak‎ + إشعار؛ ملف مقفل ⇒ لا كتابة فوقه (utils/json_store)."""
        from utils import errors
        from utils.json_store import read_json
        raw, problem, writable = read_json(self.path, dict, "التجاوزات المحفوظة")
        self._no_write = not writable
        if problem:
            errors.problem(problem)
        self._data = {k: v for k, v in (raw or {}).items() if isinstance(v, dict)}

    def save(self) -> bool:
        if not self.path or getattr(self, "_no_write", False):
            return False
        from utils.json_store import write_json
        try:
            write_json(self.path, self._data, expect=dict)
            return True
        except OSError as exc:
            from utils import errors
            errors.save_failed("التجاوزات المحفوظة", self.path, exc)
            return False

    def is_waived(self, issue: Issue) -> bool:
        return issue.signature in self._data

    def add(self, issue: Issue, reason: str = "") -> None:
        self._data[issue.signature] = {
            "rule": issue.rule_id, "key": issue.key,
            "reason": reason, "at": time.time(),
        }

    def remove(self, issue: Issue) -> None:
        self._data.pop(issue.signature, None)

    def purge_missing(self, keep: Iterable[str]) -> int:
        keep_set = set(keep)
        drop = [k for k in self._data if k not in keep_set]
        for k in drop:
            del self._data[k]
        return len(drop)

    def __len__(self) -> int:
        return len(self._data)
