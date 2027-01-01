#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج ملفات STRINGS - Apple Xcode / iOS / macOS
يُستخدم في:
  - ألعاب iOS/macOS
  - Unity مع iOS backend
  - Swift/ObjC games
البنية:
  /* Comment */
  "key" = "value";
"""

from utils.errors import swallowed as _swallowed

import re
import os
from .base_handler import FileHandler


class StringsHandler(FileHandler):
    """معالج ملفات .strings (Apple Localizations)."""

    SUPPORTED_EXTENSIONS = [".strings"]

    # نمط السطر: "key" = "value";
    ENTRY_PATTERN = re.compile(
        r'"((?:[^"\\]|\\.)*)"\s*=\s*"((?:[^"\\]|\\.)*)"\s*;',
        re.M
    )

    def __init__(self):
        super().__init__()
        self.line_ending = "\n"

    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        ext = os.path.splitext(file_path)[1].lower()
        if ext in cls.SUPPORTED_EXTENSIONS:
            return True
        try:
            with open(file_path, "rb") as f:
                sample = f.read(500).decode("utf-8", errors="replace")
            return bool(re.search(r'"[^"]+"\s*=\s*"[^"]*"\s*;', sample))
        except Exception:
            _swallowed()
            return False

    def load(self, file_path: str) -> list:
        self.file_path = file_path
        self.encoding  = self.detect_encoding(file_path)
        self.load_raw(file_path)
        self.line_ending = "\r\n" if b"\r\n" in self.original_bytes else "\n"
        self.entries = []

        enc = self.encoding or "utf-8"
        self.original_content = self.original_bytes.decode(enc, errors="replace")

        for idx, m in enumerate(self.ENTRY_PATTERN.finditer(self.original_content)):
            key, value = m.group(1), m.group(2)
            # decode Apple string escapes
            _unesc = lambda t: re.sub(r'\\(.)', lambda _m, _map={"n": "\n", "t": "\t", '"': '"', "\\": "\\"}: _map.get(_m.group(1), _m.group(0)), t)
            value = _unesc(value)
            key_d = _unesc(key)
            if value.strip():
                self.entries.append({
                    "key":      key_d,
                    "value":    value,
                    "path":     f"entry_{idx}",
                    "type":     "strings_entry",
                    "raw_key":  key,
                    "position": m.start(),
                })
        return self.entries

    def save(self, file_path: str, entries: list, encoding: str = "utf-8"):
        enc = encoding or self.encoding or "utf-8"
        content = self.original_content

        for entry in entries:
            tr = entry.get("translated", "")
            if not tr or tr == entry.get("value", ""):
                continue
            raw_key = entry.get("raw_key", entry.get("key", ""))

            def apple_escape(s):
                return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t")

            old_pattern = re.compile(
                r'("' + re.escape(raw_key) + r'"\s*=\s*)"(?:[^"\\]|\\.)*"(\s*;)',
                re.M
            )
            esc_tr = apple_escape(tr)
            new_content = old_pattern.sub(
                lambda m, t=esc_tr: m.group(1) + '"' + t + '"' + m.group(2),
                content, count=1)
            if new_content != content:
                content = new_content

        if self.line_ending == "\r\n":
            content = content.replace("\r\n", "\n").replace("\n", "\r\n")

        with open(file_path, "w", encoding=enc, errors="replace", newline="") as f:
            f.write(content)

    def get_file_info(self) -> dict:
        return {
            "format":        "Apple .strings",
            "encoding":      self.encoding,
            "total_entries": len(self.entries),
            "file_size":     os.path.getsize(self.file_path) if self.file_path else 0,
        }

    @staticmethod
    def get_supported_extensions() -> list:
        return StringsHandler.SUPPORTED_EXTENSIONS
