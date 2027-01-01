#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج ملفات YAML - ألعاب متعددة
يدعم:
  - RPG Maker MV/MZ
  - Godot (text resources)
  - Unity YAML (.yaml / .yml)
  - Ren'Py YAML
  - ألعاب Rails/Ruby
"""

import json
import re
import os
from .base_handler import FileHandler


class YamlHandler(FileHandler):
    """معالج ملفات YAML لترجمة الألعاب."""

    SUPPORTED_EXTENSIONS = [".yaml", ".yml"]

    def __init__(self):
        super().__init__()
        self.line_ending = "\n"
        self.structure   = []  # [(line_idx, key_path, value, indent)]
        self._slots      = {}

    def load(self, file_path: str) -> list:
        self.file_path = file_path
        self.encoding  = self.detect_encoding(file_path)
        self.load_raw(file_path)
        self.line_ending = "\r\n" if b"\r\n" in self.original_bytes else "\n"
        self.entries = []

        enc = self.encoding or "utf-8"
        if enc.lower() == "ascii":
            enc = "utf-8"
        self.original_content = self.original_bytes.decode(enc, errors="replace")

        lines = self.original_content.splitlines()
        self._parse_yaml_lines(lines)
        return self.entries

    # ── تحليل السطر ───────────────────────────────────────────────
    _KEY_RE   = re.compile(r"(?P<key>\"(?:[^\"\\]|\\.)*\"|'(?:[^']|'')*'|[\w.\-/ ]+?)\s*:(?=\s|$)")
    _DASH_RE  = re.compile(r"-(?=\s|$)[ \t]*")
    _BLOCK_RE = re.compile(r"^(?P<style>[|>])(?P<ind>[+\-]?\d?[+\-]?)\s*(?:#.*)?$")
    _DQ_RE    = re.compile(r'"(?:[^"\\]|\\.)*"')
    _SQ_RE    = re.compile(r"'(?:[^']|'')*'")

    @classmethod
    def _split_scalar(cls, rest: str):
        """(raw, kind) لقيمة على سطر واحد؛ raw بلا التعليق اللاحق ولا الفراغ الطرفي.

        kind: "dq" · "sq" · "plain" · None (قيمة لا تُمسّ: مرساة ‎&a‎، إحالة ‎*a‎، وسم ‎!t‎،
        قائمة ‎[…]‎، كائن ‎{…}‎، أو نص بين علامتين لم يُغلق على السطر نفسه)."""
        if not rest:
            return "", None
        c = rest[0]
        if c in "\"'":
            m = (cls._DQ_RE if c == '"' else cls._SQ_RE).match(rest)
            if not m:
                return "", None
            tail = rest[m.end():].strip()
            if tail and not tail.startswith("#"):
                return "", None                  # مثل: "a" b — ليس نصاً واحداً
            return m.group(0), ("dq" if c == '"' else "sq")
        if c in "&*!|>[{%@`":
            return "", None
        raw = re.split(r"\s+#", rest, maxsplit=1)[0].rstrip()
        return raw, ("plain" if raw else None)

    def _parse_yaml_lines(self, lines: list):
        """يحلل YAML سطراً بسطر: ‎key: value‎ وعناصر القوائم ‎- …‎ وكتل ‎|‎ و ‎>‎.

        كل قيمة تُسجَّل بموضعها الدقيق في السطر (‎_slots‎)، فيستبدل الحفظ القيمة وحدها
        ويبقى المفتاح والمسافات والتعليق اللاحق كما هي."""
        stack = []            # [indent, key أو "[n]", عدّاد عناصر القائمة تحته]
        root = [0, "", 0]
        self.structure = []
        self._slots = {}      # line_idx -> وصف موضع القيمة
        n = len(lines)
        i = 0
        while i < n:
            line = lines[i]
            stripped = line.strip()
            if (not stripped or stripped[0] in "#%" or stripped.startswith("---")
                    or stripped == "..."):
                if stripped.startswith("---"):           # وثيقة جديدة (Unity: --- !u!114 &1)
                    stack, root = [], [0, "", 0]
                self.structure.append((i, None, None, 0))
                i += 1
                continue

            indent = len(line) - len(line.lstrip())
            pos = indent
            in_seq = False
            while True:                                  # «- » وقد تتكرر: - - x
                m = self._DASH_RE.match(line, pos)
                if not m:
                    break
                while stack and (stack[-1][0] > pos
                                 or (stack[-1][0] == pos and stack[-1][1].startswith("["))):
                    stack.pop()
                owner = stack[-1] if stack else root
                stack.append([pos, "[{}]".format(owner[2]), 0])
                owner[2] += 1
                in_seq = True
                pos = m.end()

            if pos >= len(line):                         # «-» وحدها: العنصر في الأسطر التالية
                self.structure.append((i, None, None, indent))
                i += 1
                continue

            km = self._KEY_RE.match(line, pos)
            if km:
                while stack and stack[-1][0] >= pos:
                    stack.pop()
                stack.append([pos, self._clean_yaml_value(km.group("key")).strip(), 0])
                vpos = km.end()
                while vpos < len(line) and line[vpos] in " \t":
                    vpos += 1
            elif in_seq:
                vpos = pos
            else:
                # سطر متابعة لقيمة متعددة الأسطر — لا يُمسّ
                self.structure.append((i, None, stripped, indent))
                i += 1
                continue

            full_key = self._path_of(stack)
            rest = line[vpos:]

            if rest.strip() and self._BLOCK_RE.match(rest.strip()):
                j = i + 1
                while j < n and (not lines[j].strip()
                                 or len(lines[j]) - len(lines[j].lstrip()) > indent):
                    j += 1
                end = j
                while end > i + 1 and not lines[end - 1].strip():
                    end -= 1                             # الأسطر الفارغة الأخيرة ليست من النص
                body = lines[i + 1:end]
                if body:
                    block_indent = min(len(l) - len(l.lstrip()) for l in body if l.strip())
                    text = "\n".join(l[block_indent:] if l.strip() else "" for l in body)
                    if self._is_translatable(text):
                        self.entries.append({
                            "key": full_key, "value": text, "path": full_key,
                            "type": "yaml_block", "line_idx": i, "indent": indent,
                        })
                        self._slots[i] = {"kind": "block", "first": i + 1, "last": end,
                                          "indent": block_indent, "value": text}
                for k in range(i, j):
                    self.structure.append((k, full_key if k == i else None, None, indent))
                i = j
                continue

            raw, kind = self._split_scalar(rest)
            clean_val = self._clean_yaml_value(raw) if kind else ""
            if kind and clean_val and self._is_translatable(clean_val):
                self.entries.append({
                    "key": full_key, "value": clean_val, "path": full_key,
                    "type": "yaml_inline", "line_idx": i, "indent": indent,
                })
                self._slots[i] = {"kind": "inline", "start": vpos, "end": vpos + len(raw),
                                  "quote": {"dq": '"', "sq": "'"}.get(kind, ""),
                                  "value": clean_val}
                self.structure.append((i, full_key, clean_val, indent))
            else:
                self.structure.append((i, full_key, None, indent))
            i += 1

    @staticmethod
    def _path_of(stack) -> str:
        out = ""
        for _ind, key, _n in stack:
            if key.startswith("["):
                out += key
            else:
                out = out + "." + key if out else key
        return out

    @staticmethod
    def _clean_yaml_value(value: str) -> str:
        """فك قيمة YAML مع قواعد الاقتباس، دون قص مسافات محفوظة داخلها."""
        raw = (value or "").strip()
        if len(raw) >= 2 and raw.startswith('"') and raw.endswith('"'):
            try:
                decoded = json.loads(raw)
                return decoded if isinstance(decoded, str) else raw[1:-1]
            except (ValueError, TypeError):
                # تسامح مع امتدادات YAML غير المعروفة دون حذف شرطاتها.
                inner = raw[1:-1]
                return re.sub(
                    r'\\(.)',
                    lambda m: {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}.get(
                        m.group(1), m.group(0)), inner)
        if len(raw) >= 2 and raw.startswith("'") and raw.endswith("'"):
            # في YAML المفرد لا توجد backslash escapes؛ الاقتباس يكتب مرتين.
            return raw[1:-1].replace("''", "'")
        return raw

    @staticmethod
    def _is_translatable(text: str) -> bool:
        if not text or len(text) < 2:
            return False
        # تجاهل القيم التقنية
        if re.match(r'^[\d\.\-\+\s]+$', text):
            return False
        if re.match(r'^(?:true|false|null|yes|no|on|off)$', text, re.I):
            return False
        if re.match(r'^0x[0-9a-fA-F]+$', text):
            return False
        if re.match(r'^[A-Z_]+$', text) and "_" in text:  # CONSTANT_NAME
            return False
        return bool(re.search(r'[^\W\d_]', text))

    _PLAIN_UNSAFE_START = (" ", "-", "[", "]", "{", "}", "&", "*", "!", "|", ">", "%", "@",
                           "`", "?", ",", "#", '"', "'")
    _PLAIN_RESERVED = re.compile(
        r"^(?:true|false|null|yes|no|on|off|y|n|~|"
        r"[-+]?(?:\d[\d_]*\.?\d*(?:e[-+]?\d+)?|\.\d+|0x[0-9a-f]+|\.inf|\.nan))$", re.I)

    @classmethod
    def _format_scalar(cls, text: str, quote: str) -> str:
        """يكتب القيمة بأسلوب الأصل ما دام آمناً، وإلا بين علامتين مزدوجتين."""
        multiline = any(c in text for c in ("\n", "\r"))
        if quote == "'" and not multiline:
            return "'" + text.replace("'", "''") + "'"
        if (not quote and not multiline and text == text.strip()
                and not any(c in text for c in (":", "#", '"', "'", "\t"))
                and not text.startswith(cls._PLAIN_UNSAFE_START)
                and not cls._PLAIN_RESERVED.match(text)):
            return text
        # JSON double-quoted string مجموعة فرعية صالحة من YAML
        return json.dumps(text, ensure_ascii=False)

    @staticmethod
    def _split_eol(line):
        for eol in ("\r\n", "\n", "\r"):
            if line.endswith(eol):
                return line[:-len(eol)], eol
        return line, ""

    def save(self, file_path: str, entries: list, encoding: str = "utf-8"):
        """يحفظ الملف مع تحديث القيم المترجمة."""
        if not self.original_content:
            return

        enc = encoding or self.encoding or "utf-8"
        lines = self.original_content.splitlines(keepends=True)
        slots = getattr(self, "_slots", {})

        replace = {}          # line_idx -> النص الجديد
        drop = set()          # بقية أسطر الكتلة القديمة
        for entry in entries:
            tr = entry.get("translated", "")
            if not tr or tr == entry.get("value", ""):
                continue
            idx = entry.get("line_idx")
            slot = slots.get(idx)
            # تقدّم محفوظ من نسخة أخرى للملف: السطر لم يعد يحمل النص نفسه ⇒ لا نكتب في غير مكانه
            if slot is None or slot["value"] != entry.get("value", ""):
                continue
            body, eol = self._split_eol(lines[idx])
            if slot["kind"] == "inline":
                new_value = self._format_scalar(tr, slot["quote"])
                replace[idx] = body[:slot["start"]] + new_value + body[slot["end"]:] + eol
            else:
                first, last = slot["first"], slot["last"]
                pad = " " * slot["indent"]
                nl = eol or self.line_ending
                last_eol = self._split_eol(lines[last - 1])[1]
                parts = tr.replace("\r\n", "\n").replace("\r", "\n").split("\n")
                new_lines = [(pad + p if p else "") + nl for p in parts]
                new_lines[-1] = self._split_eol(new_lines[-1])[0] + last_eol
                replace[first] = "".join(new_lines)
                drop.update(range(first + 1, last))

        content = "".join(replace.get(i, line) for i, line in enumerate(lines) if i not in drop)

        with open(file_path, "w", encoding=enc, errors="replace", newline="") as f:
            f.write(content)

    def get_file_info(self) -> dict:
        return {
            "format":        "YAML",
            "encoding":      self.encoding,
            "total_entries": len(self.entries),
            "file_size":     os.path.getsize(self.file_path) if self.file_path else 0,
        }

    @staticmethod
    def get_supported_extensions() -> list:
        return YamlHandler.SUPPORTED_EXTENSIONS
