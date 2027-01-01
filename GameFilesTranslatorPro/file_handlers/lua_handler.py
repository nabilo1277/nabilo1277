#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج ملفات LUA - ترجمة سكريبتات الألعاب
يُستخدم في ألعاب كثيرة:
  - World of Warcraft addons
  - Garry's Mod
  - Roblox (Luau)
  - CryEngine
  - Corona SDK
  - LÖVE2D
  - وكثير غيرها
يستخرج النصوص من:
  - L["text"] أو L['text'] (localization tables)
  - GetLocale()/getString()
  - السلاسل النصية في المتغيرات
"""

import re
import os
from .base_handler import FileHandler


class LuaHandler(FileHandler):
    """معالج ملفات Lua لترجمة الألعاب."""

    SUPPORTED_EXTENSIONS = [".lua"]

    # أنماط الترجمة الشائعة في Lua
    PATTERNS = [
        # L["text"] = "translation"  أو  L["text"]
        re.compile(r'L\s*\[\s*"((?:[^"\\]|\\.)*)"\s*\]', re.M),
        re.compile(r"L\s*\[\s*'((?:[^'\\]|\\.)*)'\s*\]", re.M),
        # LOCALE["key"] = "value"
        re.compile(r'(?:LOCALE|Locale|locale)\s*\[\s*"((?:[^"\\]|\\.)*)"\s*\]\s*=\s*"((?:[^"\\]|\\.)*)"', re.M),
        # locale:AddMessage("text")
        re.compile(r'(?:AddMessage|SetText|SetTitle|SetLabel)\s*\(\s*"((?:[^"\\]|\\.)+)"', re.M),
        # نمط متغير نصي: VAR = "text"
        re.compile(r'^\s*(?:local\s+)?(\w+)\s*=\s*"((?:[^"\\]|\\.)*)"\s*$', re.M),
        # نمط WoW addons: ZL["key"] = "value"
        re.compile(r'(\w+)\s*\[\s*"((?:[^"\\]|\\.)*)"\s*\]\s*=\s*"((?:[^"\\]|\\.)*)"', re.M),
    ]

    def __init__(self):
        super().__init__()
        self.line_ending = "\n"
        self.detected_style = "generic"

    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        ext = os.path.splitext(file_path)[1].lower()
        return ext == ".lua"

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

        # كشف أسلوب الملف
        if 'L["' in self.original_content or "L['" in self.original_content:
            self.detected_style = "wow_locale"
        elif "LOCALE[" in self.original_content:
            self.detected_style = "locale_table"
        else:
            self.detected_style = "generic"

        self._extract_strings()
        return self.entries

    # ── ماسح Lua: يعرف التعليقات وحدود النصوص، فلا يلتقط نصاً من تعليق ولا يقطع نصاً ──
    _LONG_OPEN = re.compile(r"\[(=*)\[")
    _LHS_RE = re.compile(
        r"(?P<lhs>(?:[A-Za-z_]\w*)(?:\s*\.\s*[A-Za-z_]\w*|\s*\[\s*(?:\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|\d+)\s*\])*"
        r"|\[\s*(?:\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|\d+)\s*\])\s*$")

    def _scan_strings(self):
        """[(start, end, quote, kind, eq_pos)] لمحتوى كل نص حرفي خارج التعليقات.

        kind يُحسب أثناء المسح الأمامي (فالأقواس داخل النصوص لا تُحسب):
        "assign" بعد ‎=‎ (متغير، حقل جدول، ‎L["k"] = …‎) · "item" بعد ‎{‎ أو ‎,‎ داخل ‎{ }‎
        · None لما عدا ذلك (وسيط دالة، مقارنة ‎==‎، مفتاح ‎["k"]‎، ربط ‎..‎)."""
        t = self.original_content
        n = len(t)
        out = []
        stack = []                 # الأقواس المفتوحة
        prev, prev_pos = "", -1    # آخر رمز غير فراغ خارج النصوص والتعليقات

        def kind_now():
            if prev == "=":
                if prev_pos > 0 and t[prev_pos - 1] in "=~<>":
                    return None
                return "assign"
            if prev in ("{", ",", ";") and stack and stack[-1] == "{":
                return "item"
            return None

        i = 0
        while i < n:
            c = t[i]
            if c == "-" and t.startswith("--", i):
                m = self._LONG_OPEN.match(t, i + 2)
                if m:                                    # --[[ تعليق طويل ]]
                    end = t.find("]" + m.group(1) + "]", m.end())
                    i = n if end < 0 else end + len(m.group(1)) + 2
                else:
                    m2 = re.compile(r"[\r\n]").search(t, i)
                    i = m2.start() if m2 else n
                continue
            if c in "\"'":
                j = i + 1
                while j < n and t[j] != c and t[j] not in "\r\n":
                    j += 2 if t[j] == "\\" else 1
                if j < n and t[j] == c:
                    out.append((i + 1, j, c, kind_now(), prev_pos))
                prev, prev_pos = "s", i
                i = j + 1
                continue
            if c == "[":
                m = self._LONG_OPEN.match(t, i)
                if m:                                    # [[ نص طويل ]] / [==[ … ]==]
                    close = "]" + m.group(1) + "]"
                    end = t.find(close, m.end())
                    if end < 0:
                        break
                    start = m.end()
                    if t.startswith("\r\n", start):      # Lua تتخطى أول سطر جديد
                        start += 2
                    elif t[start:start + 1] == "\n":
                        start += 1
                    out.append((start, end, "[" + m.group(1) + "[", kind_now(), prev_pos))
                    prev, prev_pos = "s", i
                    i = end + len(close)
                    continue
            if c in "([{":
                stack.append(c)
            elif c in ")]}" and stack:
                stack.pop()
            if not c.isspace():
                prev, prev_pos = c, i
            i += 1
        return out

    def _lhs_key(self, eq_pos):
        t = self.original_content
        line_start = t.rfind("\n", 0, eq_pos) + 1
        m = self._LHS_RE.search(t[max(line_start, eq_pos - 300):eq_pos])
        return re.sub(r"\s+", "", m.group("lhs")) if m else ""

    def _extract_strings(self):
        """استخراج النصوص: كل قيمة مُسنَدة ‎=‎ بأي علامة تنصيص، وحقول الجداول، وعناصر القوائم.

        المفاتيح ‎L["KEY"]‎ مراجع تقرؤها اللعبة فلا تُعرض. كل موضع سجل مستقل."""
        t = self.original_content
        item_no = 0
        from .code_detect import should_skip
        for start, end, quote, kind, eq_pos in self._scan_strings():
            if not kind:
                continue
            key = self._lhs_key(eq_pos) if kind == "assign" else ""
            raw = t[start:end]
            value = raw if quote.startswith("[") else self._unescape(raw)
            if not value or not self._is_translatable(value):
                continue
            after = end + (len(quote) if quote.startswith("[") else 1)
            nxt = t[after:after + 40].lstrip()
            if kind == "item":
                if nxt[:1] not in (",", "}", ";") and not nxt.startswith("--"):
                    continue
                key = "[{}]".format(item_no)
                item_no += 1
            else:
                bare = re.match(r"^[A-Za-z_]\w*$", key or "")
                # ثابت تقني على شكل MAX_NAME = "…" (كما في الإصدارات السابقة)
                if bare and key.upper() == key and "_" in key:
                    continue
                if not key:
                    key = "line_{}".format(self._line_of(start))
            if quote.startswith("["):
                etype = "lua_long_string"
            elif key.startswith(("L[", "L.")):
                etype = "lua_locale_assign"
            elif kind == "item":
                etype = "lua_list_item"
            else:
                etype = "lua_var_string" if quote == '"' else "lua_var_string_sq"
            entry = {
                "key":      key,
                "value":    value,
                "path":     f"line_{self._line_of(start)}",
                "type":     etype,
                "position": start,
                "value_span": (start, end),
                "quote":    quote,
            }
            leaf = re.sub(r"""^.*[.\[]|["'\]]""", "", key)
            if ((kind == "item" and not re.search(r"\s", value.strip()) and value.isascii())
                    or should_skip(leaf, value)):
                # {"player", "enemy"} أو icon = "ui/sword.png": معرّف/مسار؛ يظهر ولا يُترجم آلياً
                entry["translated"] = value
                entry["status"] = "⏭️"
                entry["auto_skip"] = True
            self.entries.append(entry)

    @staticmethod
    def _lua_escape(text: str, quote: str = '"') -> str:
        """Escape reversibly, including literal backslashes before n/t/quotes."""
        return (str(text).replace("\\", "\\\\")
                .replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t")
                .replace(quote, "\\" + quote))

    @staticmethod
    def _unescape(s: str) -> str:
        out = []
        i = 0
        mapping = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "'": "'", "\\": "\\"}
        while i < len(s):
            if s[i] == "\\" and i + 1 < len(s):
                nxt = s[i + 1]
                out.append(mapping.get(nxt, "\\" + nxt))
                i += 2
            else:
                out.append(s[i])
                i += 1
        return "".join(out)

    @staticmethod
    def _is_translatable(text: str) -> bool:
        if not text or len(text.strip()) < 2:
            return False
        if re.match(r'^[\d\s\.\-\+#%,\|]+$', text):
            return False
        if re.match(r'^[A-Z_0-9]+$', text):  # CONSTANT
            return False
        return bool(re.search(r'[^\W\d_]', text))

    def _line_of(self, pos: int) -> int:
        return self.original_content[:pos].count("\n") + 1

    def save(self, file_path: str, entries: list, encoding: str = "utf-8"):
        """حفظ النص المترجم في قيمة Lua RHS، وليس في المفتاح."""
        enc = encoding or self.encoding or "utf-8"
        spans = []
        used_value_starts = set()
        content = self.original_content

        for e in entries:
            original = str(e.get("value", ""))
            translated = str(e.get("translated", ""))
            if not translated or translated == original:
                continue

            value_span = e.get("value_span")
            if (isinstance(value_span, (tuple, list)) and len(value_span) == 2
                    and 0 <= value_span[0] <= value_span[1] <= len(content)):
                start, end = value_span
                quote = e.get("quote") or '"'
                if quote.startswith("["):
                    # [[نص طويل]]: يُكتب خاماً بلا escapes؛ إن حوت الترجمة علامة الإغلاق
                    # نفسها رُفع مستوى الأقواس ([=[ … ]=]) حتى لا ينقطع النص.
                    if start in used_value_starts or content[start:end] != original:
                        continue
                    level = quote[1:-1]
                    new_level = level
                    while "]" + new_level + "]" in translated or translated.endswith("]"):
                        new_level += "="
                        if len(new_level) > 8:
                            break
                    if new_level == level:
                        spans.append({"start": start, "end": end, "new_text": translated})
                    else:
                        o_start = content.rfind(quote, 0, start + 1)
                        spans.append({
                            "start": o_start, "end": end + len(quote),
                            "new_text": "[" + new_level + "[" + content[o_start + len(quote):start]
                                        + translated + "]" + new_level + "]"})
                    used_value_starts.add(start)
                    continue
                if start not in used_value_starts and self._unescape(content[start:end]) == original:
                    spans.append({
                        "start": start,
                        "end": end,
                        "new_text": self._lua_escape(translated, quote),
                    })
                    used_value_starts.add(start)
                    continue

            escaped = re.escape(original)
            # WoW / table style: L["key"] = "value"
            pattern = re.compile(r'(?:\]\s*=\s*|=\s*)"' + escaped + r'"')
            for m in pattern.finditer(content):
                quote_start = m.end() - len(original) - 1
                if quote_start in used_value_starts:
                    continue
                spans.append({"start": quote_start, "end": quote_start + len(original),
                              "new_text": self._lua_escape(translated, '"')})
                used_value_starts.add(quote_start)
                break
            else:
                # Single-quoted RHS fallback.
                pattern = re.compile(r'(?:\]\s*=\s*|=\s*)\'' + escaped + r"\'")
                for m in pattern.finditer(content):
                    quote_start = m.end() - len(original) - 1
                    if quote_start in used_value_starts:
                        continue
                    spans.append({"start": quote_start, "end": quote_start + len(original),
                                  "new_text": self._lua_escape(translated, "'")})
                    used_value_starts.add(quote_start)
                    break

        if spans and self.original_bytes:
            if self.save_by_spans(file_path, spans, enc):
                return True

        # Fallback remains conservative: replace only a RHS assignment value.
        for e in entries:
            orig = str(e.get("value", "")); tr = str(e.get("translated", ""))
            if not tr or tr == orig:
                continue
            pattern = re.compile(r'((?:\]\s*=\s*|=\s*)")' + re.escape(orig) + r'(")')
            content = pattern.sub(lambda m, _tr=tr: m.group(1) + self._lua_escape(_tr, '"') + m.group(2), content, count=1)
        with open(file_path, "w", encoding=enc, errors="strict", newline="") as f:
            f.write(content)
        return True

    def get_file_info(self) -> dict:
        return {
            "format":        f"Lua ({self.detected_style})",
            "encoding":      self.encoding,
            "total_entries": len(self.entries),
            "file_size":     os.path.getsize(self.file_path) if self.file_path else 0,
        }

    @staticmethod
    def get_supported_extensions() -> list:
        return LuaHandler.SUPPORTED_EXTENSIONS
