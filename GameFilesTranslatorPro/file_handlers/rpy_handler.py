#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج ملفات Ren'Py (.rpy) — ملفات الترجمة التي يولّدها Ren'Py في game/tl/<lang>/

يقرأ النوعين اللذين يكتبهما «Generate Translations»:

  1) كتل الحوار — وهي معظم نص اللعبة:
        # game/script.rpy:10
        translate arabic start_a170b500:

            # e "Hello there."          ← الأصل (تعليق)
            e "Hello there."            ← الترجمة (تُستبدل السلسلة فقط)

  2) كتل السلاسل (قوائم، واجهة):
        translate arabic strings:
            old "Go left"
            new "Go left"

الحفظ يستبدل محتوى السلسلة المترجمة فقط — اسم الشخصية والصفات و`with` والبنية لا تُمس.
"""

from utils.errors import swallowed as _swallowed

import re
import os
from .base_handler import FileHandler


class RpyHandler(FileHandler):
    """معالج ترجمات Ren'Py (old/new)."""

    NORMALIZE_CR_ONLY = True      # ملفات بنهايات CR وحدها تُحلَّل كـ LF ثم تُعاد

    SUPPORTED_EXTENSIONS = [".rpy"]

    # سلسلة Ren'Py في سطر واحد، بعلامة مزدوجة أو مفردة (Ren'Py لا يسمح بأسطر خام داخلها)
    _STR = r'''(?:"(?:[^"\\\r\n]|\\.)*"|'(?:[^'\\\r\n]|\\.)*')'''
    STR_RE = re.compile(_STR)
    # old/new — سطر كامل؛ \r? لدعم ملفات Windows (\r\n)
    OLD_RE = re.compile(r'^[ \t]*old[ \t]+(' + _STR + r')[ \t]*\r?$', re.M)
    NEW_RE = re.compile(r'^[ \t]*new[ \t]+(' + _STR + r')[ \t]*\r?$', re.M)
    # رأس كتلة: translate <lang> <id>:  (في العمود الأول)
    BLOCK_RE = re.compile(r'^translate[ \t]+(\w+)[ \t]+(\w+)[^\r\n:]*:[ \t]*\r?$', re.M)
    # عبارات فيها سلاسل ليست حواراً (أسماء ملفات/تعابير) — لا تُعرض للترجمة
    _NON_SAY = ("voice", "play", "queue", "stop", "show", "scene", "hide", "with", "image",
                "define", "default", "call", "jump", "return", "pass", "window", "pause",
                "nvl", "$", "python", "init", "label", "if", "elif", "else", "while", "for",
                "menu", "style", "screen", "transform", "camera", "old", "new", "translate")

    def __init__(self):
        super().__init__()
        self._spans = []  # (start, end, quote) لمحتوى السلسلة المترجمة لكل entry

    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        try:
            if os.path.splitext(file_path)[1].lower() != ".rpy":
                return False
            with open(file_path, "rb") as f:
                sample = f.read(8192).decode("utf-8", errors="replace")
            if cls.OLD_RE.search(sample) and cls.NEW_RE.search(sample):
                return True
            return cls.BLOCK_RE.search(sample) is not None
        except Exception:
            _swallowed()
            return False

    @staticmethod
    def _unescape(s: str) -> str:
        out = []
        i = 0
        while i < len(s):
            c = s[i]
            if c == "\\" and i + 1 < len(s):
                nxt = s[i + 1]
                # التسلسلات المعروفة تُفك، وغيرها يبقى كما كتبه Ren'Py؛
                # حذف الشرطة من \[ أو \q كان يغيّر النص الأصلي المعروض.
                out.append({"n": "\n", "r": "\r", "t": "\t", '"': '"', "'": "'", "\\": "\\"}.get(nxt, "\\" + nxt))
                i += 2
            else:
                out.append(c)
                i += 1
        return "".join(out)

    @staticmethod
    def _escape(s: str, quote: str = '"') -> str:
        return (s.replace("\\", "\\\\").replace(quote, "\\" + quote)
                 .replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t"))

    # ── تحليل عبارة الحوار ───────────────────────────────────────────
    @classmethod
    def _say_string(cls, stmt: str):
        """موضع سلسلة الحوار داخل عبارة say: (start, end) شاملاً علامتي الاقتباس، أو None.

        e "نص" · "نص" · e happy "نص" · "الاسم" "نص" · e "نص" with dissolve ·
        e "نص" (what_color="#f00") — الحوار هو آخر سلسلة خارج الأقواس."""
        head = stmt.lstrip()
        if not head or head.startswith("#"):
            return None
        first = re.match(r"[\w$]+|\$", head)
        if first and first.group(0) in cls._NON_SAY:
            return None
        depth = 0
        found = None
        i = 0
        n = len(stmt)
        while i < n:
            ch = stmt[i]
            if ch in "\"'":
                m = cls.STR_RE.match(stmt, i)
                if not m:
                    return None                    # سلسلة غير مغلقة/متعددة الأسطر: لا نخمّن
                if depth == 0:
                    found = (m.start(), m.end())
                i = m.end()
                continue
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth = max(0, depth - 1)
            elif ch == "#" and depth == 0:
                break                              # تعليق في آخر السطر
            i += 1
        return found

    def _load_dialogue_blocks(self, content: str, found: list):
        heads = list(self.BLOCK_RE.finditer(content))
        for bi, hm in enumerate(heads):
            ident = hm.group(2)
            if ident in ("strings", "python", "style"):
                continue
            body_start = hm.end()
            body_end = heads[bi + 1].start() if bi + 1 < len(heads) else len(content)
            sources, targets = [], []
            pos = body_start
            for line in content[body_start:body_end].splitlines(keepends=True):
                line_start = pos
                pos += len(line)
                text = line.rstrip("\r\n")
                if not text.strip():
                    continue
                if text[:1] not in " \t":
                    break                          # خرجنا من الكتلة (سطر في العمود الأول)
                stripped = text.lstrip()
                if stripped.startswith("#"):
                    inner = stripped[1:]
                    sp = self._say_string(inner)
                    if sp:
                        sources.append(self._unescape(inner[sp[0] + 1:sp[1] - 1]))
                    continue
                sp = self._say_string(text)
                if sp:
                    targets.append((line_start + sp[0], line_start + sp[1]))
            for ti, (st, en) in enumerate(targets):
                quote = content[st]
                current = self._unescape(content[st + 1:en - 1])
                # الأصل من سطر التعليق المقابل؛ إن غاب (ملف محرَّر يدوياً) فالنص الحالي هو الأصل
                source = sources[ti] if len(sources) == len(targets) else current
                if not source.strip():
                    continue
                initial = current if current and current != source else ""
                found.append((st + 1, en - 1, quote, {
                    "key": "{}#{}".format(ident, ti + 1) if len(targets) > 1 else ident,
                    "value": source,
                    "translated": initial,
                    "_initial_translated": initial,
                    "type": "rpy_dialogue",
                }))

    def _load_old_new(self, content: str, found: list):
        for om in self.OLD_RE.finditer(content):
            nm = self.NEW_RE.search(content, om.end())
            if not nm:
                continue
            # يجب ألا يتجاوز new كتلة الترجمة (لا old آخر بينهما)
            between = content[om.end():nm.start()]
            if self.OLD_RE.search(between):
                continue
            old_text = self._unescape(om.group(1)[1:-1])
            new_text = self._unescape(nm.group(1)[1:-1])
            if not old_text.strip():
                continue
            initial = new_text if new_text and new_text != old_text else ""
            found.append((nm.start(1) + 1, nm.end(1) - 1, nm.group(1)[0], {
                "key": old_text,
                "value": old_text,
                "translated": initial,
                "_initial_translated": initial,
                "type": "rpy_old_new",
            }))

    def load(self, file_path: str) -> list:
        self.file_path = file_path
        self.encoding = self.detect_encoding(file_path)
        self.load_raw(file_path)
        self.line_ending = "\r\n" if b"\r\n" in self.original_bytes[:4096] else "\n"
        self.original_content = self.original_bytes.decode(self.encoding, errors="replace")
        self.entries = []
        self._spans = []

        found = []
        self._load_dialogue_blocks(self.original_content, found)
        self._load_old_new(self.original_content, found)
        found.sort(key=lambda item: item[0])               # بترتيب ظهورها في الملف
        for start, end, quote, entry in found:
            entry["entry_span_idx"] = len(self._spans)
            self._spans.append((start, end, quote))
            self.entries.append(entry)
        return self.entries

    def save(self, file_path: str, entries: list, encoding: str = "utf-8"):
        if not self.original_bytes:
            return
        enc = encoding or self.encoding
        content = self.original_content
        replacements = []
        for e in entries:
            idx = e.get("entry_span_idx")
            if idx is None or idx >= len(self._spans):
                continue
            tr = str(e.get("translated", "") or "")
            # قارن بالقيمة المعروضة عند التحميل لا بالنص القديم: الفراغ قد
            # يكون تعديلاً مقصوداً، وnew == old يجب ألا يتغيّر في حفظ بلا تعديل.
            if tr == e.get("_initial_translated"):
                continue
            # حوار تُرك فارغاً ⇒ يبقى الأصل (سلسلة فارغة في كتلة حوار تعرض مربعاً فارغاً في اللعبة)
            if not tr and e.get("type") == "rpy_dialogue":
                tr = str(e.get("value", ""))
            start, end, quote = self._spans[idx]
            if start < 0:
                continue
            replacements.append((start, end, self._escape(tr, quote)))
        from file_handlers.filter_core import apply_spans     # تمريرة واحدة (لا نسخ للملف لكل سطر)
        content = apply_spans(content, replacements)
        # بلا errors="replace": حرف لا يحمله الترميز كان يُكتب «?» بصمت؛ الخطأ الصريح
        # يوقف الحفظ الآمن قبل استبدال الملف (والواجهة تحوّل إلى UTF-8 مسبقاً عند الحاجة).
        with open(file_path, "w", encoding=enc, newline="") as f:
            f.write(content)

    def get_file_info(self) -> dict:
        translated = sum(1 for e in self.entries if e.get("translated", "").strip())
        return {
            "format": "Ren'Py Translation (dialogue + old/new)",
            "encoding": self.encoding,
            "total_entries": len(self.entries),
            "translated": translated,
            "untranslated": len(self.entries) - translated,
            "file_size": os.path.getsize(self.file_path) if self.file_path else 0,
        }

    @staticmethod
    def get_supported_extensions() -> list:
        return RpyHandler.SUPPORTED_EXTENSIONS
