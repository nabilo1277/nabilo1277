#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج ملفات RESX / ResX - .NET / Unity / MonoGame
البنية XML:
  <data name="KEY" xml:space="preserve">
    <value>TEXT</value>
    <comment>COMMENT</comment>
  </data>
"""

from utils.errors import swallowed as _swallowed

import re
import os
from xml.etree import ElementTree as ET
from .base_handler import FileHandler, xml_escape_text, xml_locate_re


class ResxHandler(FileHandler):
    """معالج ملفات .resx لترجمة ألعاب .NET و Unity."""

    SUPPORTED_EXTENSIONS = [".resx", ".resw"]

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
            return "<root>" in sample and "<data" in sample and "<value>" in sample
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

        try:
            root = ET.fromstring(self.original_content)
            for data_el in root.findall(".//data"):
                name = data_el.get("name", "")
                value_el = data_el.find("value")
                if value_el is None:
                    continue
                value = (value_el.text or "").strip()
                if not value:
                    continue
                # تجاهل الموارد غير النصية
                type_attr = data_el.get("type", "")
                if type_attr and "System.String" not in type_attr and type_attr:
                    continue
                comment_el = data_el.find("comment")
                comment = (comment_el.text or "").strip() if comment_el is not None else ""
                self.entries.append({
                    "key":     name,
                    "value":   value,
                    "path":    f"data[@name='{name}']",
                    "type":    "resx_data",
                    "comment": comment,
                })
        except ET.ParseError:
            # fallback regex
            pat = re.compile(
                r'<data\s+name="([^"]+)"[^>]*>\s*<value>(.*?)</value>',
                re.S
            )
            for idx, m in enumerate(pat.finditer(self.original_content)):
                name, value = m.group(1), m.group(2).strip()
                if value:
                    self.entries.append({
                        "key":   name,
                        "value": value,
                        "path":  f"regex_{idx}",
                        "type":  "resx_data",
                    })
        return self.entries

    def save(self, file_path: str, entries: list, encoding: str = "utf-8"):
        enc = encoding or self.encoding or "utf-8"
        content = self.original_content
        spans = []
        used = set()

        for entry in entries:
            tr = entry.get("translated", "")
            if not tr or tr == entry.get("value", ""):
                continue
            orig = entry.get("value", "")
            name = entry.get("key", "")
            # <value>orig</value> داخل data بـ name المحدد (يتسامح مع entities والمسافات)
            loc = xml_locate_re(
                content,
                r'<data\s+name="' + re.escape(name) + r'"[^>]*>\s*<value>\s*',
                orig, r'\s*</value>', used, re.S)
            if loc:
                spans.append((loc[0], loc[1], xml_escape_text(tr)))

        from file_handlers.filter_core import apply_spans     # تمريرة واحدة (لا نسخ للملف لكل سطر)
        content = apply_spans(content, spans)

        if self.line_ending == "\r\n":
            content = content.replace("\r\n", "\n").replace("\n", "\r\n")

        with open(file_path, "w", encoding=enc, errors="replace", newline="") as f:
            f.write(self.sync_xml_declaration(content, enc))

    def get_file_info(self) -> dict:
        return {
            "format":        ".NET RESX",
            "encoding":      self.encoding,
            "total_entries": len(self.entries),
            "file_size":     os.path.getsize(self.file_path) if self.file_path else 0,
        }

    @staticmethod
    def get_supported_extensions() -> list:
        return ResxHandler.SUPPORTED_EXTENSIONS
