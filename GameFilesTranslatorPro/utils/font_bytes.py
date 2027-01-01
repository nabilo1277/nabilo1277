#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
utils/font_bytes.py
===================
أدوات بايتات الخطوط منخفضة المستوى المستعملة في **استبدال الخطوط داخل الحزم**:

  • `detect_font_kind` — كشف نوع ملف الخط (`TTF / OTF / TTC`) من التوقيع.
  • `extract_unreal_uexp_font_bytes` — استخراج بيانات خط مضمّن داخل `.uexp` مطبوخ (`UFontFace`).
  • `patch_unreal_uexp_font_bytes` — استبدال بيانات الخط داخل `.uexp` وتحديث حقل الطول.

كان هذا الكود جزءاً من `utils/font_generator.py` (المولّد المحذوف)؛ أُبقي على هذه
الدوال الثلاث فقط لأن مسار «استبدال الخط عند الحفظ» يعتمد عليها.
"""

from __future__ import annotations

import os
from typing import Optional, Tuple

FONT_MAGICS: dict = {
    b"\x00\x01\x00\x00": "TTF",
    b"true": "TTF",
    b"OTTO": "OTF",
    b"ttcf": "TTC",
}


def detect_font_kind(path_or_bytes: str | bytes) -> str:
    """يكشف نوع ملف الخط (`TTF` / `OTF` / `TTC`) أو `""` إن لم يكن خطاً صالحاً."""
    head = b""
    if isinstance(path_or_bytes, (bytes, bytearray)):
        head = bytes(path_or_bytes[:4])
    elif isinstance(path_or_bytes, str) and os.path.isfile(path_or_bytes):
        try:
            with open(path_or_bytes, "rb") as fh:
                head = fh.read(4)
        except OSError:
            return ""
    return FONT_MAGICS.get(head, "")


UNREAL_PACKAGE_TAG = b"\xc1\x83\x2a\x9e"


def extract_unreal_uexp_font_bytes(data: bytes) -> Optional[Tuple[bytes, int, int, int]]:
    """
    يفحص ملف `.uexp` مطبوخ (Cooked `UFontFace`) في Unreal Engine للبحث عن بيانات خط TTF/OTF مضمّنة.
    في Unreal، يُحفظ الخط المضمّن داخل كتلة BulkData مسبوقاً بطوله (4 بايت int32 أو 8 بايت int64)
    وينتهي الملف بعلامة الحزمة `0x9E2A83C1` (`\\xc1\\x83\\x2a\\x9e`).

    يرجع `(font_bytes, magic_offset, font_len, size_field_width)` أو `None`.
    """
    if not data or len(data) < 32:
        return None
    import struct
    for magic in (b"\x00\x01\x00\x00", b"OTTO", b"ttcf", b"true"):
        pos = 4
        while True:
            idx = data.find(magic, pos)
            if idx < 4:
                break
            for width, fmt in ((8, "<q"), (4, "<i")):
                if idx >= width:
                    declared_len = struct.unpack_from(fmt, data, idx - width)[0]
                    end_pos = idx + declared_len
                    if 32 <= declared_len <= len(data) - idx and end_pos <= len(data):
                        return (data[idx:end_pos], idx, declared_len, width)
            if data.endswith(UNREAL_PACKAGE_TAG) and idx >= 4:
                end_pos = len(data) - 4
                if end_pos - idx >= 32:
                    return (data[idx:end_pos], idx, end_pos - idx, 0)
            pos = idx + 1
    return None


def patch_unreal_uexp_font_bytes(uexp_data: bytes, new_font_bytes: bytes) -> bytes:
    """
    يستبدل بيانات الخط المضمّنة داخل ملف `.uexp` (`UFontFace`) في Unreal Engine
    ويحدّث حقل طول الكتلة (BulkData Size) مع الحفاظ على ذيل الحزمة `PACKAGE_FILE_TAG`.
    """
    if not detect_font_kind(new_font_bytes):
        raise ValueError("بيانات الخط البديل ليست TTF/OTF/TTC صالحة.")
    found = extract_unreal_uexp_font_bytes(uexp_data)
    if found is None:
        raise ValueError("لم يُعثر على كتلة خط TTF/OTF قابلة للاستبدال داخل ملف .uexp.")
    _old_bytes, magic_off, old_len, width = found
    import struct
    if width == 8:
        size_prefix = struct.pack("<q", len(new_font_bytes))
        head = uexp_data[:magic_off - 8] + size_prefix
    elif width == 4:
        size_prefix = struct.pack("<i", len(new_font_bytes))
        head = uexp_data[:magic_off - 4] + size_prefix
    else:
        head = uexp_data[:magic_off]
    tail = uexp_data[magic_off + old_len:]
    return head + bytes(new_font_bytes) + tail
