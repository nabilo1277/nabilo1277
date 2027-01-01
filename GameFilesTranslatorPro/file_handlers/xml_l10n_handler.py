#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج XML l10n عام — يدعم أي نمط:
  Farming Simulator:  <text name="KEY"   text="VALUE"/>
  Bannerlord:         <string id="KEY"   text="VALUE"/>
  وأي نمط مشابه:     <TAG ATTR="KEY"    text="VALUE"/>
"""

from utils.errors import swallowed as _swallowed

import re
import html
from .base_handler import FileHandler


class XmlL10nHandler(FileHandler):

    def __init__(self):
        super().__init__()
        self.lines_structure  = []
        self.original_lines   = []
        self.original_content = ""
        self.line_ending      = "\n"

    # regex عام: tag + أي attribute كـ key + text= كـ value (دون الدخول داخل قيم خصائص أخرى)
    _ATTR_VAL = r'(?:"[^"]*"|\'[^\']*\')'
    _ENTRY_RX = re.compile(
        r'<(?P<tag>\w[\w:]*)\s+'         # <tag
        r'(?P<attr>\w+)\s*=\s*"(?P<key>[^"]+)"'  # attr="KEY"
        r'(?:\s+[\w:.-]+\s*=\s*' + _ATTR_VAL + r')*?'
        r'\s+text\s*=\s*"(?P<value>(?:[^"\\]|\\.)*)"',  # text="VALUE"
        re.DOTALL
    )

    # regex لاستبدال text= الأخير فقط في المطابقة عند الحفظ
    _VALUE_RX = re.compile(
        r'(\btext\s*=\s*")(?:[^"\\]|\\.)*(")\Z',
        re.DOTALL
    )

    # ──────────────────────────────────────────────────────────
    def load(self, file_path):
        self.file_path = file_path
        self.encoding  = self.detect_encoding(file_path)
        enc = self.encoding if self.encoding not in (None, "ascii") else "utf-8"

        with open(file_path, "r", encoding=enc,
                  errors="replace", newline="") as f:
            self.original_content = f.read()

        with open(file_path, "rb") as f:
            raw = f.read(4096)
        self.line_ending = "\r\n" if b"\r\n" in raw else "\n"

        self.original_lines  = self.original_content.splitlines()
        self.entries         = []
        self.lines_structure = []

        # خريطة char_pos → line_num
        line_starts = [0]
        for i, ch in enumerate(self.original_content):
            if ch == "\n" and i + 1 < len(self.original_content):
                line_starts.append(i + 1)

        def pos_to_line(pos):
            lo, hi = 0, len(line_starts) - 1
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if line_starts[mid] <= pos:
                    lo = mid
                else:
                    hi = mid - 1
            return lo + 1

        entry_index = 0
        entry_lines = set()

        for m in self._ENTRY_RX.finditer(self.original_content):
            key   = m.group("key")
            value = m.group("value")
            value = html.unescape(value)   # يشمل &#xA; و&apos; وغيرها

            start_line = pos_to_line(m.start())
            orig_line  = (self.original_lines[start_line - 1]
                          if start_line <= len(self.original_lines) else "")

            indent_m = re.match(r'^(\s*)', orig_line)
            indent   = indent_m.group(1) if indent_m else ""

            tail_m = re.search(r'(\s*/?>)\s*$', orig_line)
            tail   = tail_m.group(1) if tail_m else " />"

            entry = {
                "key":           key,
                "value":         value,
                "type":          "xml_l10n",
                "line":          start_line,
                "original_line": orig_line,
                "_match_start":  m.start(),
                "_match_end":    m.end(),
                "_indent":       indent,
                "_tail":         tail,
            }

            self.entries.append(entry)
            self.lines_structure.append({
                "type":        "entry",
                "index":       entry_index,
                "line_num":    start_line,
                "match_start": m.start(),
                "match_end":   m.end(),
            })
            entry_lines.add(start_line)
            entry_index += 1

        for line_num, line_content in enumerate(self.original_lines, 1):
            if line_num not in entry_lines:
                self.lines_structure.append({
                    "type":     "skip",
                    "content":  line_content,
                    "line_num": line_num,
                })

        self.lines_structure.sort(key=lambda s: s["line_num"])
        return self.entries

    # ──────────────────────────────────────────────────────────
    def save(self, file_path, entries, encoding=None):
        enc = (
            (encoding if encoding not in (None, "ascii") else None)
            or (self.encoding if self.encoding not in (None, "ascii") else None)
            or "utf-8"
        )
        result = self.original_content

        replacements = []
        for entry in entries:
            translated = entry.get("translated", "")
            if not translated.strip() or translated == entry.get("value", ""):
                continue
            ms = entry.get("_match_start")
            me = entry.get("_match_end")
            if ms is None or me is None:
                continue
            tr_xml = (translated
                      .replace("&", "&amp;")
                      .replace('"', "&quot;")
                      .replace("<", "&lt;")
                      .replace(">", "&gt;")
                      .replace("\r", "&#xD;")
                      .replace("\n", "&#xA;")
                      .replace("\t", "&#x9;"))
            orig_chunk = result[ms:me]
            new_chunk  = self._VALUE_RX.sub(
                lambda m, _tr=tr_xml: m.group(1) + _tr + m.group(2), orig_chunk)
            if new_chunk != orig_chunk:
                replacements.append((ms, me, new_chunk))

        from file_handlers.filter_core import apply_spans     # تمريرة واحدة (لا نسخ للملف لكل سطر)
        result = apply_spans(result, replacements)

        with open(file_path, "w", encoding=enc, newline="") as f:
            f.write(self.sync_xml_declaration(result, enc))

    # ──────────────────────────────────────────────────────────
    def get_file_info(self):
        return {
            "format":        "XML l10n",
            "encoding":      self.encoding or "utf-8",
            "total_entries": len(self.entries),
            "pattern":       "xml_l10n",
        }

    @staticmethod
    def can_handle(file_path):
        """
        يقبل أي XML يحتوي على:
          <أي_tag أي_attr="KEY" text="VALUE"/>
        يفحص أول 8KB.
        """
        try:
            rx = re.compile(
                r'<\w[\w:]*\s+\w+\s*=\s*"[^"]+"\s+text\s*=\s*"'
                r'|<\w[\w:]*\s+\w+\s*=\s*"[^"]+"\s[^>]*\s+text\s*=\s*"'
            )
            with open(file_path, "r", encoding="utf-8",
                      errors="replace", newline="") as f:
                content = f.read(8192)
            return bool(rx.search(content))
        except Exception:
            _swallowed()
            return False
