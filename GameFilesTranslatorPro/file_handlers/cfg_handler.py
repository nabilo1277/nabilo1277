#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج ملفات CFG - ملفات الإعدادات والترجمة
يدعم:
  - Valve Source Engine (Half-Life, CS, Portal, TF2)
  - Quake engine configs
  - Unreal Engine INI/CFG
  - كثير من ألعاب PC
البنية:
  "key"    "value"      ← Valve VDF/KeyValues
  key=value             ← INI-style
  key value             ← Space-separated
"""

from utils.errors import swallowed as _swallowed

import re
import os
from .base_handler import FileHandler


class CfgHandler(FileHandler):
    """معالج ملفات CFG لألعاب PC المختلفة."""

    NORMALIZE_CR_ONLY = True      # ملفات بنهايات CR وحدها تُحلَّل كـ LF ثم تُعاد

    SUPPORTED_EXTENSIONS = [".cfg", ".res", ".vdf"]

    # نمط Valve KeyValues: "key"   "value"
    VDF_PATTERN = re.compile(
        r'^(\s*)"((?:[^"\\]|\\.)*)"\s+"((?:[^"\\]|\\.)*)"',
        re.M
    )

    # رموز بنية VDF: رأس مقطع أو زوج ‎"k" "v"‎ أو قوس إغلاق ‎}‎.
    # صيغة Valve الحقيقية تضع القوس في سطر منفصل:
    #     "Tokens"
    #     {
    # لذلك الفاصل بين الاسم والقوس ‎\s*‎ (يعبر الأسطر) لا ‎[ \t]*‎.
    # يُستخدم لتتبع المقاطع المتداخلة فقط — لا علاقة له بمواضع الحفظ.
    _VDF_TOKEN = re.compile(
        r'^[ \t]*(?:"((?:[^"\\]|\\.)*)"\s*(?:"((?:[^"\\]|\\.)*)"|\{)|\})',
        re.M
    )

    # نمط INI: key=value
    INI_PATTERN = re.compile(
        r'^(\s*)(\w[\w\.\-]*)\s*=\s*(.+)',
        re.M
    )

    def __init__(self):
        super().__init__()
        self.line_ending = "\n"
        self.cfg_style   = "unknown"

    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        ext = os.path.splitext(file_path)[1].lower()
        return ext in cls.SUPPORTED_EXTENSIONS

    @classmethod
    def can_handle_vdf_txt(cls, file_path: str) -> bool:
        """يكشف ملفات لغة Valve/Source المحفوظة بامتداد .txt (غالباً UTF-16LE أو UTF-8)."""
        try:
            with open(file_path, "rb") as f:
                raw = f.read(16384)
            if not raw:
                return False
            if raw.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
                text = raw.decode("utf-32", errors="ignore")
            elif raw.startswith((b"\xff\xfe", b"\xfe\xff")):
                text = raw.decode("utf-16", errors="ignore")
            elif raw.startswith(b"\xef\xbb\xbf"):
                text = raw.decode("utf-8-sig", errors="ignore")
            else:
                text = raw.decode("utf-8", errors="ignore")
        except OSError:
            return False

        stripped = text.lstrip()
        if not stripped:
            return False
        # استبعد JSON فوراً
        if stripped.startswith("{") and re.search(r'"[^"]+"\s*:\s*', text):
            return False
        has_block = bool(re.search(
            r'^[ \t]*"[^"\r\n]{1,80}"[ \t]*(?:\r?\n[ \t]*)?\{',
            text, re.M,
        ))
        if not has_block:
            return False
        vdf_pairs = cls.VDF_PATTERN.findall(text)
        if len(vdf_pairs) >= 2:
            return True
        return len(vdf_pairs) == 1 and bool(re.search(r'"(?:lang|Tokens)"', text))

    def load(self, file_path: str) -> list:
        self.file_path = file_path
        self.encoding  = self.detect_encoding(file_path)
        self.load_raw(file_path)
        self.line_ending = "\r\n" if b"\r\n" in self.original_bytes else "\n"
        self.entries = []

        enc = self.encoding or "utf-8"
        try:
            self.original_content = self.original_bytes.decode(enc, errors="replace")
        except Exception:
            _swallowed()
            self.original_content = self.original_bytes.decode("latin-1", errors="replace")

        # كشف أسلوب الملف
        vdf_count = len(self.VDF_PATTERN.findall(self.original_content))
        ini_count = len(self.INI_PATTERN.findall(self.original_content))

        if vdf_count > ini_count:
            self.cfg_style = "vdf"
            self._load_vdf()
        else:
            self.cfg_style = "ini"
            self._load_ini()

        return self.entries

    def _vdf_section_marks(self, content):
        """
        يبني قائمة ‎[(offset, section_path)]‎ لتتبع المقاطع المتداخلة في VDF.

        الرؤوس ‎"name" {‎ تدفع في المكدس، وأقواس ‎}‎ تُخرج منه، وأزواج
        المفاتيح لا تغيّر العمق. المقطع النشط عند موضع ما هو آخر علامة
        موقعها ‎<=‎ ذلك الموضع.

        هذه الخريطة منفصلة تماماً عن ‎VDF_PATTERN‎ حتى لا تتأثر مواضع
        البايتات التي يعتمد عليها الحفظ.
        """
        marks, stack = [], []
        for m in self._VDF_TOKEN.finditer(content):
            if m.group(0).strip().startswith("}"):
                if stack:
                    stack.pop()
            elif m.group(2) is None:            # رأس مقطع: "name" {
                stack.append(m.group(1))
            else:                               # زوج key/value — لا يغيّر العمق
                continue
            marks.append((m.start(), "/".join(stack)))
        return marks

    @staticmethod
    def _section_at(marks, offset):
        """المقطع النشط عند ‎offset‎ عبر بحث ثنائي في العلامات."""
        lo, hi, best = 0, len(marks) - 1, ""
        while lo <= hi:
            mid = (lo + hi) // 2
            if marks[mid][0] <= offset:
                best = marks[mid][1]
                lo = mid + 1
            else:
                hi = mid - 1
        return best

    @staticmethod
    def _vdf_unescape(text: str) -> str:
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
    def _vdf_escape(text: str) -> str:
        return (str(text).replace("\\", "\\\\")
                .replace("\r", "\\r").replace("\n", "\\n")
                .replace("\t", "\\t").replace('"', '\\"'))

    def _load_vdf(self):
        """تحميل Valve VDF/KeyValues."""
        # تجميع المقاطع (sections) — كان ‎current_section‎ لا يُحدَّث أبداً
        # هنا، فتظهر كل مفاتيح VDF تحت «root» وتفقد سياقها في الواجهة.
        marks = self._vdf_section_marks(self.original_content)

        for m in self.VDF_PATTERN.finditer(self.original_content):
            key, value = m.group(2), m.group(3)
            value = self._vdf_unescape(value)
            if self._is_translatable(value):
                current_section = self._section_at(marks, m.start())
                full_key = f"{current_section}/{key}" if current_section else key
                self.entries.append({
                    "key":      full_key,
                    "value":    value,
                    "path":     current_section or "root",
                    "type":     "vdf_entry",
                    "position": m.start(),
                    "value_span": (m.start(3), m.end(3)),
                    "raw_key":  key,
                })

    def _load_ini(self):
        """تحميل INI-style."""
        current_section = ""
        idx = 0

        for line_idx, line in enumerate(self.original_content.splitlines()):
            stripped = line.strip()

            # section header
            sec_m = re.match(r'^\[([^\]]+)\]', stripped)
            if sec_m:
                current_section = sec_m.group(1)
                continue

            # تجاهل التعليقات
            if stripped.startswith(("#", ";", "//")):
                continue

            # key=value
            kv_m = re.match(r'^([\w\.\-\s]+?)\s*=\s*(.+)', stripped)
            if kv_m:
                key, value = kv_m.group(1).strip(), kv_m.group(2).strip()
                # تنظيف
                if value.startswith('"') and value.endswith('"'):
                    value = value[1:-1]
                if self._is_translatable(value):
                    full_key = f"{current_section}/{key}" if current_section else key
                    self.entries.append({
                        "key":      full_key,
                        "value":    value,
                        "path":     current_section or "root",
                        "type":     "ini_entry",
                        "line_idx": line_idx,
                        "raw_key":  key,
                    })
                    idx += 1

    @staticmethod
    def _is_translatable(text: str) -> bool:
        if not text or len(text) < 3:
            return False
        if re.match(r'^[\d\s\.\-\+#%,\|/\\]+$', text):
            return False
        if re.match(r'^(?:true|false|on|off|yes|no|null)$', text, re.I):
            return False
        # تجاهل paths وأوامر console
        if re.match(r'^[\w/\\.]+\.\w{2,4}$', text):  # filename
            return False
        return bool(re.search(r'[^\W\d_]', text))

    def save(self, file_path: str, entries: list, encoding: str = "utf-8"):
        """حفظ مع استهداف قيمة الـCFG فقط، وليس المفتاح الذي قد يحمل نفس النص."""
        enc = encoding or self.encoding or "utf-8"
        content = self.original_content
        spans = []
        used_value_starts = set()

        if self.cfg_style == "vdf":
            # group(3) هي قيمة الـVDF؛ لا تستخدم find() العام لأن النص قد
            # يظهر أولاً في المفتاح نفسه (مثال: "Exit" "Exit").
            for e in entries:
                original = str(e.get("value", ""))
                translated = str(e.get("translated", ""))
                if not translated or translated == original:
                    continue
                value_span = e.get("value_span")
                if (isinstance(value_span, (tuple, list)) and len(value_span) == 2
                        and 0 <= value_span[0] <= value_span[1] <= len(self.original_content)):
                    start, end = value_span
                    raw_value = self.original_content[start:end]
                    if (start not in used_value_starts
                            and self._vdf_unescape(raw_value) == original):
                        spans.append({
                            "start": start,
                            "end": end,
                            "new_text": self._vdf_escape(translated),
                        })
                        used_value_starts.add(start)
                        continue

                # توافق مع سجلات خارجية بلا spans، مع منع اختيار الموضع نفسه مرتين.
                for m in self.VDF_PATTERN.finditer(self.original_content):
                    if m.start(3) in used_value_starts:
                        continue
                    if self._vdf_unescape(m.group(3)) == original:
                        spans.append({
                            "start": m.start(3),
                            "end": m.end(3),
                            "new_text": self._vdf_escape(translated),
                        })
                        used_value_starts.add(m.start(3))
                        break
        elif self.cfg_style == "ini":
            for e in entries:
                original = str(e.get("value", ""))
                translated = str(e.get("translated", ""))
                if not translated or translated == original:
                    continue
                line_idx = e.get("line_idx")
                if line_idx is None:
                    continue
                lines = self.original_content.splitlines(keepends=True)
                if 0 <= line_idx < len(lines):
                    line = lines[line_idx]
                    m = re.match(r'^(\s*)([\w\.\-\s]+?)(\s*=\s*)(.*?)(\r?\n)?$', line)
                    if m:
                        raw = m.group(4)
                        quoted = raw.startswith('"') and raw.endswith('"')
                        value_start = m.start(4) + (1 if quoted else 0)
                        value_end = m.end(4) - (1 if quoted else 0)
                        actual = raw[1:-1] if quoted else raw
                        if actual == original:
                            spans.append({"start": sum(len(x) for x in lines[:line_idx]) + value_start,
                                          "end": sum(len(x) for x in lines[:line_idx]) + value_end,
                                          "new_text": translated})

        if spans and self.original_bytes:
            if self.save_by_spans(file_path, spans, enc):
                return True

        # Conservative fallback: replace quoted values, never bare keys first.
        content = self.original_content
        for entry in entries:
            orig = str(entry.get("value", ""))
            tr = str(entry.get("translated", ""))
            if not tr or tr == orig:
                continue
            if self.cfg_style == "vdf":
                pattern = re.compile(r'("(?:[^"\\]|\\.)*"\s+")' + re.escape(orig) + r'(")')
                content, count = pattern.subn(lambda m, _tr=tr: m.group(1) + _tr.replace('"', '\\"') + m.group(2), content, count=1)
            else:
                pattern = re.compile(r'(^\s*[^=\r\n]+?\s*=\s*"?)' + re.escape(orig) + r'("?\s*(?:\r?\n|$))', re.M)
                content, count = pattern.subn(lambda m, _tr=tr: m.group(1) + _tr + m.group(2), content, count=1)
        with open(file_path, "w", encoding=enc, errors="strict", newline="") as f:
            f.write(content)
        return True

    def get_file_info(self) -> dict:
        return {
            "format":        f"CFG ({self.cfg_style.upper()})",
            "encoding":      self.encoding,
            "total_entries": len(self.entries),
            "file_size":     os.path.getsize(self.file_path) if self.file_path else 0,
        }

    @staticmethod
    def get_supported_extensions() -> list:
        return CfgHandler.SUPPORTED_EXTENSIONS
