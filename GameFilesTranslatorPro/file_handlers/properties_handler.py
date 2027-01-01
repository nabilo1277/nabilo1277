#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
معالج ملفات Java .properties وملفات Minecraft .lang (Java & Bedrock).

يدعم:
  - .properties: الفواصل (= و:)، التعليقات (# و!)، الأسطر الممتدة بـ (\)،
    وهروب Unicode (\uXXXX) والرموز الخاصة (\n، \t، \r، \\، \=، \:).
  - .lang (Minecraft): صيغة key=value (تحافظ على النقطتين داخل المفاتيح
    مثل entity.minecraft:creeper.name=Creeper)، والتعليقات (#/##)، وأكواد
    التنسيق (§a، §l، %s، %1$s).
  - عند الحفظ بترميز لاتيني/ASCII لا يحمل العربية، تُحوَّل الأحرف غير اللاتينية
    تلقائياً إلى \uXXXX وفق مواصفة Java .properties.
"""

from utils.errors import swallowed as _swallowed

import os
import re
from .base_handler import FileHandler, encoding_family


_UNICODE_ESC_RE = re.compile(r'\\u([0-9a-fA-F]{4})')
_TECH_ONLY_RE = re.compile(r'^[\d\s\.\-\+#%,\|/\\:]+$')
_BOOL_RE = re.compile(r'^(?:true|false|on|off|yes|no|null)$', re.I)
_HAS_LETTER_RE = re.compile(r'[A-Za-z\u0600-\u06FF\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]')


def _trailing_backslashes(text: str) -> int:
    n = 0
    for ch in reversed(text):
        if ch == "\\":
            n += 1
        else:
            break
    return n


def _can_encode_arabic(enc: str) -> bool:
    try:
        "ع".encode(enc, errors="strict")
        return True
    except (UnicodeEncodeError, LookupError):
        return False


def _to_unicode_escapes(text: str) -> str:
    out = []
    for ch in text:
        cp = ord(ch)
        if cp <= 127:
            out.append(ch)
        elif cp <= 0xFFFF:
            out.append("\\u{:04x}".format(cp))
        else:
            # زوج بديل UTF-16 للنطاقات خارج BMP
            u = cp - 0x10000
            hi = 0xD800 + (u >> 10)
            lo = 0xDC00 + (u & 0x3FF)
            out.append("\\u{:04x}\\u{:04x}".format(hi, lo))
    return "".join(out)


class PropertiesHandler(FileHandler):
    """معالج ملفات .properties و .lang."""

    SUPPORTED_EXTENSIONS = [".properties", ".lang"]

    def __init__(self):
        super().__init__()
        self.line_ending = "\n"
        self.is_lang = False

    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        return os.path.splitext(file_path)[1].lower() in cls.SUPPORTED_EXTENSIONS

    @staticmethod
    def _unescape_value(raw: str, *, continuation: bool = False) -> str:
        text = raw
        if continuation:
            # إزالة الشرطة العكسية في نهاية السطر + نهاية السطر + المسافات البادئة للسطر التالي
            text = re.sub(r'\\\r?\n[ \t\f]*', '', text)

        out = []
        i = 0
        n = len(text)
        simple = {"n": "\n", "r": "\r", "t": "\t", "f": "\f", "\\": "\\",
                  "=": "=", ":": ":", "#": "#", "!": "!"}
        while i < n:
            ch = text[i]
            if ch == "\\" and i + 1 < n:
                nxt = text[i + 1]
                if nxt == "u" and i + 5 < n:
                    hex_part = text[i + 2:i + 6]
                    if all(c in "0123456789abcdefABCDEF" for c in hex_part):
                        code = int(hex_part, 16)
                        # فك زوج بديل UTF-16 إن تلاه \uXXXX مكمل
                        if 0xD800 <= code <= 0xDBFF and i + 11 < n and text[i + 6:i + 8] == "\\u":
                            low_hex = text[i + 8:i + 12]
                            if all(c in "0123456789abcdefABCDEF" for c in low_hex):
                                low = int(low_hex, 16)
                                if 0xDC00 <= low <= 0xDFFF:
                                    cp = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)
                                    out.append(chr(cp))
                                    i += 12
                                    continue
                        out.append(chr(code))
                        i += 6
                        continue
                out.append(simple.get(nxt, nxt))
                i += 2
            else:
                out.append(ch)
                i += 1
        return "".join(out)

    @staticmethod
    def _escape_value(text: str, *, ascii_escape: bool = False) -> str:
        s = (
            str(text)
            .replace("\\", "\\\\")
            .replace("\r\n", "\n")
            .replace("\r", "\\r")
            .replace("\n", "\\n")
            .replace("\t", "\\t")
            .replace("\f", "\\f")
        )
        if s.startswith(" "):
            s = "\\ " + s[1:]
        elif s.startswith("\t"):
            s = "\\t" + s[1:]
        if ascii_escape:
            s = _to_unicode_escapes(s)
        return s

    @staticmethod
    def _find_separator(body: str, *, allow_colon: bool) -> int:
        """أول فاصل = أو : غير مهروب، مع تجنّب خلط = داخل المفتاح."""
        i = 0
        n = len(body)
        # تخطي المسافات البادئة
        while i < n and body[i] in " \t\f":
            i += 1
        while i < n:
            ch = body[i]
            if ch == "\\":
                i += 2
                continue
            if ch == "=" or (allow_colon and ch == ":"):
                return i
            i += 1
        return -1

    @staticmethod
    def _is_translatable(value: str) -> bool:
        s = (value or "").strip()
        if not s:
            return False
        if _TECH_ONLY_RE.match(s) or _BOOL_RE.match(s):
            return False
        if re.match(r'^https?://\S+$', s, re.I):
            return False
        return bool(_HAS_LETTER_RE.search(s))

    def load(self, file_path: str) -> list:
        self.file_path = file_path
        self.is_lang = file_path.lower().endswith(".lang")
        self.encoding = self.detect_encoding(file_path)
        self.load_raw(file_path)
        self.line_ending = "\r\n" if b"\r\n" in self.original_bytes else "\n"
        self.entries = []

        enc = self.encoding or "utf-8"
        try:
            self.original_content = self.original_bytes.decode(enc, errors="replace")
        except Exception:
            _swallowed()
            self.original_content = self.original_bytes.decode("latin-1", errors="replace")

        lines = self.original_content.splitlines(keepends=True)
        n_lines = len(lines)
        offsets = []
        pos = 0
        for ln in lines:
            offsets.append(pos)
            pos += len(ln)

        idx = 0
        while idx < n_lines:
            raw_line = lines[idx]
            body = raw_line.rstrip("\r\n")
            stripped = body.lstrip(" \t\f")

            if not stripped or stripped.startswith(("#", "!")):
                idx += 1
                continue

            sep_pos = self._find_separator(body, allow_colon=not self.is_lang)
            if sep_pos < 0:
                idx += 1
                continue

            raw_key = body[:sep_pos].strip()
            key = self._unescape_value(raw_key)
            if not key:
                idx += 1
                continue

            # تحديد نطاق القيمة في السطر الأول
            after_sep = body[sep_pos + 1:]
            val_lead = len(after_sep) - len(after_sep.lstrip(" \t\f"))
            val_start = offsets[idx] + sep_pos + 1 + val_lead

            end_idx = idx
            continued = False
            if not self.is_lang:
                cur_body = body
                while _trailing_backslashes(cur_body) % 2 == 1 and end_idx + 1 < n_lines:
                    continued = True
                    end_idx += 1
                    cur_body = lines[end_idx].rstrip("\r\n")

            val_end = offsets[end_idx] + len(lines[end_idx].rstrip("\r\n"))
            if val_end < val_start:
                val_end = val_start

            raw_val = self.original_content[val_start:val_end]
            value = self._unescape_value(raw_val, continuation=continued)

            if self._is_translatable(value):
                path_group = key.split(".", 1)[0] if "." in key else "root"
                self.entries.append({
                    "key": key,
                    "value": value,
                    "path": path_group,
                    "type": "lang_entry" if self.is_lang else "properties_entry",
                    "line_idx": idx,
                    "continued": continued,
                    "value_span": (val_start, val_end),
                })

            idx = end_idx + 1

        return self.entries

    def save(self, file_path: str, entries: list, encoding: str = "utf-8"):
        enc = encoding or self.encoding or "utf-8"
        ascii_escape = (not self.is_lang) and (not _can_encode_arabic(enc))
        spans = []
        used_starts = set()

        for e in entries:
            original = str(e.get("value", ""))
            translated = str(e.get("translated", ""))
            if not translated or translated == original:
                continue

            span = e.get("value_span")
            if (isinstance(span, (tuple, list)) and len(span) == 2
                    and 0 <= span[0] <= span[1] <= len(self.original_content)):
                st, en = span
                if st not in used_starts:
                    raw_slice = self.original_content[st:en]
                    actual = self._unescape_value(
                        raw_slice, continuation=bool(e.get("continued", False))
                    )
                    if actual == original:
                        spans.append({
                            "start": st,
                            "end": en,
                            "new_text": self._escape_value(translated, ascii_escape=ascii_escape),
                        })
                        used_starts.add(st)

        if spans and self.original_bytes:
            return self.save_by_spans(file_path, spans, enc)

        if self.original_bytes and encoding_family(enc) == encoding_family(self.encoding):
            with open(file_path, "wb") as f:
                f.write(self.original_bytes)
            return True

        with open(file_path, "w", encoding=enc, errors="strict", newline="") as f:
            f.write(self.original_content)
        return True

    def get_file_info(self) -> dict:
        return {
            "format": "Minecraft .lang" if self.is_lang else "Java .properties",
            "encoding": self.encoding,
            "total_entries": len(self.entries),
            "file_size": os.path.getsize(self.file_path) if self.file_path and os.path.exists(self.file_path) else 0,
        }

    @staticmethod
    def get_supported_extensions() -> list:
        return PropertiesHandler.SUPPORTED_EXTENSIONS
