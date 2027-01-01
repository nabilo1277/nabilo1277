#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ملف الأنماط المخصصة (custom_patterns.json) — قراءة/كتابة آمنة + اختيار النمط لملف.

• الكتابة ذرّية (ملف مؤقت ← fsync ← استبدال) مع نسخة احتياطية ‎.bak‎ من آخر ملف سليم.
• ملف تالف لا يُعامَل كأنه فارغ: القراءة تجرّب ‎.bak‎، والكتابة فوق ملف تالف مرفوضة
  (كان أول حفظ بعد التلف يمسح كل الأنماط).
• «enabled": false‎ ← النمط معطّل. «extensions»: قائمة امتدادات؛ فارغة/غائبة = كل الملفات.
• pick_pattern: نفس منطق الكشف القديم بالضبط (الأعلى مطابقة يفوز، عتبة 15%،
  نمط حقول JSON المطابق يتقدّم) — مصدر واحد للنافذة الرئيسية ومدير الأنماط.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import json
import os
import re
import shutil
import tempfile
from typing import Iterable, Optional

STRUCTURAL_TYPE = "xml_structural"
JSON_FIELDS_TYPE = "json_fields"
JSON_PATHS_TYPE = "json_paths"
BINARY_STRINGS_TYPE = "binary_strings"


class PatternFileError(Exception):
    """ملف الأنماط موجود لكن تعذّرت قراءته (ولا نسخة احتياطية سليمة)."""


def _read(path: str) -> list[dict]:
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if isinstance(data, list):
        pats = data
    elif isinstance(data, dict):
        pats = data.get("patterns", [])
    else:
        raise ValueError("unexpected JSON root")
    if not isinstance(pats, list):
        raise ValueError("'patterns' is not a list")
    return [p for p in pats if isinstance(p, dict)]


_PATTERNS_CACHE: dict[str, tuple[int, int, list[dict], str]] = {}


def read_patterns(path: str) -> tuple[list[dict], str]:
    """(الأنماط، ملاحظة). الملاحظة غير فارغة إذا كان الملف تالفاً واستُعملت النسخة الاحتياطية.
    يرفع PatternFileError إذا كان الملف تالفاً ولا نسخة احتياطية سليمة."""
    path = os.path.normpath(path)
    try:
        st = os.stat(path)
    except OSError:
        _PATTERNS_CACHE.pop(path, None)
        return [], ""
    mtime_ns = int(getattr(st, "st_mtime_ns", st.st_mtime * 1_000_000_000))
    size = int(st.st_size)
    cached = _PATTERNS_CACHE.get(path)
    if cached is not None and cached[0] == mtime_ns and cached[1] == size:
        return [dict(p) for p in cached[2]], cached[3]
    try:
        pats = _read(path)
        _PATTERNS_CACHE[path] = (mtime_ns, size, pats, "")
        return [dict(p) for p in pats], ""
    except Exception as exc:
        bak = path + ".bak"
        if os.path.exists(bak):
            try:
                pats = _read(bak)
                note = "ملف الأنماط تالف ({}) — عُرضت آخر نسخة احتياطية سليمة.".format(exc)
                _PATTERNS_CACHE[path] = (mtime_ns, size, pats, note)
                return [dict(p) for p in pats], note
            except Exception:
                _swallowed()
        raise PatternFileError(str(exc)) from exc


def load_patterns(path: str) -> list[dict]:
    """للكشف التلقائي: لا يرفع أبداً (تالف بلا نسخة احتياطية ⇒ قائمة فارغة)."""
    try:
        return read_patterns(path)[0]
    except Exception:
        _swallowed()
        return []


def save_patterns(path: str, patterns: Iterable[dict]) -> None:
    """كتابة ذرّية. يرفض الكتابة فوق ملف تالف (يُنقل جانباً أولاً باسم ‎.corrupt‎)."""
    path = os.path.normpath(path)
    pats = [dict(p) for p in patterns]
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, exist_ok=True)
    if os.path.exists(path):
        try:
            _read(path)
            shutil.copy2(path, path + ".bak")          # آخر نسخة سليمة
        except Exception:
            # لا نمسح ملفاً تالفاً: نحتفظ به للتحقيق/الاستعادة اليدوية
            _swallowed()
            try:
                shutil.copy2(path, path + ".corrupt")
            except Exception:
                _swallowed()
    fd, tmp = tempfile.mkstemp(prefix=".patterns-", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"patterns": pats}, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ── النطاق والتفعيل ─────────────────────────────────────────────────
def is_enabled(p: dict) -> bool:
    return p.get("enabled", True) is not False


def extensions_of(p: dict) -> list[str]:
    return [str(e).lower() for e in (p.get("extensions") or []) if str(e).strip()]


def applies_to(p: dict, file_path: str | None) -> bool:
    """مفعّل + الامتداد ضمن نطاقه (أو بلا نطاق = كل الملفات)."""
    if not is_enabled(p):
        return False
    exts = extensions_of(p)
    if not exts or not file_path:
        return True
    return os.path.splitext(str(file_path))[1].lower() in exts


def kind_of(p: dict) -> str:
    t = p.get("type")
    if t == STRUCTURAL_TYPE:
        return "xml"
    if t == JSON_FIELDS_TYPE:
        return "json"
    if t == JSON_PATHS_TYPE:
        return "jsonp"
    if t == BINARY_STRINGS_TYPE:
        return "binary"
    return "text"


KIND_LABELS = {"text": "نصّي", "xml": "هيكلي XML", "json": "هيكلي JSON", "jsonp": "بالمثال (JSON · YAML · CSV)",
               "binary": "ثنائي بالمثال"}


