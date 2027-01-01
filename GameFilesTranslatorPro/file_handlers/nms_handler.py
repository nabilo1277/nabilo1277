#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج ملفات No Man's Sky Localisation (MXML/EXML)
الصيغة:
  <Property name="Table" value="TkLocalisationEntry" _id="KEY">
    <Property name="Id" value="KEY" />
    <Property name="English" value="Source text" />
    <Property name="French" value="Translation here" />   ← حقل الترجمة
    ...
  </Property>

المصدر = English
الترجمة = French (المستخدم تقليدياً للعربية في هذه اللعبة)
"""

from utils.errors import swallowed as _swallowed

import re
import html
import os
from .base_handler import FileHandler


class NmsHandler(FileHandler):

    # نمط الكشف
    DETECT_PATTERN = re.compile(
        r'<Property\s+name="Table"\s+value="TkLocalisationEntry"'
        r'|<Property\s+value="TkLocalisationEntry\.xml"',
        re.IGNORECASE
    )

    # الصيغة القديمة (EXML من MBINCompiler قبل 2024): كل لغة عنصر متداخل
    #   <Property value="TkLocalisationEntry.xml">
    #     <Property name="Id" value="KEY" />
    #     <Property name="English" value="VariableSizeString.xml">
    #       <Property name="Value" value="Source text" />
    LEGACY_ENTRY_START = re.compile(r'<Property\s+value="TkLocalisationEntry\.xml"\s*>')
    LEGACY_ID = re.compile(r'<Property\s+name="Id"\s+value="([^"]*)"\s*/>')
    LEGACY_LANG = re.compile(
        r'<Property\s+name="([^"]+)"\s+value="VariableSizeString\.xml"\s*>\s*'
        r'<Property\s+name="Value"\s+value="([^"]*)"\s*/>')

    # نمط استخراج كل entry
    ENTRY_PATTERN = re.compile(
        r'<Property\s+name="Table"\s+value="TkLocalisationEntry"\s+_id="([^"]+)">'
        r'(.*?)</Property>',
        re.DOTALL
    )

    # نمط استخراج حقل بعينه
    PROP_PATTERN = re.compile(r'<Property\s+name="([^"]+)"\s+value="([^"]*?)"\s*/>')

    # حقل المصدر والترجمة
    SOURCE_FIELD      = "English"
    TRANSLATION_FIELD = "French"   # الترجمة تُكتب في حقل French (يُستخدم للعربية عرفاً)

    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        try:
            ext = os.path.splitext(file_path)[1].lower()
            if ext not in (".mxml", ".exml", ".xml"):
                return False
            with open(file_path, "rb") as f:
                sample = f.read(4096).decode("utf-8", errors="replace")
            return bool(cls.DETECT_PATTERN.search(sample))
        except Exception:
            _swallowed()
            return False

    def __init__(self):
        super().__init__()
        self._entry_spans = []   # (match_start_of_french_value, match_end, original_value)

    def load(self, file_path: str) -> list:
        self.file_path = file_path
        self.encoding  = self.detect_encoding(file_path)
        self.load_raw(file_path)
        self.original_content = self.original_bytes.decode(self.encoding, errors="replace")
        self.line_ending = "\r\n" if b"\r\n" in self.original_bytes[:4096] else "\n"
        self.entries = []
        self._entry_spans = []

        for m in self.ENTRY_PATTERN.finditer(self.original_content):
            entry_id   = m.group(1)
            inner      = m.group(2)

            props = {}
            for pm in self.PROP_PATTERN.finditer(inner):
                props[pm.group(1)] = pm.group(2)

            source = props.get(self.SOURCE_FIELD, "")
            # إذا SOURCE = TRANSLATION_FIELD → النص الأصلي = source، الترجمة = فارغة
            if self.SOURCE_FIELD == self.TRANSLATION_FIELD:
                target = ""
            else:
                target = props.get(self.TRANSLATION_FIELD, "")

            # حوّل HTML entities → نص
            source = html.unescape(source)
            target = html.unescape(target)

            if not source.strip():
                continue

            # موضع حقل TRANSLATION في النص الأصلي
            tr_match = re.search(
                r'<Property\s+name="' + re.escape(self.TRANSLATION_FIELD) + r'"\s+value="([^"]*)"',
                m.group(0)
            )
            fr_start = fr_end = -1
            if tr_match:
                # موضع القيمة الأصلية بالنسبة لبداية الملف
                val_in_match = tr_match.start(1)   # بداية القيمة داخل m.group(0)
                val_len      = len(tr_match.group(1))  # طول القيمة الأصلية في الملف
                fr_start = m.start() + val_in_match
                fr_end   = fr_start + val_len

            self._entry_spans.append({
                "val_start": fr_start,
                "val_end":   fr_end,
                "original":  tr_match.group(1) if tr_match else "",
            })

            self.entries.append({
                "key":             entry_id,
                "value":           source,
                "translated":      target,
                "status":          "✅" if target.strip() else "...",
                "type":            "nms",
                "entry_span_idx":  len(self._entry_spans) - 1,
            })

        if not self.entries:
            self._load_legacy()
        return self.entries

    def _load_legacy(self):
        """الصيغة المتداخلة القديمة — نفس المدخلات ونفس طريقة الحفظ بالمواضع."""
        text = self.original_content
        starts = [m.start() for m in self.LEGACY_ENTRY_START.finditer(text)]
        for n, st in enumerate(starts):
            seg_end = starts[n + 1] if n + 1 < len(starts) else len(text)
            seg = text[st:seg_end]
            idm = self.LEGACY_ID.search(seg)
            langs = {m.group(1): m for m in self.LEGACY_LANG.finditer(seg)}
            src = langs.get(self.SOURCE_FIELD)
            if not src or not html.unescape(src.group(2)).strip():
                continue
            tgt = langs.get(self.TRANSLATION_FIELD)
            same = self.SOURCE_FIELD == self.TRANSLATION_FIELD
            target = "" if same or not tgt else html.unescape(tgt.group(2))
            self._entry_spans.append({
                "val_start": st + tgt.start(2) if tgt else -1,
                "val_end":   st + tgt.end(2) if tgt else -1,
                "original":  tgt.group(2) if tgt else "",
            })
            self.entries.append({
                "key":            idm.group(1) if idm else "entry_{}".format(n),
                "value":          html.unescape(src.group(2)),
                "translated":     target,
                "status":         "✅" if target.strip() else "...",
                "type":           "nms",
                "entry_span_idx": len(self._entry_spans) - 1,
            })

    def save(self, file_path: str, entries: list, encoding: str = "utf-8"):
        if not self.original_bytes:
            return

        enc     = encoding or self.encoding
        # نعمل على النص لتجنب مشكلة إزاحة المواضع مع UTF-8
        content = self.original_content

        # نستبدل من النهاية للبداية لعدم إزاحة المواضع
        replacements = []
        for e in entries:
            span_idx = e.get("entry_span_idx")
            if span_idx is None or span_idx >= len(self._entry_spans):
                continue
            span = self._entry_spans[span_idx]
            if span["val_start"] < 0:
                continue
            tr = str(e.get("translated", "") or "")
            # الفراغ تعديل صالح لحقل الهدف؛ تجنّب فقط إعادة كتابة قيمة لم تتغير.
            if tr == html.unescape(span.get("original", "")):
                continue
            tr_escaped = self._escape_attr(tr)
            replacements.append((span["val_start"], span["val_end"], tr_escaped))

        # رتّب من النهاية للبداية
        from file_handlers.filter_core import apply_spans     # تمريرة واحدة (لا نسخ للملف لكل سطر)
        content = apply_spans(content, replacements)

        # newline="" → لا تحويل \n إلى \r\n على ويندوز؛ يبقى الملف كما قرأناه.
        with open(file_path, "w", encoding=enc, errors="replace", newline="") as f:
            f.write(self.sync_xml_declaration(content, enc))

    @staticmethod
    def _escape_attr(text: str) -> str:
        """
        Escape لقيمة خاصية XML بنفس أسلوب MBINCompiler:
        الأسطر والتبويب تُكتب كـ &#xA; / &#xD; / &#x9; (الأسطر الخام داخل
        الخاصية تتحول لمسافة عند قراءة XML وتكسر نص اللعبة).
        """
        return (text.replace("&", "&amp;")
                    .replace("<", "&lt;")
                    .replace(">", "&gt;")
                    .replace('"', "&quot;")
                    .replace("\r", "&#xD;")
                    .replace("\n", "&#xA;")
                    .replace("\t", "&#x9;"))

    def get_file_info(self) -> dict:
        return {
            "format":        "No Man's Sky Localisation (MXML)",
            "encoding":      self.encoding,
            "total_entries": len(self.entries),
        }

    @staticmethod
    def get_supported_extensions() -> list:
        return [".mxml", ".exml"]
