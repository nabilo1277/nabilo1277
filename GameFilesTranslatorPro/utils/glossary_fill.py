#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
«املأ من القاموس» — ترجمة مسبقة بلا محرك
=========================================
يملأ السطر غير المترجم فقط إذا كان **نصه كله** مصطلحاً في القاموس
(مثل أزرار وقوائم الواجهة: Options ← الخيارات).

• لا استبدال لكلمات داخل جملة (يُنتج خليطاً مثل "Bring me the سيف حديدي").
• تسامح بسيط: حالة الأحرف، المسافات الزائدة، وعلامة الترقيم في آخر السطر
  (":" "." "!" "?" "…") تُنقل إلى الترجمة ("Health:" ← "الصحة:").
• المسافات في أول/آخر السطر الأصلي تبقى كما هي.
"""

from __future__ import annotations

import re
from typing import Iterable, Mapping

from utils.status import Status, get as _status, is_source_changed as _source_changed

GLOSSARY_STATUS = "✅ GL"          # مترجم (Status.DONE) + مصدره القاموس — للمرشّح «من القاموس»

# الحالات التي يجوز ملؤها (لا نلمس المترجم/المعدّل/المتجاوَز)
_FILLABLE = (Status.NEW, Status.ERROR, Status.FUZZY, Status.PENDING)

_TRAIL_RE = re.compile(r"^(.*?)([\s:：.!?؟…,،;؛]*)$", re.S)
_WS_RE = re.compile(r"\s+")
_AR_PUNCT = {"?": "؟", ",": "،", ";": "؛"}


def _norm(text: str) -> str:
    return _WS_RE.sub(" ", str(text or "")).strip().casefold()


def _split_trailing(text: str) -> tuple[str, str]:
    """('Health', ':') من 'Health:' — العلامة في آخر النص فقط."""
    m = _TRAIL_RE.match(text)
    return (m.group(1), m.group(2)) if m else (text, "")


def build_index(terms: Mapping[str, str]) -> dict[str, str]:
    """فهرس: النص المطبَّع (بلا علامة آخر السطر) ← الترجمة.
    عند تكرار المصطلح بحالات أحرف مختلفة يُفضَّل الأول ما لم يوجد تطابق حرفي."""
    index: dict[str, str] = {}
    for src, tgt in (terms or {}).items():
        src_s, tgt_s = str(src or "").strip(), str(tgt or "").strip()
        if not src_s or not tgt_s:
            continue
        core, _ = _split_trailing(src_s)
        key = _norm(core) or _norm(src_s)
        if key and key not in index:
            index[key] = tgt_s
    return index


def match_line(value: str, terms: Mapping[str, str], index: Mapping[str, str] | None = None) -> str | None:
    """ترجمة السطر كاملاً من القاموس، أو None إن لم يطابق مصطلحاً كاملاً."""
    raw = str(value or "")
    stripped = raw.strip()
    if not stripped:
        return None
    lead = raw[: len(raw) - len(raw.lstrip())]
    tail_ws = raw[len(raw.rstrip()):]

    # 1) تطابق حرفي تام (يحترم المصطلح المكتوب بالضبط)
    exact = terms.get(stripped) if terms else None
    if exact and str(exact).strip():
        return lead + str(exact).strip() + tail_ws

    index = index if index is not None else build_index(terms)
    # 2) تطابق بعد التطبيع (حالة الأحرف + المسافات)
    hit = index.get(_norm(stripped))
    if hit:
        return lead + hit + tail_ws

    # 3) بلا علامة آخر السطر — ثم تُعاد العلامة إلى الترجمة
    core, punct = _split_trailing(stripped)
    if not punct or not core.strip():
        return None
    hit = index.get(_norm(core))
    if not hit:
        return None
    punct = punct.strip()
    tail = "".join(_AR_PUNCT.get(ch, ch) for ch in punct)
    if tail and hit.endswith(tail):
        tail = ""
    sep = " " if punct and core != core.rstrip() else ""
    return lead + hit + sep + tail + tail_ws


def plan_fill(entries: Iterable[dict], terms: Mapping[str, str]) -> list[tuple[int, str]]:
    """[(index, translation)] للأسطر غير المترجمة التي تطابق مصطلحاً كاملاً."""
    if not terms:
        return []
    index = build_index(terms)
    plan: list[tuple[int, str]] = []
    for i, e in enumerate(entries):
        if _status(e) not in _FILLABLE:
            continue
        if _status(e) == Status.NEW and str(e.get("translated", "") or "").strip():
            continue
        if e.get("skip_translate"):
            continue
        if _source_changed(e) or e.get("old_value"):
            continue      # ترجمة سابقة محفوظة للمراجعة بعد تحديث اللعبة: القرار للمترجم
        t = match_line(e.get("value", ""), terms, index)
        if t:
            plan.append((i, t))
    return plan
