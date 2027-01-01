#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج ملفات PO/POT - GNU Gettext
يُستخدم في ألعاب كثيرة مثل:
  - Godot Engine (.po)
  - RPG Maker MV/MZ (عبر plugins)
  - Ren'Py
  - وكثير من الألعاب المفتوحة المصدر
البنية:
  #: reference
  #, fuzzy
  msgctxt "context"
  msgid  "source text"
  msgstr "translated text"
"""

from utils.errors import swallowed as _swallowed

import re
import os
from functools import lru_cache
from .base_handler import FileHandler


class PoHandler(FileHandler):
    """معالج ملفات PO/POT (GNU Gettext)."""

    NORMALIZE_CR_ONLY = True      # ملفات بنهايات CR وحدها تُحلَّل كـ LF ثم تُعاد

    SUPPORTED_EXTENSIONS = [".po", ".pot"]

    def __init__(self):
        super().__init__()
        self.line_ending = "\n"
        self.original_lines = []

    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        ext = os.path.splitext(file_path)[1].lower()
        if ext in (".po", ".pot"):
            return True
        try:
            with open(file_path, "rb") as f:
                sample = f.read(1000).decode("utf-8", errors="replace")
            return "msgid" in sample and "msgstr" in sample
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
        if enc.lower() == "ascii":
            enc = "utf-8"

        content = self.original_bytes.decode(enc, errors="replace")
        self.original_content = content
        self.original_lines   = content.splitlines()

        # تحليل blocks
        blocks = self._split_blocks(content)
        for idx, block in enumerate(blocks):
            self.entries.extend(self._parse_block(block, idx))

        return self.entries

    def _split_blocks(self, content: str) -> list:
        """تقسيم الملف إلى كتل: كل كتلة = تعليقات + msgctxt + msgid (+ الجمع) + msgstr.

        كان التقسيم عند كل «msgid» فقط، فتذهب تعليقات المدخلة و`#, fuzzy` و`msgctxt`
        (وكلها تسبق msgid) إلى ذيل الكتلة **السابقة**: السياق يُنسب لسطر آخر.
        الآن تبدأ الكتلة الجديدة عند أول تعليق/‏msgctxt/‏msgid يأتي بعد msgstr.
        مجموع الكتل يساوي الملف حرفياً (الحفظ يعتمد على ذلك لحساب المواضع)."""
        blocks = []
        current = []
        seen_msgstr = False
        for line in content.splitlines(keepends=True):
            stripped = line.strip()
            starts_entry = (stripped.startswith("#") or stripped.startswith("msgctxt")
                            or self._MSGID_LINE.match(stripped) is not None)
            if seen_msgstr and starts_entry and current:
                blocks.append("".join(current))
                current = []
                seen_msgstr = False
            current.append(line)
            # «#~ msgstr» (مدخلة مهجورة) تُغلق كتلتها أيضاً حتى لا تبتلع المدخلة التالية
            if stripped.startswith("msgstr") or self._OBSOLETE_MSGSTR.match(stripped):
                seen_msgstr = True
        if current:
            blocks.append("".join(current))
        return blocks

    _MSGID_LINE = re.compile(r'msgid(?:[ \t]|"|$)')          # لا يطابق msgid_plural
    _OBSOLETE_MSGSTR = re.compile(r'#~\|?[ \t]*msgstr')
    _PLURAL_INDEX = re.compile(r'^[ \t]*msgstr\[(\d+)\]', re.M)
    _FLAG_LINE = re.compile(r'^([ \t]*#,)([^\r\n]*)(\r?\n|$)', re.M)

    def _parse_block(self, block: str, idx: int):
        """يحلل كتلة واحدة — يُرجع قائمة مدخلات (واحدة، أو واحدة لكل صيغة جمع)."""
        comments = re.findall(r'^[ \t]*(#[^\r\n]*)', block, re.M)
        references = [c for c in comments if c.startswith("#:")]
        flags      = [c for c in comments if c.startswith("#,")]
        context    = self._extract_field(block, "msgctxt")
        msgid      = self._extract_field(block, "msgid")

        if not msgid:
            return []  # header أو فارغ أو مدخلة مهجورة (#~)

        key = f"{context}|{msgid}" if context else msgid
        base = {
            "path":      "; ".join(references),
            "type":      "po_entry",
            "context":   context,
            "flags":     ", ".join(flags),
            "block_idx": idx,
        }

        # ── صيغ الجمع: msgid_plural + msgstr[0..n] ──────────────────
        # كانت تظهر سطراً واحداً بلا ترجمة ولا تُكتب أبداً (لا يوجد «msgstr "…"» ليُستبدل).
        plural = self._extract_field(block, "msgid_plural")
        indexes = sorted({int(n) for n in self._PLURAL_INDEX.findall(block)})
        if plural and indexes:
            out = []
            for n in indexes:
                out.append(dict(
                    base,
                    key="{}[{}]".format(key, n),
                    value=msgid if n == 0 else plural,
                    translated=self._extract_field(block, "msgstr[{}]".format(n)) or "",
                    plural_index=n,
                    msgid=msgid,
                ))
            return out

        return [dict(base, key=key, value=msgid,
                     translated=self._extract_field(block, "msgstr") or "")]

    @staticmethod
    @lru_cache(maxsize=64)
    def _field_pattern(field: str):
        """حقل PO مع كل سطوره التابعة، ويعمل أيضاً بلا newline أخير.

        مخزَّن: كان يُبنى من جديد لكل حقل في كل مدخلة (4 مرات × عدد الأسطر)."""
        return re.compile(
            r'^[ \t]*' + re.escape(field) + r'[ \t]+"((?:[^"\\]|\\.)*)"[ \t]*(?:\r?\n|$)'
            r'((?:^[ \t]*"(?:[^"\\]|\\.)*"[ \t]*(?:\r?\n|$))*)',
            re.M,
        )

    @classmethod
    def _extract_field(cls, block: str, field: str) -> str:
        """يستخرج قيمة حقل مثل msgid أو msgstr."""
        m = cls._field_pattern(field).search(block)
        if not m:
            return ""
        result = m.group(1)
        for cont in re.findall(r'^[ \t]*"((?:[^"\\]|\\.)*)"', m.group(2), re.M):
            result += cont
        # تمريرة واحدة مع الإبقاء على أي escape غير معروف كما هو.
        return re.sub(
            r'\\(.)',
            lambda match: {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}.get(
                match.group(1), match.group(0)
            ),
            result,
        )

    @staticmethod
    def _escape(text: str) -> str:
        return (text.replace("\\", "\\\\").replace('"', '\\"')
                .replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t"))

    def save(self, file_path: str, entries: list, encoding: str = "utf-8"):
        """يحفظ الملف بتحديث msgstr لكل entry."""
        if not self.original_content:
            return

        enc = encoding or self.encoding or "utf-8"
        content = self.original_content
        blocks = self._split_blocks(content)
        offsets = []
        position = 0
        for block in blocks:
            offsets.append(position)
            position += len(block)

        replacements = []
        unfuzzy = set()          # كتل كُتبت فيها ترجمة ⇒ تُرفع عنها علامة fuzzy
        for entry in entries:
            tr = str(entry.get("translated", "") or "")

            plural_n = entry.get("plural_index")
            is_plural = isinstance(plural_n, int)
            # للجمع: value هو msgid_plural للصيغ ≥1، والهوية تبقى msgid المفرد
            msgid = str(entry.get("msgid", "")) if is_plural else str(entry.get("value", ""))
            field = "msgstr[{}]".format(plural_n) if is_plural else "msgstr"
            context = str(entry.get("context", "") or "")
            idx = entry.get("block_idx")
            if isinstance(idx, int) and 0 <= idx < len(blocks):
                candidates = [idx]
            else:
                # توافقاً مع Entries الخارجية بلا block_idx: لا نخمّن بين نسختين متماثلتين.
                candidates = [
                    i for i, block in enumerate(blocks)
                    if self._extract_field(block, "msgid") == msgid
                    and self._extract_field(block, "msgctxt") == context
                ]
            if len(candidates) != 1:
                continue
            idx = candidates[0]
            block = blocks[idx]
            # امنع Entry قديماً من الكتابة في كتلة تغيّرت بعد التحميل.
            if (self._extract_field(block, "msgid") != msgid
                    or self._extract_field(block, "msgctxt") != context):
                continue
            # لا نعيد تنسيق هدف لم يتغيّر، لكن الفراغ والمساواة مع msgid
            # تعديلان صالحان ويجب كتابتهما بدلاً من إبقاء الترجمة القديمة.
            if tr == self._extract_field(block, field):
                continue
            match = self._field_pattern(field).search(block)
            if not match:
                continue

            old_field = match.group(0)
            eol = "\r\n" if old_field.endswith("\r\n") else "\n" if old_field.endswith("\n") else ""
            indent = re.match(r"[ \t]*", old_field).group(0)
            new_field = '{}{} "{}"{}'.format(indent, field, self._escape(tr), eol)
            replacements.append((offsets[idx] + match.start(), offsets[idx] + match.end(), new_field))
            if tr.strip():
                unfuzzy.add(idx)

        # ── رفع «fuzzy» عن الكتل المترجمة ───────────────────────────
        # gettext (msgfmt) يُسقط كل مدخلة عليها fuzzy من الملف المُجمَّع، فكانت الترجمة
        # تُكتب في ‎.po ثم لا تظهر في اللعبة. المترجم راجع السطر ⇒ لم يعد «غير مؤكد».
        for idx in unfuzzy:
            for fm in self._FLAG_LINE.finditer(blocks[idx]):
                flags = [f.strip() for f in fm.group(2).split(",") if f.strip()]
                if "fuzzy" not in flags:
                    continue
                kept = [f for f in flags if f != "fuzzy"]
                line = (fm.group(1) + " " + ", ".join(kept) + fm.group(3)) if kept else ""
                replacements.append((offsets[idx] + fm.start(), offsets[idx] + fm.end(), line))

        # تطبيق الاستبدالات من مواضعها يمنع msgid المكرر مع msgctxt مختلف
        # من الكتابة في أول كتلة، ويدعم msgid/msgstr متعدد الأسطر.
        from file_handlers.filter_core import apply_spans
        content = apply_spans(content, replacements)

        with open(file_path, "w", encoding=enc, errors="replace", newline="") as f:
            f.write(content)

    def get_file_info(self) -> dict:
        translated = sum(1 for e in self.entries if e.get("translated", "").strip())
        return {
            "format":        "PO/POT (Gettext)",
            "encoding":      self.encoding,
            "total_entries": len(self.entries),
            "translated":    translated,
            "untranslated":  len(self.entries) - translated,
            "file_size":     os.path.getsize(self.file_path) if self.file_path else 0,
        }

    @staticmethod
    def get_supported_extensions() -> list:
        return PoHandler.SUPPORTED_EXTENSIONS
