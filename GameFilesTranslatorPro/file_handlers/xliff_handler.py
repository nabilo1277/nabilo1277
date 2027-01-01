#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
file_handlers/xliff_handler.py
==============================
معالج ملفات XLIFF 1.2 & 2.0 القياسية للترجمة (`.xliff`, `.xlf`).

تُستخدم صيغة XLIFF على نطاق واسع في:
  • Unity Localization Package (تصدير/استيراد جداول اللغات بصيغة XLIFF)
  • Unreal Engine Localization Dashboard
  • منصات التعريب السحابية (Crowdin, Weblate, Lokalise, Phrase)

المزايا:
  • يدعم XLIFF 1.2 (`<trans-unit>`) و XLIFF 2.0 (`<unit>` / `<segment>`).
  • يستخرج النص الأصلي من `<source>` والترجمة الموجودة مسبقاً من `<target>` (إن وُجدت).
  • عند الحفظ، يحدّث محتوى `<target>` أو يُدرج وسم `<target>` تلقائياً بعد `</source>`
    إن لم يكن موجوداً، مع الحفاظ التام على تنسيق XML الأصلي والوسوم الداخلية (`<g>`, `<x>`, `<ph>`).
"""

from __future__ import annotations

import html
import re
from typing import Any, Dict, List, Tuple

from .base_handler import FileHandler, xml_escape_text

_UNIT_RE = re.compile(
    r"<(?P<utag>(?:[\w.-]+:)?(?:trans-unit|unit))\b(?P<uattrs>[^>]*)>(?P<body>.*?)</(?P=utag)>",
    re.DOTALL | re.IGNORECASE,
)
_ID_ATTR_RE = re.compile(r'\b(?P<k>resname|name|id)\s*=\s*(["\'])(?P<v>.*?)\2', re.IGNORECASE)
_SOURCE_RE = re.compile(
    r"<(?P<stag>(?:[\w.-]+:)?source)\b[^>]*>(?P<sval>.*?)</(?P=stag)>",
    re.DOTALL | re.IGNORECASE,
)
_TARGET_RE = re.compile(
    r"(<(?P<ttag>(?:[\w.-]+:)?target)\b[^>]*>)(?P<tval>.*?)(</(?P=ttag)>)",
    re.DOTALL | re.IGNORECASE,
)
_TARGET_SELF_CLOSING_RE = re.compile(
    r"<(?P<ttag>(?:[\w.-]+:)?target)\b(?P<tattrs>[^/>]*)/\s*>",
    re.DOTALL | re.IGNORECASE,
)


def _unescape_xliff_inner(raw: str) -> str:
    return html.unescape(raw).replace("\r\n", "\\r\\n").replace("\n", "\\n")


def _escape_xliff_inner(text: str) -> str:
    unflat = text.replace("\\r\\n", "\r\n").replace("\\n", "\n")
    # إذا كان النص يحتوي على وسوم XLIFF داخلية مثل <x id="1"/> أو <g id="1">...</g> نحافظ عليها
    parts: List[str] = []
    pos = 0
    for m in re.finditer(r"</?(?:g|x|ph|bx|ex|bpt|ept|it|mrk|cp|sc|ec)\b[^>]*>", unflat):
        if m.start() > pos:
            parts.append(xml_escape_text(unflat[pos : m.start()]))
        parts.append(m.group(0))
        pos = m.end()
    if pos < len(unflat):
        parts.append(xml_escape_text(unflat[pos:]))
    return "".join(parts)


class XliffHandler(FileHandler):
    """معالج ملفات XLIFF (`.xliff`, `.xlf`)."""

    SUPPORTED_EXTENSIONS = [".xliff", ".xlf"]

    def __init__(self):
        super().__init__()
        self.line_ending: str = "\n"
        self._units: List[Dict[str, Any]] = []

    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        if not file_path:
            return False
        low = str(file_path).lower()
        if low.endswith((".xliff", ".xlf")):
            return True
        if low.endswith(".xml"):
            try:
                with open(file_path, "rb") as fh:
                    head = fh.read(4096).decode("utf-8-sig", errors="replace").lower()
                return "<xliff" in head and ("<trans-unit" in head or "<unit" in head)
            except OSError:
                return False
        return False

    def load(self, file_path: str) -> List[Dict[str, Any]]:
        self.file_path = file_path
        self.encoding = self.detect_encoding(file_path)
        self.load_raw(file_path)
        self.line_ending = "\r\n" if b"\r\n" in self.original_bytes else "\n"
        self.original_content = self.original_bytes.decode(self.encoding, errors="replace")

        self.entries = []
        self._units = []

        for idx, m_unit in enumerate(_UNIT_RE.finditer(self.original_content)):
            uattrs = m_unit.group("uattrs") or ""
            body = m_unit.group("body") or ""
            body_offset = m_unit.start("body")

            m_src = _SOURCE_RE.search(body)
            if not m_src:
                continue

            # استخراج أفضل مفتاح (resname أو name أو id)
            attrs_found = {m.group("k").lower(): m.group("v") for m in _ID_ATTR_RE.finditer(uattrs)}
            key = (
                attrs_found.get("resname")
                or attrs_found.get("name")
                or attrs_found.get("id")
                or f"unit_{idx + 1}"
            )

            src_text = _unescape_xliff_inner(m_src.group("sval"))
            if not src_text.strip():
                continue

            m_tgt = _TARGET_RE.search(body)
            m_tgt_sc = None if m_tgt else _TARGET_SELF_CLOSING_RE.search(body)
            tgt_text = ""
            if m_tgt is not None:
                tgt_text = _unescape_xliff_inner(m_tgt.group("tval"))
                spec = {
                    "mode": "replace_target",
                    "start": body_offset + m_tgt.start("tval"),
                    "end": body_offset + m_tgt.end("tval"),
                }
            elif m_tgt_sc is not None:
                ttag = m_tgt_sc.group("ttag")
                tattrs = m_tgt_sc.group("tattrs") or ""
                spec = {
                    "mode": "expand_self_closing",
                    "start": body_offset + m_tgt_sc.start(),
                    "end": body_offset + m_tgt_sc.end(),
                    "ttag": ttag,
                    "tattrs": tattrs,
                }
            else:
                # سندرج <target> مباشرة بعد </source>
                stag = m_src.group("stag")
                prefix_ns = stag.split(":", 1)[0] + ":" if ":" in stag else ""
                # استنتاج البادئة والمسافة البادئة لوسم <source>
                line_start = body.rfind("\n", 0, m_src.start())
                indent_ws = "\n" + body[line_start + 1 : m_src.start()] if line_start >= 0 else "\n      "
                if not indent_ws.strip() == "":
                    indent_ws = "\n      "
                spec = {
                    "mode": "insert_after_source",
                    "pos": body_offset + m_src.end(),
                    "ttag": f"{prefix_ns}target",
                    "indent_ws": indent_ws,
                }

            spec["source"] = src_text
            spec["initial"] = tgt_text
            self.entries.append({
                "key": html.unescape(key),
                "value": src_text,
                "translated": tgt_text,
                "status": "✅" if tgt_text.strip() else "",
                "unit_idx": len(self._units),
            })
            self._units.append(spec)

        return self.entries

    def save(self, file_path: str, entries: List[Dict[str, Any]], encoding: str = "utf-8"):
        text = self.original_content
        replacements: List[Tuple[int, int, str]] = []

        for position, entry in enumerate(entries):
            idx = entry.get("unit_idx", position)
            if not isinstance(idx, int) or not (0 <= idx < len(self._units)):
                continue
            if entry.get("status") in ("⏭️", "skip"):
                continue
            spec = self._units[idx]
            # لا تكتب سطراً قديماً/مُعاد ترتيبه داخل وحدة أخرى.
            if str(entry.get("value", "")) != spec.get("source"):
                continue
            tr = str(entry.get("translated", "") or "")
            if tr == spec.get("initial", ""):
                continue
            escaped_tr = _escape_xliff_inner(tr)
            mode = spec["mode"]
            if mode == "replace_target":
                replacements.append((spec["start"], spec["end"], escaped_tr))
            elif mode == "expand_self_closing":
                ttag = spec["ttag"]
                tattrs = spec["tattrs"]
                new_tag = f"<{ttag}{tattrs}>{escaped_tr}</{ttag}>"
                replacements.append((spec["start"], spec["end"], new_tag))
            elif mode == "insert_after_source":
                ttag = spec["ttag"]
                ins = f"{spec['indent_ws']}<{ttag}>{escaped_tr}</{ttag}>"
                replacements.append((spec["pos"], spec["pos"], ins))

        replacements.sort(key=lambda r: r[0])
        parts: List[str] = []
        cur = 0
        for start, end, new_str in replacements:
            if start < cur:
                continue
            parts.append(text[cur:start])
            parts.append(new_str)
            cur = end
        parts.append(text[cur:])
        result = "".join(parts)

        if self.line_ending == "\r\n":
            result = result.replace("\r\n", "\n").replace("\n", "\r\n")

        save_enc = encoding or self.encoding or "utf-8"
        with open(file_path, "w", encoding=save_enc, errors="replace", newline="") as fh:
            fh.write(self.sync_xml_declaration(result, save_enc))

    def get_file_info(self) -> Dict[str, Any]:
        return {
            "format": "XLIFF",
            "total_entries": len(self.entries),
            "encoding": self.encoding,
        }
