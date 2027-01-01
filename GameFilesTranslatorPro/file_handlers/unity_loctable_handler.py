#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج ملفات Unity Localization Table
الصيغة: Text Dump من AssetRipper / UnityDumper
البنية:
     0 SInt64 m_Id = {ID}
     1 string m_Localized = "{text}"
"""

from utils.errors import swallowed as _swallowed

import re
from .base_handler import FileHandler


class UnityLocTableHandler(FileHandler):
    """معالج Unity Localization Table Text Dump"""

    # كشف الملف — يحتوي هذين السطرين
    DETECT_PATTERN = re.compile(
        r'SInt64 m_Id = \d+\s+\d+ string m_Localized = "',
        re.MULTILINE
    )

    # نمط استخراج الإدخالات
    ENTRY_PATTERN = re.compile(
        r'SInt64 m_Id = (\d+)\r?\n\s+\d+ string m_Localized = "([^"]*)"',
        re.MULTILINE
    )

    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        """يتحقق هل الملف من هذا النوع."""
        try:
            with open(file_path, "rb") as f:
                raw = f.read(8000)
            sample = raw.decode("utf-8", errors="replace")
            return bool(cls.DETECT_PATTERN.search(sample))
        except Exception:
            _swallowed()
            return False

    def __init__(self):
        super().__init__()
        self._entry_positions = []   # (start, end, id_, original_text)

    def load(self, file_path: str) -> list[dict]:
        self.file_path = file_path
        self.encoding  = self.detect_encoding(file_path)
        self.load_raw(file_path)
        self.original_content = self.original_bytes.decode(self.encoding, errors="replace")
        self.line_ending = "\r\n" if b"\r\n" in self.original_bytes[:4096] else "\n"
        self.entries = []
        self._entry_positions = []

        for m in self.ENTRY_PATTERN.finditer(self.original_content):
            id_   = m.group(1)
            text  = m.group(2)
            # موضع سطر m_Localized في النص
            loc_start = m.start(2)
            loc_end   = m.end(2)

            self._entry_positions.append({
                "id_":      id_,
                "text":     text,
                "loc_start": loc_start,
                "loc_end":   loc_end,
            })

            self.entries.append({
                "key":      id_,
                "value":    text,
                "type":     "unity_loc",
                "entry_pos_idx": len(self._entry_positions) - 1,
            })

        return self.entries

    def save(self, file_path: str, entries: list[dict], encoding: str = "utf-8"):
        """
        يستبدل فقط النصوص المترجمة في original_content.
        نهج البايتات — يحافظ على كل شيء آخر.
        """
        if not self.original_bytes or not self._entry_positions:
            return

        enc = encoding or self.encoding

        # استبدل المواضع المسجلة أثناء القراءة، لا أول نص مطابق في الملف.
        # البحث النصي العام كان قد يستبدل m_Id أو قيمة أخرى قبل m_Localized،
        # خصوصاً عندما يكون النص رقمياً أو مكرراً.
        spans = []
        for e in entries:
            pos_idx = e.get("entry_pos_idx")
            if not isinstance(pos_idx, int) or not 0 <= pos_idx < len(self._entry_positions):
                continue
            original = str(e.get("value", ""))
            translated = str(e.get("translated", "")).strip()
            if not translated or translated == original:
                continue
            pos = self._entry_positions[pos_idx]
            if pos.get("text") != original:
                continue            # Entry قديم لا يطابق الملف الذي حُمّل
            spans.append({
                "start": pos["loc_start"],
                "end": pos["loc_end"],
                "new_text": translated,
            })

        if spans:
            self.save_by_spans(file_path, spans, enc)
        else:
            # لا تغييرات — اكتب الأصل
            with open(file_path, "wb") as f:
                f.write(self.original_bytes)

    def get_file_info(self) -> dict:
        return {
            "format":        "Unity Localization Table",
            "encoding":      self.encoding,
            "total_entries": len(self.entries),
        }

    @staticmethod
    def get_supported_extensions() -> list[str]:
        return [".txt"]
