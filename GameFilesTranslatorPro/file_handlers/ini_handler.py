#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج ملفات INI — ملفات الإعدادات والنصوص في ألعاب Unreal / PC / المودات.

يدعم:
  - أقسام [Section] (بما فيها [/Script/Engine.Game])
  - التعليقات (;, #, //) مع الحفاظ عليها حرفياً
  - القيم المقتبسة ("...") وغير المقتبسة، مع فك/إعادة هروب سلاسل النص داخل الاقتباس
  - وحدات Unreal في INI مثل NSLOCTEXT("ns", "key", "text") و LOCTEXT("key", "text")
  - الحفظ الدقيق بالمواضع (value_span) لحماية المفاتيح والأسطر المتكررة والترميز الأصلي
"""

from utils.errors import swallowed as _swallowed

import os
import re
from .base_handler import FileHandler, encoding_family


_LOCTEXT_RE = re.compile(
    r'^\s*(?:NS)?LOCTEXT\s*\(\s*"(?:[^"\\]|\\.)*"\s*,\s*'
    r'(?:"(?:[^"\\]|\\.)*"\s*,\s*)?"((?:[^"\\]|\\.)*)"\s*\)\s*(?:[;#].*)?$'
)

_TECH_RE_LIST = (
    # أرقام / أبعاد / نسب / إصدارات / ألوان Hex
    re.compile(r'^[\d\s\.\-\+#%,\|/\\xX×*]+$'),
    re.compile(r'^#[0-9a-fA-F]{3,8}$'),
    re.compile(r'^0x[0-9a-fA-F]+$'),
    re.compile(r'^v?\d+(?:\.\d+){1,3}(?:[-+][\w.]+)?$', re.I),
    # منطقيات / فراغات
    re.compile(r'^(?:true|false|on|off|yes|no|null|none|nil|default|auto)$', re.I),
    # روابط وبريد
    re.compile(r'^(?:https?|ftp)://\S+$', re.I),
    re.compile(r'^[\w.+\-]+@[\w.\-]+\.\w+$'),
    # مراجع Unreal / مسارات ملفات / أصول
    re.compile(r'^/(?:Game|Script|Engine|Temp|Niagara|Plugins)/\S+$'),
    re.compile(r"^[A-Za-z0-9_]+'/[^']+'$"),
    re.compile(r'^(?:[A-Za-z]:)?(?:[/\\][^/\\\r\n]+)+$'),
    re.compile(
        r'^[\w.\-]+\.(?:png|jpg|jpeg|webp|bmp|tga|dds|wav|ogg|mp3|flac|'
        r'json|xml|ini|cfg|txt|uasset|umap|pak|dll|exe|so|ttf|otf|fx|hlsl|lua|py|cs)$',
        re.I,
    ),
    # بُنى Unreal/INI مثل (X=1.0,Y=2.0,Z=3.0) أو (R=255,G=0,B=0,A=255)
    re.compile(r'^\([^()"=\r\n]+=\s*[^()"]+(?:\s*,\s*[^()"=\r\n]+=\s*[^()"]+)*\)$'),
    # ثوابت برمجية أو معرّفات Unreal تقنية بلا مسافات
    re.compile(r'^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+$'),
    re.compile(r'^(?:BP|WBP|UI|HUD|UMG|DT|ST|MI|M|SM|SK|AM|ABP|E|F|U|A)_[A-Za-z0-9_]+$'),
    re.compile(r'^[a-z]+[A-Z][A-Za-z0-9]*$'),
)

_HAS_LETTER_RE = re.compile(r'[A-Za-z\u0600-\u06FF\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]')
_INLINE_COMMENT_RE = re.compile(r'(?:[ \t]{2,}|\t)[;#].*$')
_KV_RE = re.compile(r'^([ \t]*)([^=\r\n]+?)([ \t]*=[ \t]*)(.*)$')
_SECTION_RE = re.compile(r'^[ \t]*\[([^\[\]\r\n]+)\][ \t]*(?:[;#].*)?$')


class IniHandler(FileHandler):
    """معالج ملفات INI بمواضع دقيقة للنصوص."""

    SUPPORTED_EXTENSIONS = [".ini"]

    def __init__(self):
        super().__init__()
        self.line_ending = "\n"

    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        return os.path.splitext(file_path)[1].lower() in cls.SUPPORTED_EXTENSIONS

    @staticmethod
    def _unescape_quoted(text: str) -> str:
        out = []
        i = 0
        mapping = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}
        while i < len(text):
            if text[i] == "\\" and i + 1 < len(text):
                nxt = text[i + 1]
                out.append(mapping.get(nxt, "\\" + nxt))
                i += 2
            else:
                out.append(text[i])
                i += 1
        return "".join(out)

    @staticmethod
    def _escape_quoted(text: str) -> str:
        return (
            str(text)
            .replace("\\", "\\\\")
            .replace("\r\n", "\n")
            .replace("\r", "\\r")
            .replace("\n", "\\n")
            .replace("\t", "\\t")
            .replace('"', '\\"')
        )

    @staticmethod
    def _escape_unquoted(text: str) -> str:
        return (
            str(text)
            .replace("\r\n", "\n")
            .replace("\r", "\\r")
            .replace("\n", "\\n")
        )

    @staticmethod
    def _find_closing_quote(s: str) -> int:
        """موقع الإغلاق المقتبس الأول غير المهروب، أو -1."""
        i = 1
        while i < len(s):
            if s[i] == "\\":
                i += 2
                continue
            if s[i] == '"':
                return i
            i += 1
        return -1

    @staticmethod
    def _is_translatable(value: str, quoted: bool = False) -> bool:
        s = (value or "").strip()
        if len(s) < 2:
            return False
        if not _HAS_LETTER_RE.search(s):
            return False
        for rx in _TECH_RE_LIST:
            if rx.match(s):
                return False
        if not quoted and "_" in s and " " not in s and re.fullmatch(r'[A-Za-z0-9_]+', s):
            return False
        return True

    def load(self, file_path: str) -> list:
        self.file_path = file_path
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

        current_section = ""
        offset = 0

        for line_idx, raw_line in enumerate(self.original_content.splitlines(keepends=True)):
            body = raw_line.rstrip("\r\n")
            stripped = body.strip()

            if not stripped or stripped.startswith((";", "#", "//")):
                offset += len(raw_line)
                continue

            sec_m = _SECTION_RE.match(body)
            if sec_m:
                current_section = sec_m.group(1).strip()
                offset += len(raw_line)
                continue

            kv_m = _KV_RE.match(body)
            if not kv_m:
                offset += len(raw_line)
                continue

            key = kv_m.group(2).strip()
            raw_val = kv_m.group(4)
            val_rel_start = kv_m.start(4)

            if not key:
                offset += len(raw_line)
                continue

            entry_type = "ini_entry"
            quoted = False
            span = None
            value = ""

            loc_m = _LOCTEXT_RE.match(raw_val)
            if loc_m:
                span = (offset + val_rel_start + loc_m.start(1), offset + val_rel_start + loc_m.end(1))
                value = self._unescape_quoted(loc_m.group(1))
                quoted = True
                entry_type = "ini_loctext"
            else:
                lead_ws = len(raw_val) - len(raw_val.lstrip(" \t"))
                ltrimmed = raw_val[lead_ws:]
                if ltrimmed.startswith('"'):
                    close_i = self._find_closing_quote(ltrimmed)
                    if close_i > 0:
                        tail = ltrimmed[close_i + 1:].strip()
                        if not tail or tail.startswith((";", "#")):
                            inner_start = offset + val_rel_start + lead_ws + 1
                            inner_end = offset + val_rel_start + lead_ws + close_i
                            span = (inner_start, inner_end)
                            value = self._unescape_quoted(ltrimmed[1:close_i])
                            quoted = True

                if span is None:
                    no_comment = _INLINE_COMMENT_RE.sub("", ltrimmed)
                    core = no_comment.rstrip(" \t")
                    if core:
                        v_start = offset + val_rel_start + lead_ws
                        v_end = v_start + len(core)
                        span = (v_start, v_end)
                        value = core

            if span is not None and self._is_translatable(value, quoted=quoted):
                full_key = f"{current_section}/{key}" if current_section else key
                self.entries.append({
                    "key": full_key,
                    "value": value,
                    "path": current_section or "root",
                    "type": entry_type,
                    "line_idx": line_idx,
                    "raw_key": key,
                    "quoted": quoted,
                    "value_span": span,
                })

            offset += len(raw_line)

        return self.entries

    def save(self, file_path: str, entries: list, encoding: str = "utf-8"):
        enc = encoding or self.encoding or "utf-8"
        spans = []
        used_starts = set()

        for e in entries:
            original = str(e.get("value", ""))
            translated = str(e.get("translated", ""))
            if not translated or translated == original:
                continue

            quoted = bool(e.get("quoted", False))
            new_text = self._escape_quoted(translated) if quoted else self._escape_unquoted(translated)

            span = e.get("value_span")
            if (isinstance(span, (tuple, list)) and len(span) == 2
                    and 0 <= span[0] <= span[1] <= len(self.original_content)):
                st, en = span
                if st not in used_starts:
                    raw_slice = self.original_content[st:en]
                    actual = self._unescape_quoted(raw_slice) if quoted else raw_slice
                    if actual == original:
                        spans.append({"start": st, "end": en, "new_text": new_text})
                        used_starts.add(st)
                        continue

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
            "format": "INI",
            "encoding": self.encoding,
            "total_entries": len(self.entries),
            "file_size": os.path.getsize(self.file_path) if self.file_path and os.path.exists(self.file_path) else 0,
        }

    @staticmethod
    def get_supported_extensions() -> list:
        return IniHandler.SUPPORTED_EXTENSIONS
