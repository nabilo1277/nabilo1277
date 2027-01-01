#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج ملفات SUI — ملفات الترجمة (localization) في ألعاب SCS Software
(Euro Truck Simulator 2 · American Truck Simulator · Bus Simulator …).

البنية (سجلّ من سطرين: مفتاح ثم قيمة):

    #+ تعليق مترجم (يُعرض كسياق)
        key[]: "engine_t"
        val[]: "ENGINE"                 #+ ملاحظة للمترجم
        key[] : "usa.mbd"
        val[]: "California" # DONTLOCALIZE   ← لا يُترجم

    #!{ … #!}   مقاطع «لا تُصدَّر إلى GetLoc» — نصوصها تبقى نصوص لعبة فتُترجم
    #@{ … #@}   مجموعات تنظيمية فقط

القواعد (النمط الجاهز — لا حاجة لإعداد «جدول الحقول» يدوياً):
  • `key[]`  ← مفتاح يُعرض معرّفاً للسطر ولا يُترجم ولا يُكتب.
  • `val[]`  ← الحقل الوحيد القابل للترجمة.
  • تُستثنى تلقائياً: ‎DONTLOCALIZE‎ · الروابط · القيم التي لا حروف فيها بعد حذف
    المتغيرات ‎$VAR$‎ والمراجع ‎@@name@@‎ والوسوم ‎<…>‎ والعناصر ‎{…}‎ · ألوان ‎AARRGGBB‎.
  • نص فيه كلام ومتغير معاً يبقى للترجمة (‎"Somewhere in $COUNTRY$"‎).
  • التعليقات (‎#‎ و‎#+‎) والمسافات وتبويبات السطر ونهاياته وبقية البايتات تُحفظ كما هي؛
    الحفظ يستبدل نطاق القيمة داخل السطر فقط (نفس مبدأ بقية المعالجات الموضعية).
  • الأسطر الحقيقية داخل الترجمة تُكتب ‎\\n‎ حرفياً (محرّك SCS يقرأ السجل في سطر واحد).
"""

from utils.errors import swallowed as _swallowed

import os
import re

from .base_handler import FileHandler, clean_raw, decode_keep
from .filter_core import apply_spans


# ── أنماط الكشف ────────────────────────────────────────────────────────
_KEY_LINE = re.compile(r'^[ \t]*key\[\][ \t]*[:=]', re.M)
_VAL_LINE = re.compile(r'^[ \t]*val\[\][ \t]*[:=]', re.M)
_URL = re.compile(r'(?:https?://|www\.)', re.I)
# متغيرات ومراجع ووسوم لا تُعدّ «كلاماً» عند الحكم على قابلية الترجمة
_NON_PROSE = re.compile(
    r'\$[A-Za-z0-9_]+\$'            # $COUNTRY$
    r'|@@[A-Za-z0-9_.\-]+@@'        # @@clr_sel@@
    r'|\{[^{}\r\n]*\}'              # {0} {player}
    r'|<[^<>\r\n]+>'                # <br> <color value=…> <img …>
    r'|%(?:\d+\$)?[sdif]'           # printf
)
_HEX_COLOR = re.compile(r'^(?:[0-9A-Fa-f]{8}|[0-9A-Fa-f]{6})$')
_DONT_LOCALIZE = re.compile(r'\bDONTLOCALIZE\b', re.I)
_NOTE = re.compile(r'#\+[ \t]*(.*)$')


class SuiHandler(FileHandler):
    """معالج ملفات .sui (ترجمة ألعاب SCS: ‎key[] / val[]‎)."""
    KEEP_BYTES = True


    NORMALIZE_CR_ONLY = True

    SUPPORTED_EXTENSIONS = [".sui"]

    KEY_FIELD = "key[]"
    VALUE_FIELD = "val[]"

    def __init__(self):
        super().__init__()
        self.line_ending = "\n"
        self.skipped = {"dontlocalize": 0, "links": 0, "nonlinguistic": 0}
        self._spans = {}          # رقم السطر ← (بداية، نهاية، اقتباس، النص الأصلي الخام)

    # ── الكشف ───────────────────────────────────────────────────────
    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        """امتداد ‎.sui‎ لا يكفي: ملفات ‎.sui‎ في ‎def/‎ هي SiiNunit لا ترجمة.
        المطلوب وجود ‎key[]‎ و‎val[]‎ فعلاً (عيّنة من أول 256KB)."""
        try:
            with open(file_path, "rb") as f:
                sample = f.read(256 * 1024).decode("utf-8", errors="replace")
        except Exception:
            _swallowed()
            return False
        return bool(_KEY_LINE.search(sample) and _VAL_LINE.search(sample))

    # ── القراءة ─────────────────────────────────────────────────────
    @classmethod
    def is_translatable(cls, decoded_value: str, suffix: str):
        """(نعم/لا، سبب الاستثناء) — النمط الجاهز لاستثناء ما لا يُترجم."""
        if _DONT_LOCALIZE.search(suffix or ""):
            return False, "dontlocalize"
        value = (decoded_value or "").strip()
        if _URL.match(value):
            return False, "links"
        if _HEX_COLOR.match(value):
            return False, "nonlinguistic"
        visible = _NON_PROSE.sub("", value)
        if not any(ch.isalpha() for ch in visible):
            return False, "nonlinguistic"
        return True, ""

    def load(self, file_path: str) -> list:
        from utils.text_fields import parse_field

        self.file_path = file_path
        self.encoding = self.detect_encoding(file_path)
        self.load_raw(file_path)
        self.line_ending = "\r\n" if b"\r\n" in self.original_bytes else "\n"
        self.entries = []
        self._spans = {}
        self.skipped = {"dontlocalize": 0, "links": 0, "nonlinguistic": 0}

        enc = self.encoding or "utf-8"
        if enc.lower() == "ascii":
            enc = "utf-8"
        content = decode_keep(self.original_bytes, enc)
        self.original_content = content

        saw_key = saw_val = False
        key = None
        key_note = ""
        offset = 0
        for line_no, raw_line in enumerate(content.splitlines(keepends=True), 1):
            line = raw_line.rstrip("\r\n")
            base = offset
            offset += len(raw_line)
            field = parse_field(line)
            if field is None:
                continue
            if field.name == self.KEY_FIELD:
                saw_key = True
                key = field.decoded
                m = _NOTE.search(field.suffix)
                key_note = m.group(1).strip() if m else ""
                continue
            if field.name != self.VALUE_FIELD:
                continue
            saw_val = True
            ok, why = self.is_translatable(field.decoded, field.suffix)
            if not ok:
                self.skipped[why] += 1
                key, key_note = None, ""
                continue
            m = _NOTE.search(field.suffix)
            note = (m.group(1).strip() if m else "") or key_note
            start, end = base + field.start, base + field.end
            self._spans[line_no] = (start, end, field.quote, field.value)
            self.entries.append({
                "key":      key or "line_{}".format(line_no),
                "value":    field.decoded,
                "path":     "line_{}".format(line_no),
                "type":     "sui_entry",
                "line":     line_no,
                "context":  note,
                "field":    self.VALUE_FIELD,
                "position": start,
            })
            key, key_note = None, ""

        if not (saw_key and saw_val):
            raise ValueError(
                "هذا الملف ليس ملف ترجمة SCS: لا يحتوي أسطر key[] و val[]. "
                "(ملفات .sui الأخرى مثل def/*.sui هي بيانات لعبة وليست نصوصاً للترجمة.)")
        for e in self.entries:          # لا رموز بديلة خارج المعالج
            for k, v in e.items():
                e[k] = clean_raw(v)
        return self.entries

    # ── الكتابة ─────────────────────────────────────────────────────
    @staticmethod
    def _encode(text: str, quote: str):
        from utils.text_fields import encode_field_translation
        return encode_field_translation(text, quote)

    def expected_readback(self, entry, text):
        """ما سيُقرأ بعد حفظ ‎text‎ — السطر الحقيقي يُكتب ‎\\n‎ والاقتباس يُهرَّب."""
        quote = self._spans.get(entry.get("line"), (0, 0, '"', ""))[2]
        return self._encode(text, quote)[1]

    def save(self, file_path: str, entries: list, encoding: str = "utf-8"):
        if not self.original_content:
            return
        enc = encoding or self.encoding or "utf-8"
        content = self.original_content
        replacements = []
        for entry in entries:
            tr = str(entry.get("translated", "") or "")
            if not tr or tr == str(entry.get("value", "")):
                continue
            span = self._spans.get(entry.get("line"))
            if span is None:
                continue
            start, end, quote, raw = span
            # لا نكتب فوق موضع تغيّر بعد التحميل
            if content[start:end] != raw:
                continue
            replacements.append((start, end, self._encode(tr, quote)[0]))

        content = apply_spans(content, replacements)
        with open(file_path, "w", encoding=enc, errors="gft_replace", newline="") as f:
            f.write(content)

    # ── معلومات ─────────────────────────────────────────────────────
    def get_file_info(self) -> dict:
        translated = sum(1 for e in self.entries if str(e.get("translated", "")).strip())
        return {
            "format":        "SCS SUI (key[] / val[])",
            "encoding":      self.encoding,
            "total_entries": len(self.entries),
            "translated":    translated,
            "untranslated":  len(self.entries) - translated,
            "skipped":       sum(self.skipped.values()),
            "file_size":     os.path.getsize(self.file_path) if self.file_path else 0,
        }

    @staticmethod
    def get_supported_extensions() -> list:
        return SuiHandler.SUPPORTED_EXTENSIONS
