#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
مرشّح XML هيكلي قابل للإعداد (Configurable XML Filter)
══════════════════════════════════════════════════════
مستوحى من مرشّحات Okapi (ITS) و memoQ و Trados (XPath):
يصف المستخدم بنية الملف مرة واحدة — بلا كود — فيُحفظ كنمط في
custom_patterns.json ويُطبَّق على كل ملف مشابه.

الوصف من أربعة أجزاء:
  record : العنصر المتكرر الذي يمثّل سطراً واحداً
           مثال: <Property value="TkLocalisationEntry">
  key    : من أين يُقرأ المفتاح  (ابن/سمة داخل السجل)
  source : من أين يُقرأ النص الأصلي
  target : أين تُكتب الترجمة (قد يكون هو المصدر نفسه)

كل جزء = مسار من خطوات {tag, attrs} نسبةً إلى السجل + "from":
  "attr:NAME"  → قيمة السمة NAME
  "text"       → النص داخل العنصر (يدعم CDATA)

الحفظ لا يعيد تسلسل XML: يُستبدل موضع الحقل الهدف فقط، فيبقى باقي
الملف حرفاً بحرف (التعليقات، المسافات، ترتيب السمات، BOM، نهايات الأسطر).
القراءة متسامحة: ملف مقطوع أو ينقصه "<" في أول سطر لا يُسقط المعالج.
"""

from __future__ import annotations

import html
import os
import re

from .base_handler import FileHandler

STRUCTURAL_TYPE = "xml_structural"

# ── المُقطِّع المتسامح ──────────────────────────────────────────
_TOKEN = re.compile(
    r"<!--.*?-->"                                   # تعليق
    r"|<!\[CDATA\[.*?\]\]>"                         # CDATA (يُعالج داخل النص)
    r"|<\?.*?\?>"                                   # تعليمات معالجة
    r"|<!(?:[^>\[]|\[[^\]]*\])*>"                   # DOCTYPE
    r"|</\s*(?P<end>[\w:.\-]+)\s*>"                 # وسم إغلاق
    r"|<(?P<tag>[\w:.\-]+)(?P<attrs>(?:\s+[^\s=/>]+\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s>]+))*)\s*(?P<sc>/?)>",
    re.S,
)
_ATTR = re.compile(r"([^\s=/>]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))")
_CDATA = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.S)


class _El:
    """عنصر خفيف (بدون DOM كامل) — يحفظ المواضع للاستبدال الدقيق."""
    __slots__ = ("tag", "s", "e", "a0", "a1", "cs", "ce", "sc", "children", "_attrs")

    def __init__(self, tag, s, e, a0, a1, sc):
        self.tag, self.s, self.e, self.a0, self.a1, self.sc = tag, s, e, a0, a1, sc
        self.cs = e            # بداية المحتوى
        self.ce = e            # نهاية المحتوى
        self.children = []
        self._attrs = None

    def attrs(self, text):
        """{name: (decoded, raw_start, raw_end, quote)} — يُحلَّل عند الحاجة فقط."""
        if self._attrs is None:
            d = {}
            for m in _ATTR.finditer(text, self.a0, self.a1):
                gi = 2 if m.group(2) is not None else 3 if m.group(3) is not None else 4
                q = '"' if gi == 2 else "'" if gi == 3 else ""
                d[m.group(1)] = (html.unescape(m.group(gi)), m.start(gi), m.end(gi), q)
            self._attrs = d
        return self._attrs


def parse_tree(text: str):
    """
    يرجع (roots, all_elements). متسامح: وسم إغلاق بلا افتتاح يُتجاهل،
    والعناصر غير المغلقة تُغلق ضمنياً عند إغلاق الأب أو نهاية الملف.
    """
    roots, all_els, stack = [], [], []
    for m in _TOKEN.finditer(text):
        tag = m.group("tag")
        if tag:
            el = _El(tag, m.start(), m.end(), m.start("attrs"), m.end("attrs"), bool(m.group("sc")))
            (stack[-1].children if stack else roots).append(el)
            all_els.append(el)
            if not el.sc:
                stack.append(el)
            continue
        end = m.group("end")
        if end:
            for i in range(len(stack) - 1, -1, -1):
                if stack[i].tag == end:
                    for el in stack[i + 1:]:          # عناصر لم تُغلق
                        el.ce = m.start()
                    stack[i].ce = m.start()
                    del stack[i:]
                    break
    for el in stack:
        el.ce = len(text)
    return roots, all_els


def _match(el, text, step):
    if el.tag != step.get("tag"):
        return False
    want = step.get("attrs") or {}
    if not want:
        return True
    have = el.attrs(text)
    return all(k in have and have[k][0] == v for k, v in want.items())


def _resolve(record, text, path):
    el = record
    for step in path or []:
        el = next((c for c in el.children if _match(c, text, step)), None)
        if el is None:
            return None
    return el


def _read_field(el, text, how):
    """
    يرجع (decoded, slot) — slot يصف موضع الكتابة:
      ("attr", start, end, quote) | ("text", start, end) | ("cdata", start, end)
      | ("selfclose", tag_start, tag_end)
    أو (None, None) إذا تعذّر.
    """
    if el is None:
        return None, None
    how = how or "text"
    if how.startswith("attr:"):
        name = how[5:]
        a = el.attrs(text).get(name)
        if not a:
            return None, None
        dec, s, e, q = a
        return dec, ("attr", s, e, q or '"')
    # نص داخل العنصر
    if el.sc:
        return "", ("selfclose", el.s, el.e)
    if el.children:
        return None, None
    raw = text[el.cs:el.ce]
    if "<![CDATA[" in raw:
        parts = list(_CDATA.finditer(raw))
        if parts:
            dec = "".join(p.group(1) for p in parts)
            return dec, ("cdata", el.cs + parts[0].start(), el.cs + parts[-1].end())
    lead = len(raw) - len(raw.lstrip())
    trail = len(raw) - len(raw.rstrip())
    s, e = el.cs + lead, el.ce - trail
    if e < s:
        s = e = el.cs
    return html.unescape(text[s:e]), ("text", s, e)


def _encode_for(slot, value, tag=None, text=None):
    kind = slot[0]
    if kind == "attr":
        q = slot[3]
        s = (value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                  .replace("\r", "&#xD;").replace("\n", "&#xA;").replace("\t", "&#x9;"))
        return s.replace("'", "&apos;") if q == "'" else s.replace('"', "&quot;")
    if kind == "cdata":
        return "<![CDATA[" + value.replace("]]>", "]]]]><![CDATA[>") + "]]>"
    esc = value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    if kind == "selfclose":
        _k, s, e = slot
        head = text[s:e].rstrip()[:-2].rstrip()     # يحذف "/>"
        return head + ">" + esc + "</" + tag + ">"
    return esc


def _step_regex(step):
    """regex سريع لعدّ السجلات في عيّنة بلا تحليل كامل (للكشف التلقائي)."""
    rx = "<" + re.escape(step.get("tag", "")) + r"\b"
    for k, v in (step.get("attrs") or {}).items():
        val = re.escape(html.escape(v, quote=True)) + "|" + re.escape(v)
        rx += r"(?=[^>]*\s" + re.escape(k) + r"\s*=\s*[\"'](?:" + val + r")[\"'])"
    return re.compile(rx)


def describe_step(step) -> str:
    if not step:
        return "—"
    attrs = " ".join(f'{k}="{v}"' for k, v in (step.get("attrs") or {}).items())
    return f"<{step.get('tag', '')}{(' ' + attrs) if attrs else ''}>"


def describe_field(spec) -> str:
    if not spec:
        return "—"
    path = spec.get("path") or []
    where = " / ".join(describe_step(s) for s in path) if path else "السجل نفسه"
    how = spec.get("from", "text")
    how_ar = ("السمة " + how[5:]) if how.startswith("attr:") else "النص داخل العنصر"
    return f"{where} ← {how_ar}"


def detect_score(pattern: dict, path: str, sample: str) -> float:
    """درجة مطابقة نمط هيكلي لملف (0..1) من عيّنة نصية."""
    exts = [e.lower() for e in pattern.get("extensions") or []]
    if exts and os.path.splitext(path)[1].lower() not in exts:
        return 0.0
    rec = pattern.get("record") or {}
    if not rec.get("tag"):
        return 0.0
    n = len(_step_regex(rec).findall(sample))
    return min(n / 10, 1.0) if n >= 2 else 0.0


class XmlStructuralHandler(FileHandler):
    """معالج عام لأي XML يُوصف بنمط هيكلي محفوظ."""

    def __init__(self, pattern: dict | None = None):
        super().__init__()
        self.custom_pattern = pattern
        self.detected_pattern = (pattern or {}).get("name", STRUCTURAL_TYPE)
        self.separator = ""
        self._pattern_forced = True
        self._slots = []           # موضع الكتابة لكل سجل
        self.missing_target = 0    # سجلات بلا حقل هدف (لا يمكن الكتابة فيها)
        self.records_found = 0

    # ── القراءة ──────────────────────────────────────────────────
    def load(self, file_path: str) -> list:
        p = self.custom_pattern or {}
        self.file_path = file_path
        self.encoding = self.detect_encoding(file_path)
        self.load_raw(file_path)
        self.original_content = self.original_bytes.decode(self.encoding, errors="replace")
        self.entries, self._slots = [], []
        self.missing_target = 0

        text = self.original_content
        _roots, all_els = parse_tree(text)
        rec_step = p.get("record") or {}
        records = [el for el in all_els if _match(el, text, rec_step)]
        self.records_found = len(records)

        key_spec = p.get("key") or {}
        src_spec = p.get("source") or {}
        tgt_spec = p.get("target") or src_spec
        same_field = (tgt_spec.get("path") == src_spec.get("path")
                      and tgt_spec.get("from") == src_spec.get("from"))
        skip_empty = p.get("skip_empty_source", True)

        for n, rec in enumerate(records, 1):
            src, _ = _read_field(_resolve(rec, text, src_spec.get("path")), text, src_spec.get("from"))
            if src is None or (skip_empty and not src.strip()):
                continue
            key = None
            if key_spec:
                key, _ = _read_field(_resolve(rec, text, key_spec.get("path")), text, key_spec.get("from"))
            tgt_el = _resolve(rec, text, tgt_spec.get("path"))
            tgt, slot = _read_field(tgt_el, text, tgt_spec.get("from"))
            if slot is None:
                self.missing_target += 1
                continue
            current = "" if same_field else (tgt or "")
            self._slots.append((slot, tgt_el.tag, current))
            self.entries.append({
                "key":        key if key else f"rec_{n}",
                "value":      src,
                "translated": current,
                "status":     "✅" if current.strip() else "...",
                "type":       STRUCTURAL_TYPE,
                "_slot_idx":  len(self._slots) - 1,
            })
        return self.entries

    # ── الحفظ في الموضع ──────────────────────────────────────────
    def save(self, file_path: str, entries: list, encoding: str = "utf-8"):
        from .filter_core import apply_spans
        text = self.original_content
        spans = []
        for e in entries:
            i = e.get("_slot_idx")
            if i is None or i >= len(self._slots):
                continue
            slot, tag, current = self._slots[i]
            tr = e.get("translated", "")
            if not str(tr).strip() or tr == current:
                continue        # لم يتغيّر → يبقى كما هو حرفياً
            spans.append((slot[1], slot[2], _encode_for(slot, str(tr), tag, text)))
        out = apply_spans(text, spans)
        enc = encoding or self.encoding or "utf-8"
        if enc.lower().replace("_", "-") == "utf-8" and self.has_bom:
            enc = "utf-8-sig"
        with open(file_path, "wb") as f:
            f.write(self.sync_xml_declaration(out, enc).encode(enc, errors="xmlcharrefreplace"))

    def get_file_info(self) -> dict:
        name = (self.custom_pattern or {}).get("name", "")
        return {
            "format":        f"نمط هيكلي XML — {name}",
            "pattern":       self.detected_pattern,
            "encoding":      self.encoding,
            "total_entries": len(self.entries),
        }

    @staticmethod
    def get_supported_extensions() -> list:
        return [".xml", ".mxml", ".exml", ".fxml"]