# ── الكشف ───────────────────────────────────────────────────────────
_SAMPLE_LINES = 300  # تُوزّع على كامل الملف، لا على أول 4 MiB فقط
_COMMENT_STARTS = ("#", "//", ";")


def read_sample(file_path: str) -> tuple[str, list[str]]:
    """(بداية الملف نصاً، عيّنة 300 سطر غير تعليق).

    • الترميز بنفس كشف تحميل الملفات: كان يجرّب UTF-8 ثم Latin-1 فقط، فملف UTF-16 يُقرأ
      وبين كل حرفين NUL ولا يطابقه أي نمط محفوظ.
    • تُقرأ محتويات الملف كاملةً، ثم تؤخذ حتى 300 سطر موزّعة على كل أسطره النشطة.
      هذا يتيح العثور على النصوص التي تلي ترويسة أو بيانات تتجاوز 4 MiB.
      الأنماط قليلة المطابقة تستخدم حساب النسبة على كامل المحتوى.
    • ملف كل أسطره «تعليقات» (صيغة تبدأ أسطرها بـ # أو ;) ⇒ تُؤخذ أسطره كما هي.
    """
    try:
        from file_handlers.base_handler import read_text_file
        content = read_text_file(file_path)
    except OSError:
        return "", []
    except Exception:
        _swallowed()
        return "", []
    every = [l.strip() for l in content.splitlines() if l.strip()]
    lines = [l for l in every if not l.startswith(_COMMENT_STARTS)] or every
    if len(lines) > _SAMPLE_LINES:
        step = len(lines) / _SAMPLE_LINES
        lines = [lines[int(i * step)] for i in range(_SAMPLE_LINES)]
    return content, lines


def _content_lines(content: str) -> list[str]:
    every = [l.strip() for l in content.splitlines() if l.strip()]
    return [l for l in every if not l.startswith(_COMMENT_STARTS)] or every


def full_match_ratio(p: dict, file_path: str, content: Optional[str] = None) -> float:
    """نسبة أسطر الملف (كلها، لا العيّنة) التي يطابقها نمط نصّي سطري."""
    try:
        if content is None:
            content = read_sample(file_path)[0]
        lines = _content_lines(content)
        rx = re.compile(p.get("detect", ""))
        return (sum(1 for l in lines if rx.search(l)) / len(lines)) if lines else 0.0
    except Exception:
        _swallowed()
        return 0.0


def score_pattern(p: dict, file_path: str, content: str, sample: list[str]) -> tuple[float, float]:
    """(درجة الاختيار، نسبة المطابقة الخام 0..1). درجة الاختيار 0 = لا يُطبَّق."""
    kind = kind_of(p)
    try:
        if kind == "json":
            from file_handlers.json_fields_handler import detect_score as _json_score
            sim = _json_score(p, file_path, content)
            # نمط حقول JSON مطابق يتقدّم على أنماط Regex العامة
            return (0.5 + 0.5 * sim if sim >= 0.3 else 0.0), sim
        if kind == "jsonp":
            # نمط مسارات مطابق أدقّ من نمط الحقول ومن أنماط Regex
            from file_handlers.json_paths_handler import detect_score as _paths_score
            s = _paths_score(p, file_path, content)
            return s, s
        if kind == "binary":
            from file_handlers.binary_strings_handler import detect_score as _bin_score
            s = _bin_score(p, file_path, content)
            return s, s
        if kind == "xml":
            from file_handlers.xml_structural_handler import detect_score
            s = detect_score(p, file_path, content)
            return (s if s >= 0.15 else 0.0), s
        rx = p.get("detect", "")
        if not rx:
            return 0.0, 0.0
        from utils.wizard_helpers import text_pattern_problem
        if text_pattern_problem(p):
            # نمط مستورد/قديم بلا مجموعة نص أو بتعبير يجمّد المطابقة: لا يُطبَّق على الملفات
            return 0.0, 0.0
        if p.get("multiline"):
            n = len(re.findall(rx, content, re.MULTILINE | re.DOTALL))
            s = min(n / 10, 1.0)          # 10 تطابقات = 100%
        else:
            floor = p.get("min_match")
            if isinstance(floor, (int, float)) and 0 < floor < 0.15:
                # ملف نصوصه قليلة بين بيانات كثيرة (2 من 5000 سطر): المعالج يحفظ مع النمط
                # الحدّ الذي يناسب ملفه، ويُحسب على الأسطر كلها لأن العيّنة قد لا تصادفها.
                s = full_match_ratio(p, file_path, content)
                return (s if s >= floor else 0.0), s
            n = sum(1 for l in sample if re.search(rx, l))
            s = n / len(sample) if sample else 0.0
        return (s if s >= 0.15 else 0.0), s
    except re.error:
        return 0.0, 0.0
    except Exception:
        _swallowed()
        return 0.0, 0.0


def pick_pattern(patterns: Iterable[dict], file_path: str,
                 content: Optional[str] = None, sample: Optional[list[str]] = None):
    """(أفضل نمط أو None، {اسم: (درجة الاختيار، النسبة الخام)}) — المعطّل/خارج النطاق لا يُختار."""
    applicable = [p for p in patterns if applies_to(p, file_path)]
    scores: dict[str, tuple[float, float]] = {}
    if not applicable:
        return None, scores
    if content is None or sample is None:
        content, sample = read_sample(file_path)
    best, best_score = None, 0.0
    if not sample and not content:
        return None, scores
    for p in applicable:
        score, raw = score_pattern(p, file_path, content, sample)
        scores[p.get("name", "")] = (score, raw)
        if score > 0 and score > best_score:
            best_score, best = score, p
    return best, scores
