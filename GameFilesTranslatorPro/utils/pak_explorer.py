#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
utils/pak_explorer.py
=====================
«مستكشف Pak» — منطق بلا Qt: فتح أي حزمة UE (V1–V13)، إحصاء محتواها،
استخراج أي مدخل منها إلى قرص بأمان، وكشف عينات النصوص للمعاينة،
واستبدال مداخل وحفظ نسخة معدّلة ‎_P.pak‎ دون لمس الأصل.

المبدأ: العرض والاستبدال يكتبان حزمة جديدة فقط — الأصل لا يُمسّ أبداً.
"""

from __future__ import annotations

import os
import re
import shutil
from collections import Counter
from dataclasses import dataclass
from typing import List, Optional, Tuple

from file_handlers.pak_format import PakError, PakFile, parse_aes_key

TEXT_SAMPLE_LIMIT = 256 * 1024          # حجم المعاينة النصية (بايت)
_MIN_TEXT_SCORE = 0.85                  # نسبة المحارف المقروءة المطلوبة


def open_pak(path: str, key: str = "", oodle: str = "") -> PakFile:
    """يفتح الحزمة. يرمي PakEncryptedError/PakError برسائل مفهومة عند الفشل."""
    key_bytes = parse_aes_key(key) if (key or "").strip() else None
    if key.strip() and not key_bytes:
        raise PakError("مفتاح AES غير صالح — توقّعنا 64 حرفاً hex (أو base64).")
    return PakFile.open(path, key=key_bytes, oodle=(oodle or "").strip() or None)


_TRANSLATION_TOKENS = ("translation", "localization", "localisation", "loctext",
                       "stringtable", "globalstrings", "gametext", "l10n")


def is_translation_candidate(name: str) -> bool:
    """«مرشح ترجمة» — تخمين بالاسم فقط (لا يقرأ المحتوى): ملفات تعريب محتملة.
    التوكنات الطويلة مطابقة ضبابية؛ ولـ«Loc» وحدها نطابقها كمقطع كامل فقط حتى لا تُلتقط «locked»."""
    n = (name or "").lower()
    if any(tok in n for tok in _TRANSLATION_TOKENS):
        return True
    return any(seg == "loc" for seg in re.split(r"[^a-z0-9]+", n))


@dataclass(frozen=True)
class PakEntryRow:
    name: str
    ext: str
    size: int          # الحجم غير المضغوط
    compressed: bool
    encrypted: bool
    translation: bool = False


def list_entries(pak: PakFile) -> List[PakEntryRow]:
    rows = []
    for name, e in pak.entries.items():
        ext = os.path.splitext(name)[1].lower() or "(بلا امتداد)"
        rows.append(PakEntryRow(name=name, ext=ext, size=int(e.uncompressed or 0),
                                compressed=e.slot is not None, encrypted=bool(e.encrypted),
                                translation=is_translation_candidate(name)))
    rows.sort(key=lambda r: r.name.lower())
    return rows


def summarize(rows: List[PakEntryRow]) -> Counter:
    return Counter(r.ext for r in rows)


def format_size(n: int) -> str:
    if n >= 1 << 20:
        return f"{n / (1 << 20):.1f} MB"
    return f"{n / 1024:.0f} KB" if n else "—"


# ── مسار الحفظ المقترح ────────────────────────────────────────
def suggest_modified_path(path: str) -> str:
    """‎<الاسم>_P.pak‎ بجانب الأصل: لاحقة ‎_P‎ تعطيه أولوية الترقيع فيطغى على الأصل (UE)."""
    base, ext = os.path.splitext(path)
    return f"{base}_P{ext or '.pak'}"


def write_iostore_side_files(src_pak: str, out_pak: str) -> str:
    """ألعاب IoStore: نسخة من global.utoc/global.ucas باسم المخرَج — بدونها لا يركّب UE 5.6+ الحزمة."""
    from file_handlers.unreal_pak_handler import is_iostore_pak
    if not is_iostore_pak(src_pak):
        return ""
    sdir = os.path.dirname(os.path.abspath(src_pak))
    g_toc, g_cas = os.path.join(sdir, "global.utoc"), os.path.join(sdir, "global.ucas")
    out_base = os.path.splitext(out_pak)[0]
    if not (os.path.isfile(g_toc) and os.path.isfile(g_cas)):
        return "لعبة IoStore: لم يُعثر على global.utoc/global.ucas بجانب الحزمة الأصلية، فقد لا تقرأ اللعبة الحزمة الجديدة إلا إذا وُضع بجانبها ملفا UTOC و UCAS بنفس الاسم."
    for g, ext in ((g_toc, ".utoc"), (g_cas, ".ucas")):
        dst = out_base + ext
        tmp = dst + ".tmp"
        shutil.copyfile(g, tmp)
        os.replace(tmp, dst)
    return "لعبة IoStore (UE5): أُنشئ بجانب الحزمة ملفا UTOC و UCAS بنفس اسمها (نسخة من global) لأن المحرك لا يقرأ الحزمة بدونهما."


# ── الاستخراج الآمن ───────────────────────────────────────────
def sanitize_entry_path(name: str) -> Optional[str]:
    """يحوّل مسار مدخل داخل الحزمة إلى مسار نسبي آمن للقرص، أو None إن تعذّر."""
    rel = (name or "").replace("\\", "/").lstrip("/")
    # إزالة أي حرف محرك أقراص (C:) أو سلاشات زائدة
    if len(rel) >= 2 and rel[1] == ":":
        rel = rel[2:].lstrip("/")
    parts = []
    for part in rel.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            return None
        parts.append(part)
    return "/".join(parts) or None


def extract_entries(pak: PakFile, fh, names, dest_dir: str) -> Tuple[List[str], List[Tuple[str, str]]]:
    """يستخرج المداخل المحددة. يرجع (الملفات المحفوظة, [(الاسم, السبب) للمتخطّاة])."""
    saved: List[str] = []
    skipped: List[Tuple[str, str]] = []
    root = os.path.abspath(dest_dir)
    os.makedirs(root, exist_ok=True)
    used = set()
    for name in names:
        rel = sanitize_entry_path(name)
        entry = pak.entries.get(name)
        if rel is None:
            skipped.append((name, "مسار غير آمن داخل الحزمة"))
            continue
        if entry is None:
            skipped.append((name, "مدخل غير موجود في الفهرس"))
            continue
        if entry.deleted:
            skipped.append((name, "مدخل محذوف (مثبّت كمحذوف في اللعبة)"))
            continue
        dest = os.path.join(root, *rel.split("/"))
        dest_abs = os.path.abspath(dest)
        if not dest_abs.startswith(root + os.sep) and dest_abs != root:
            skipped.append((name, "مسار يتجاوز مجلد الوجهة"))
            continue
        # لا نكتب فوق ملف محفوظ في نفس الاستخراج
        if dest_abs.lower() in used:
            stem, ext = os.path.splitext(dest_abs)
            i = 2
            while f"{stem}_{i}{ext}".lower() in used:
                i += 1
            dest_abs = f"{stem}_{i}{ext}"
        try:
            data = pak.read_entry(fh, entry)
        except Exception as exc:
            skipped.append((name, f"تعذّرت القراءة: {exc}"))
            continue
        os.makedirs(os.path.dirname(dest_abs), exist_ok=True)
        tmp = dest_abs + ".part"
        with open(tmp, "wb") as out:
            out.write(data)
        os.replace(tmp, dest_abs)
        used.add(dest_abs.lower())
        saved.append(dest_abs)
    return saved, skipped


# ── معاينة النصوص ─────────────────────────────────────────────
def extract_text_sample(data: bytes, limit: int = TEXT_SAMPLE_LIMIT) -> Optional[Tuple[str, str]]:
    """إن بدا المحتوى نصاً مقروءاً يرجع (النص, الترميز) وإلا None. معاينة تقريبية فقط."""
    if not data:
        return None
    head = data[:limit]

    def _score(text: str) -> float:
        if not text:
            return 0.0
        good = sum(1 for ch in text
                   if ch in "\t\r\n" or (ch.isprintable() and ch not in "\ufffe\uffff"))
        return good / len(text)

    best = None
    for enc in ("utf-8", "utf-16-le", "utf-16-be"):
        try:
            text = head.decode(enc)
        except (UnicodeDecodeError, ValueError):
            continue
        score = _score(text)
        if score >= _MIN_TEXT_SCORE and (best is None or score > best[2]):
            best = (text, enc, score)
    return (best[0], best[1]) if best else None
