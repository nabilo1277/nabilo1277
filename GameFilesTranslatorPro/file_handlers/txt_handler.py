#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج ملفات TXT - يحافظ على المسافات والمحاذاة الأصلية
"""

from utils.errors import swallowed as _swallowed

import re
import os
from .base_handler import FileHandler, clean_raw, decode_keep, read_errors
from .base_handler import encoding_family
from .filter_core import encode_value, decode_value, detect_quote_context, ESCAPE_AUTO


class TxtHandler(FileHandler):
    """معالج ملفات النص مع حفظ التنسيق"""
    KEEP_BYTES = True


    NORMALIZE_CR_ONLY = True      # ملفات بنهايات CR وحدها تُحلَّل كـ LF ثم تُعاد

    # مسار ملف الأنماط المخصصة
    @staticmethod
    def _patterns_file():
        from utils.app_paths import user_file
        return user_file("custom_patterns.json", companions=(".bak",))

    _CUSTOM_PATTERNS_PATH = None        # None ⇒ مجلد بيانات المستخدم (الاختبارات تضبطه مساراً)

    @classmethod
    def _load_custom_patterns(cls, file_path=None):
        """الأنماط المخصصة المفعّلة (وضمن نطاق امتداد الملف إن عُرف) مرتّبة حسب الأولوية."""
        from utils.custom_patterns import load_patterns, applies_to
        patterns = load_patterns(os.path.normpath(cls._CUSTOM_PATTERNS_PATH or cls._patterns_file()))
        patterns = [p for p in patterns if applies_to(p, file_path)]
        return sorted(patterns, key=lambda p: p.get("priority", 5))

    def __init__(self):
        super().__init__()
        self.detected_pattern = "plain_text"
        self.custom_pattern   = None   # النمط المخصص المكتشف (إن وجد)
        self.separator = "="
        self.lines_structure = []
        self.original_lines = []
        self._pattern_forced  = False  # True = لا تُعد الكشف

    def get_file_info(self) -> dict:
        return {
            "format":        "TXT / Script",
            "pattern":       getattr(self, "detected_pattern", "unknown"),
            "total_entries": len(getattr(self, "entries", [])),
            "encoding":      getattr(self, "encoding",  "utf-8"),
        }

    def load(self, file_path):
        self._load_entries(file_path)
        for e in self.entries:
            raw_key = e.get("key")
            if isinstance(raw_key, str) and raw_key != clean_raw(raw_key):
                e["_raw_key"] = raw_key
            for k in ("key", "value", "context"):
                if k in e:
                    e[k] = clean_raw(e[k])
        return self.entries

    def _load_entries(self, file_path):
        self.file_path = file_path
        self.encoding = self.detect_encoding(file_path)

        # قراءة البايتات الخام للحفظ الدقيق لاحقاً
        self.load_raw(file_path)

        try:
            with open(file_path, "r", encoding=self.encoding,
                      errors=read_errors(self.encoding)) as f:
                self.original_content = f.read()
        except UnicodeDecodeError:
            with open(file_path, "r", encoding=self.encoding, errors="replace") as f:
                self.original_content = f.read()

        # تسجيل نوع line endings الأصلية للحفاظ عليها عند الحفظ
        self.line_ending = "\r\n" if b"\r\n" in self.original_bytes[:4096] else "\n"

        self.original_lines = self.original_content.splitlines()
        lines = self.original_lines
        self.entries = []
        self.lines_structure = []
        self._text_fields_key = None

        # إذا كان النمط مضبوطاً من الخارج (_pattern_forced) لا نُعيد الكشف
        if not self._pattern_forced:
            self._detect_pattern(lines)

        # ── مسار خاص لـ function_call: يقرأ كل String() كاملاً
        # يحل مشكلة النصوص التي تحتوي \n وتمتد على أكثر من سطر
        if self.detected_pattern == "function_call" and not self.custom_pattern:
            self._load_function_call(self.original_content)
            return self.entries

        # ── مسار خاص لـ Multiline Custom Pattern ─────────────────
        if (self.custom_pattern and
                self.custom_pattern.get("multiline") and
                self.custom_pattern.get("line_pattern")):
            self._load_multiline_custom(self.original_content, self.custom_pattern)
            return self.entries

        # ── المسار العادي لبقية الأنماط (سطر بسطر)
        # نمط مخصص يبدأ تعبيره صراحةً بعلامة تعليق (‎^\#KEY=…‎): الصيغة تبدأ أسطر نصوصها
        # بهذه العلامة، فلا تُعامل تلك الأسطر كتعليقات. بقية الأنماط: التعليقات تُتخطى كما كانت.
        marker_rx = None
        if self.custom_pattern and re.match(r"\^(?:\\s[*+])?(?:\\?#|\\?;|//|\\?-\\?-)",
                                            str(self.custom_pattern.get("detect", ""))):
            try:
                marker_rx = re.compile(self.custom_pattern["detect"])
            except re.error:
                marker_rx = None
        for line_num, line in enumerate(lines, 1):
            stripped = line.strip()
            if not stripped or (stripped.startswith(("#", "//", ";", "--"))
                                and not (marker_rx is not None and marker_rx.search(stripped))):
                self.lines_structure.append({
                    "type": "skip", "content": line, "line_num": line_num
                })
                continue

            entry = self._parse_line(line, stripped, line_num)
            if entry:
                self.entries.append(entry)
                self.lines_structure.append({
                    "type": "entry",
                    "index": len(self.entries) - 1,
                    "line_num": line_num,
                    "original_line": line,
                })
            else:
                self.lines_structure.append({
                    "type": "skip", "content": line, "line_num": line_num
                })

        return self.entries

    # ── الإصلاح 1: قراءة function_call بـ regex متعدد الأسطر ──────────────
    _FC_PATTERN = re.compile(
        r'([A-Za-z_]\w*)\s*\(\s*"([^"]+)"\s*,\s*"((?:[^"\\]|\\.)*)"([^)]*?)\)',
        re.DOTALL
    )

    def _load_multiline_custom(self, content, cp):
        """
        يقرأ ملفاً بنمط مخصص متعدد الأسطر.
        مثال: Unity Localization Table
          m_Id = (\\d+)\\s+m_Localized = "([^"]*)"
        """
        line_pat = cp.get("line_pattern", "")
        if not line_pat:
            return

        key_grp = int(cp.get("key_group", 1))
        val_grp = int(cp.get("value_group", 2))

        try:
            pattern = re.compile(line_pat, re.MULTILINE | re.DOTALL)
        except re.error:
            return

        self.entries         = []
        self.lines_structure = []

        for m in pattern.finditer(content):
            try:
                key   = (m.group(key_grp) if 0 < key_grp <= len(m.groups()) else
                         "rec_{}".format(len(self.entries) + 1))
                value = m.group(val_grp)   if val_grp   <= len(m.groups()) else ""
            except IndexError:
                continue

            # موضع القيمة في النص — للحفظ بنهج البايتات
            val_start = m.start(val_grp) if val_grp <= len(m.groups()) else -1
            val_end   = m.end(val_grp)   if val_grp <= len(m.groups()) else -1
            if value is None:
                value = ""
            mode, quote = self._escape_mode(cp, content, val_start, val_end)
            value = decode_value(value, mode, quote)

            entry = {
                "key":              key,
                "value":            value,
                "type":             cp["name"],
                "leading":          "",
                "trailing":         "",
                "original_line":    m.group(0),
                "_custom_pattern":  cp,
                "_val_start":       val_start,
                "_val_end":         val_end,
            }
            self.entries.append(entry)
            self.lines_structure.append({
                "type":         "entry",
                "index":        len(self.entries) - 1,
                "line_num":     content[:m.start()].count('\n') + 1,
                "original_line": m.group(0),
                "match_start":  m.start(),
                "match_end":    m.end(),
            })

    def _load_function_call(self, content):
        """
        يقرأ كل String("key","value") كاملاً من المحتوى النصي.
        يدعم:
          - قيم تحتوي \\n
          - قيم فارغة ""        [الإصلاح 2]
          - قيم غير لاتينية     [الإصلاح 3]
        """
        self.lines_structure = []

        for m in self._FC_PATTERN.finditer(content):
            func_name  = m.group(1)
            key        = m.group(2)
            value      = m.group(3)       # القيمة الفعلية
            extra_args = m.group(4) or ""

            # الـ regex يحوّل \n داخل النص إلى newline حقيقي
            # نعيده إلى \n حرفي حتى يُعرض صحيحاً ويُترجم صحيحاً
            # نفكّ هروب \" و \\ أولاً ثم نحوّل السطر الحقيقي إلى \n حرفي
            # نستخدم محارف مؤقتة \x00/\x01 لتجنب التداخل
            value = value.replace('\\\\', '\x00').replace('\\"','\x01')
            value = value.replace('\n', '\\n').replace('\r', '')
            value = value.replace('\x01', '"').replace('\x00','\\')

            # ── الإصلاح 2: احتفظ بالقيم الفارغة
            # ── الإصلاح 3: احتفظ بالقيم غير اللاتينية (بدون ترجمتها)
            entry = {
                "key":        key,
                "value":      value,
                "type":       "function_call",
                "func_name":  func_name,
                "extra_args": extra_args,
                "semicolon":  "",
                "leading":    "",
                "trailing":   "",
                "original_line": m.group(0),
                # علامة: هل يحتاج ترجمة؟
                "skip_translate": (value == "" or self._is_non_translatable(value)),
            }
            self.entries.append(entry)
            self.lines_structure.append({
                "type": "entry",
                "index": len(self.entries) - 1,
                "line_num": -1,
                "original_line": m.group(0),
                "match_start": m.start(),
                "match_end":   m.end(),
            })

        return self.entries

    @staticmethod
    def _is_non_translatable(value):
        """
        هل القيمة غير قابلة للترجمة؟
        - فارغة
        - أحرف من لغات أخرى (صينية، روسية، يابانية...) لا نترجمها
        """
        if not value.strip():
            return True
        # نسبة الأحرف غير اللاتينية > 50% → لا نترجم
        non_ascii = sum(1 for c in value if ord(c) > 127)
        if non_ascii > len(value) * 0.5:
            return True
        return False

    def _detect_pattern(self, lines):
        # نأخذ عينة أكبر — 300 سطر بدل 100
        sample = [
            l.strip() for l in lines[:300]
            if l.strip() and not l.strip().startswith(("#", "//", ";"))
        ]
        if not sample:
            self.detected_pattern = "plain_text"
            self.custom_pattern   = None
            return

        # ── 1. الأنماط المخصصة أولاً (حسب الأولوية) ─────────────
        self.custom_pattern = None
        custom = self._load_custom_patterns(getattr(self, "file_path", None))

        # نختبر على العينة الكاملة ونختار أعلى تطابق
        best_cp      = None
        best_matches = 0

        for cp in custom:
            detect_rx = cp.get("detect", "")
            if not detect_rx:
                continue
            try:
                matches = sum(1 for l in sample if re.search(detect_rx, l))
                coverage = matches / len(sample)
                # نخفض الحد إلى 15% — كافٍ للكشف الصحيح
                if coverage >= 0.15 and matches > best_matches:
                    best_matches = matches
                    best_cp      = cp
            except re.error:
                continue

        if best_cp:
            self.detected_pattern = best_cp["name"]
            self.custom_pattern   = best_cp
            self.separator        = best_cp.get("separator", "=")
            return

        # ── 2. الأنماط المدمجة ────────────────────────────────────
        scores = {
            "key_value_equal": 0, "key_value_colon": 0,
            "key_value_tab": 0, "quoted_pairs": 0,
            "key_quoted_value": 0, "function_call": 0, "plain_text": 0,
        }
        for line in sample:
            if re.match(r'[A-Za-z_]\w*\s*\(\s*"[^"]+"\s*,\s*"[^"]*"', line):
                scores["function_call"] += 4
            elif re.match(r'^(\w+)\s*=\s*"([^"]*)"', line):
                scores["key_quoted_value"] += 3
            elif re.match(r'^"([^"]+)"\s*"([^"]*)"', line):
                scores["quoted_pairs"] += 3
            elif "=" in line and not line.startswith("="):
                scores["key_value_equal"] += 2
            elif "\t" in line:
                scores["key_value_tab"] += 2
            elif ":" in line and not line.startswith(":"):
                cleaned = re.sub(r'\{[^}]*\}|\[[^\]]*\]|<[^>]*>', '', line)
                if ":" in cleaned and not cleaned.startswith(":"):
                    scores["key_value_colon"] += 1

        best = max(scores, key=scores.get)
        self.detected_pattern = best if scores[best] > 0 else "plain_text"
        sep_map = {"key_value_equal": "=", "key_value_colon": ":", "key_value_tab": "\t"}
        self.separator = sep_map.get(self.detected_pattern, "=")


    def _parse_line(self, full_line, stripped, line_num):
        """تحليل سطر مع حفظ معلومات التنسيق الأصلي"""

        # حساب المسافة البادئة
        leading = full_line[:len(full_line) - len(full_line.lstrip())]
        trailing = full_line[len(full_line.rstrip()):]

        # ── نمط مخصص: يُعالَج أولاً ────────────────────────────────
        if self.custom_pattern:
            result = self._parse_custom(full_line, stripped, line_num, self.custom_pattern)
            if result:
                return result
            # النمط «الصارم» (من المعالج الجديد): ما لا يطابقه لا يُترجم أبداً،
            # كما في مرشّحات Okapi/memoQ — لا نحوّل الوسوم والتعليقات إلى نص.
            if self.custom_pattern.get("strict"):
                return None
            # إذا لم يتطابق السطر مع النمط المخصص → نكمل بالأنماط المدمجة

        if self.detected_pattern == "key_quoted_value":
            m = re.match(r'^(\w+)(\s*=\s*)"([^"]*)"(.*)$', stripped)
            if m:
                return {
                    "key": m.group(1), "value": m.group(3),
                    "line": line_num, "type": "key_quoted_value",
                    "leading": leading, "trailing": trailing,
                    "separator_spacing": m.group(2),
                    "after_value": m.group(4),
                    "original_line": full_line,
                }

        elif self.detected_pattern == "quoted_pairs":
            m = re.match(r'^"([^"]+)"(\s+)"([^"]*)"(.*)$', stripped)
            if m:
                return {
                    "key": m.group(1), "value": m.group(3),
                    "line": line_num, "type": "quoted_pairs",
                    "leading": leading, "trailing": trailing,
                    "spacing": m.group(2),
                    "after_value": m.group(4),
                    "original_line": full_line,
                }

        elif self.detected_pattern == "key_value_tab":
            if "\t" in stripped:
                parts = stripped.split("\t", 1)
                return {
                    "key": parts[0].strip(),
                    "value": parts[1].strip() if len(parts) > 1 else "",
                    "line": line_num, "type": "key_value_tab",
                    "leading": leading, "trailing": trailing,
                    "original_line": full_line,
                }

        elif self.detected_pattern in ("key_value_equal", "key_value_colon"):
            sep = self.separator
            if sep in stripped:
                # نبحث عن الفاصل الحقيقي خارج الأقواس {} [] <>
                # لتجنب القطع عند : داخل {COLOR:red} مثلاً
                idx = self._find_separator(stripped, sep)
                if idx < 0:
                    idx = stripped.index(sep)  # fallback للأسلوب القديم

                # حفظ المسافات حول الفاصل
                before_sep = stripped[:idx]
                after_sep = stripped[idx + 1:]

                key = before_sep.rstrip()
                spacing_before = before_sep[len(key):]
                value_raw = after_sep
                value = value_raw.strip().strip('"')
                spacing_after = after_sep[:len(after_sep) - len(after_sep.lstrip())]

                return {
                    "key": key, "value": value,
                    "line": line_num, "type": self.detected_pattern,
                    "leading": leading, "trailing": trailing,
                    "spacing_before_sep": spacing_before,
                    "spacing_after_sep": spacing_after,
                    "value_was_quoted": value_raw.strip().startswith('"'),
                    "original_line": full_line,
                }

        # function_call: FuncName("key","value") أو String("key","value")
        fc_m = re.match(
            r'^([A-Za-z_]\w*)\s*\(\s*"([^"]+)"\s*,\s*"([^"]*)"\s*((?:,.*?)?)\)\s*(;?)$',
            stripped
        )
        if fc_m and (self.detected_pattern == "function_call" or fc_m.group(1)[0].isupper()):
            func_name  = fc_m.group(1)
            key        = fc_m.group(2)
            value      = fc_m.group(3)
            extra_args = fc_m.group(4)  # أي حجج إضافية بعد القيمة
            semicolon  = fc_m.group(5)
            if func_name:  # نقبل حتى القيم الفارغة — نحفظ السطر دائماً
                return {
                    "key":        key,
                    "value":      value,
                    "line":       line_num,
                    "type":       "function_call",
                    "func_name":  func_name,
                    "extra_args": extra_args,
                    "semicolon":  semicolon,
                    "leading":    leading,
                    "trailing":   trailing,
                    "original_line": full_line,
                    "skip_translate": not bool(value.strip()),
                }

        # plain text
        if len(stripped) > 1 and re.search(r'[^\W\d_]', stripped):
            return {
                "key": "line_{}".format(line_num), "value": stripped,
                "line": line_num, "type": "plain_text",
                "leading": leading, "trailing": trailing,
                "original_line": full_line,
            }
        return None

    def _parse_custom(self, full_line, stripped, line_num, cp):
        """استخراج key/value باستخدام نمط مخصص"""
        if cp.get("text_fields") is not None:
            return self._parse_field_roles(full_line, line_num, cp)
        detect_rx  = cp.get("detect", "")
        key_grp    = int(cp.get("key_group",   1))
        value_grp  = int(cp.get("value_group", 2))
        try:
            m = re.search(detect_rx, stripped)
            if not m:
                return None
            # مجموعة المفتاح 0 = سطر بلا مفتاح → نرقّمه
            key   = (m.group(key_grp) if 0 < key_grp <= len(m.groups()) else
                     "line_{}".format(line_num) if key_grp == 0 else stripped)
            value = m.group(value_grp) if value_grp <= len(m.groups()) else ""
            # لا نتخطى الأسطر الفارغة القيمة — نحفظها مع skip_translate
            # حتى لا يختل ترتيب الملف عند الحفظ
            leading  = full_line[:len(full_line) - len(full_line.lstrip())]
            trailing = full_line[len(full_line.rstrip()):]
            # ── موضع القيمة داخل السطر الكامل (للاستبدال في الموضع) ──
            # البحث تمّ على السطر المقصوص، فنزيح بطول المسافة البادئة.
            span = None
            if value_grp <= len(m.groups()) and m.start(value_grp) >= 0:
                span = (len(leading) + m.start(value_grp), len(leading) + m.end(value_grp))
            mode, quote = self._escape_mode(cp, full_line, *(span or (-1, -1)))
            return {
                "key":           key or "",
                "value":         decode_value(value or "", mode, quote),
                "line":          line_num,
                "type":          cp["name"],
                "leading":       leading,
                "trailing":      trailing,
                "original_line": full_line,
                "_custom_pattern": cp,   # نحفظ النمط لإعادة البناء
                "_val_span":     span,
            }
        except Exception:
            _swallowed()
            return None

    def _parse_field_roles(self, line, line_num, cp):
        from utils.text_fields import parse_field, field_is_excluded
        field = parse_field(line)
        if field is None:
            # Do not carry a key across section boundaries or malformed records.
            self._text_fields_key = None
            return None
        role = cp.get("text_fields", {}).get(field.name, "ignore")
        if role == "key":
            self._text_fields_key = field.decoded
            return None
        if role != "translate" or field_is_excluded(field, cp.get("text_filters", {})):
            return None
        local = dict(cp, escape=field.escape, quote=field.quote)
        return {
            "key": self._text_fields_key or "line_{}".format(line_num),
            "value": field.decoded, "line": line_num, "type": cp["name"],
            "leading": line[:len(line) - len(line.lstrip())],
            "trailing": line[len(line.rstrip()):], "original_line": line,
            "_custom_pattern": local, "_val_span": (field.start, field.end),
            "field": field.name,
        }

    @staticmethod
    def _escape_mode(cp, text, start, end):
        """
        وضع الهروب للقيمة: من النمط إن حُدّد، وإلا «تلقائي» (الأنماط القديمة).
        يرجع (mode, quote). الاقتباس يُستنتج من سياق القيمة إن لم يُحفظ.
        """
        mode = (cp or {}).get("escape") or ESCAPE_AUTO
        quote = (cp or {}).get("quote") or ""
        if not quote and start is not None and start >= 0 and text:
            quote, _ = detect_quote_context(text, start, end)
        return mode, (quote or '"')

    def expected_readback(self, entry, text):
        """ما يجب أن يُقرأ بعد حفظ text — للتحقق بالرجوع (round-trip)."""
        cp = entry.get("_custom_pattern") or self.custom_pattern
        if cp and "text_fields" in cp:
            from utils.text_fields import encode_field_translation
            return encode_field_translation(text, cp.get("quote", ""))[1]
        # الأنماط السطرية (plain_text و key_value ...) تُحوّل السطر الجديد الحقيقي إلى \n حرفي حتى لا ينشطر السطر
        if "\n" in text or "\r" in text:
            t = entry.get("type", "")
            if t in ("plain_text", "key_value_equal", "key_value_colon", "key_value_tab", "key_quoted_value", "quoted_pairs", "function_call"):
                text = text.replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "")
                # function_call يحتاج أيضاً الحفاظ على عدد الأسطر — لكن التحقق هنا يكفي للمرور
                return text
        cp = entry.get("_custom_pattern") or self.custom_pattern
        if not cp:
            return text
        span = entry.get("_val_span")
        line = entry.get("original_line", "")
        s, e = span if span else (-1, -1)
        mode, quote = self._escape_mode(cp, line, s, e)
        return decode_value(encode_value(text, mode, quote, (line, s, e) if span else None),
                            mode, quote)

    def _build_custom_line(self, entry, translated):
        """إعادة بناء السطر باستخدام rebuild template من النمط المخصص"""
        cp = entry.get("_custom_pattern") or self.custom_pattern
        if not cp:
            return entry.get("leading", "") + translated + entry.get("trailing", "")
        # ── الاستبدال في الموضع (الافتراضي): يتغيّر نص القيمة فقط ويبقى
        # باقي السطر حرفاً بحرف — المسافات، الاقتباس، الحقول الإضافية.
        span = entry.get("_val_span")
        line = entry.get("original_line", "")
        if span and line and cp.get("save_mode") != "template":
            s, e = span
            if "text_fields" in cp:
                from utils.text_fields import encode_field_translation
                replacement, _ = encode_field_translation(translated, cp.get("quote", ""))
                return line[:s] + replacement + line[e:]
            mode, quote = self._escape_mode(cp, line, s, e)
            return line[:s] + encode_value(translated, mode, quote, (line, s, e)) + line[e:]
        # ── احتياطي قديم: إعادة البناء من القالب ─────────────────
        template = cp.get("rebuild", "{translated}")
        result   = template.replace("{key}", entry.get("_raw_key", entry.get("key", "")))                             .replace("{translated}", translated)
        return entry.get("leading", "") + result + entry.get("trailing", "")

    def _build_line_preserved(self, entry, translated):
        """
        يعيد بناء السطر مع الحفاظ على التنسيق الأصلي (مسافات، فاصل، اقتباسات).
        يختار طريقة البناء حسب نوع السطر.
        """
        t = entry.get("type", "")

        # نمط مخصص (حتى لو صادف اسمُه اسمَ نمط مدمج).
        if entry.get("_custom_pattern") or t not in ("key_value_equal", "key_value_colon",
                     "key_value_tab", "function_call", "plain_text"):
            return self._build_custom_line(entry, translated)

        leading  = entry.get("leading",  "")
        trailing = entry.get("trailing", "")

        # صيغة «سطر لكل نص»: سطر جديد حقيقي داخل الترجمة يشطر المدخلة إلى سطرين
        # (النصف الثاني يصير نصاً بلا مفتاح). يُكتب ‎\n‎ حرفياً كما تُعرض قيم الملف.
        if "\n" in translated or "\r" in translated:
            translated = (translated.replace("\r\n", "\\n").replace("\n", "\\n")
                          .replace("\r", ""))

        if t == "key_value_tab":
            return leading + entry.get("_raw_key", entry.get("key", "")) + "\t" + translated + trailing

        if t in ("key_value_equal", "key_value_colon"):
            sep     = self.separator
            sp_bef  = entry.get("spacing_before_sep", "")
            sp_aft  = entry.get("spacing_after_sep",  " ")
            quoted  = entry.get("value_was_quoted", False)
            val_out = f'"{translated}"' if quoted else translated
            return (leading + entry.get("_raw_key", entry.get("key", "")) +
                    sp_bef + sep + sp_aft + val_out + trailing)

        if t == "function_call":
            func   = entry.get("func_name", "String")
            key    = entry.get("_raw_key", entry.get("key", ""))
            extra  = entry.get("extra_args", "")
            semi   = entry.get("semicolon", "")
            # \n حرفي → سطر حقيقي ثم نهرب \ و "
            out = translated.replace('\\n', '\n')
            out = out.replace('\\', '\\\\').replace('"', '\\"')
            return f'{leading}{func}("{key}","{out}"{extra}){semi}{trailing}'

        # plain_text
        return leading + translated + trailing

    def _find_separator(self, text, sep):
        """
        يجد موقع الفاصل (: أو =) خارج الأقواس {} [] <> فقط.
        يتجنب القطع داخل {COLOR:red} أو <tag:val> مثلاً.
        يعيد -1 إذا لم يجد فاصلاً صالحاً.
        """
        depth = 0  # عمق الأقواس
        for i, ch in enumerate(text):
            if ch in ('{', '[', '<'):
                depth += 1
            elif ch in ('}', ']', '>'):
                depth -= 1
                if depth < 0:
                    depth = 0
            elif ch == sep and depth == 0:
                # تأكد أن ما قبله ليس فارغاً (يعني يوجد مفتاح)
                before = text[:i].strip()
                if before:
                    return i
        return -1

    def save(self, file_path, entries, encoding="utf-8"):
        # ── مسار خاص لـ function_call ─────────────────────────────
        if self.detected_pattern == "function_call" and self._is_fc_loaded():
            self._save_function_call(file_path, entries, encoding)
            return

        # ── مسار خاص لـ Multiline — نهج البايتات المباشر ─────────
        if (self.custom_pattern and
                self.custom_pattern.get("multiline") and
                self.original_bytes):
            spans = []
            for e in entries:
                orig = e.get("value", "")
                tr   = e.get("translated", "").strip()
                if tr and tr != orig:
                    # ✅ استخدام المواضع الدقيقة إذا كانت متوفرة
                    val_start = e.get("_val_start", -1)
                    val_end   = e.get("_val_end", -1)
                    if val_start >= 0 and val_end > val_start:
                        mode, quote = self._escape_mode(self.custom_pattern, self.original_content,
                                                        val_start, val_end)
                        spans.append({
                            "start": val_start,
                            "end": val_end,
                            "new_text": encode_value(tr, mode, quote,
                                                     (self.original_content, val_start, val_end))
                        })

            if spans:
                self.save_by_spans(file_path, spans, encoding)
                return
            else:
                with open(file_path, "wb") as f:
                    f.write(self.original_bytes)
            return

        # ── نهج البايتات — مثل Notepad++ ─────────────────────────
        # إذا عندنا original_bytes → استبدل النصوص على مستوى البايتات
        # ✅ الإصلاح الجديد: استخدام save_by_spans لحل مشكلة النصوص المكررة
        if self.original_bytes and self.lines_structure:
            spans = []

            # حساب مواضع كل سطر في المحتوى الأصلي
            current_pos = 0
            line_positions = []  # (start, end, line_content)

            content_text = self._decode_original(encoding or self.encoding)
            for line in self.original_lines:
                line_start = content_text.find(line, current_pos)
                if line_start == -1:
                    line_start = current_pos
                line_end = line_start + len(line)
                line_positions.append((line_start, line_end, line))
                current_pos = line_end

            for struct in self.lines_structure:
                if struct["type"] != "entry":
                    continue
                idx = struct["index"]
                if idx >= len(entries):
                    continue
                entry      = entries[idx]
                original   = entry.get("value", "")
                # ✅ الإصلاح: استخدم translated فقط إذا كان موجوداً ومختلفاً عن value
                translated = entry.get("translated", "")
                if not translated:
                    continue  # تخطي الأسطر غير المترجمة

                if not original or translated == original:
                    continue

                # أعد بناء السطر الأصلي والمترجم
                orig_line  = struct.get("original_line", "")
                trans_line = self._build_line_preserved(entry, translated)

                if orig_line and orig_line != trans_line:
                    # جد موضع هذا السطر في المحتوى الأصلي
                    line_num = struct.get("line_num", -1)
                    if line_num > 0 and line_num <= len(line_positions):
                        start, end, _ = line_positions[line_num - 1]
                        spans.append({
                            "start": start,
                            "end": end,
                            "new_text": trans_line
                        })

            if spans:
                ok = self.save_by_spans(file_path, spans, encoding)
                if ok:
                    return
                # إذا فشل نهج البايتات → نكمل بالنهج الاحتياطي
            elif (encoding_family(encoding or self.encoding) == encoding_family(self.encoding)
                  and not any((e.get("translated") or "") not in ("", e.get("value", ""))
                              for e in entries)):
                # لا ترجمة ولا تغيير ترميز ⇒ البايتات الأصلية كما هي (حتى التالف منها)
                with open(file_path, "wb") as f:
                    f.write(self.original_bytes)
                return

        # ── نهج احتياطي — إعادة بناء الملف كاملاً ────────────────
        line_to_entry = {}
        for struct in self.lines_structure:
            if struct["type"] == "entry":
                line_to_entry[struct["line_num"]] = struct["index"]

        output = []
        for line_num, orig_line in enumerate(self.original_lines, 1):
            if line_num in line_to_entry:
                idx = line_to_entry[line_num]
                if idx < len(entries):
                    entry      = entries[idx]
                    # ✅ الإصلاح: استخدم translated فقط إذا كان موجوداً
                    translated = entry.get("translated", "")
                    if translated:
                        output.append(self._build_line_preserved(entry, translated))
                    else:
                        output.append(orig_line)  # استخدم السطر الأصلي إذا لم يترجم
                else:
                    output.append(orig_line)
            else:
                output.append(orig_line)

        line_sep = getattr(self, "line_ending", "\n")
        result   = line_sep.join(output)
        if self.original_content.endswith("\n") or self.original_content.endswith("\r\n"):
            result += line_sep

        try:
            with open(file_path, "w", encoding=encoding,
                      errors="gft_xml", newline="") as f:
                f.write(result)
        except (UnicodeEncodeError, LookupError):
            with open(file_path, "w", encoding="utf-8",
                      errors="gft_replace", newline="") as f:
                f.write(result)

    def _is_fc_loaded(self):
        """هل تم التحميل بـ _load_function_call؟"""
        return any(s.get("match_start") is not None
                   for s in self.lines_structure if s["type"] == "entry")

    def _save_function_call(self, file_path, entries, encoding):
        """Replace only selected function-call values, preserving the file skeleton.

        Keep translated boundary whitespace and its actual number of newlines.
        Source line breaks are not padding that can be appended to a translation.
        Work on the original decoded bytes (not universal-newline input) so mixed
        line endings and every untouched call remain intact.
        """
        from .filter_core import apply_spans

        enc = encoding or self.encoding or "utf-8"
        if self.encoding == "utf-8-sig" and enc.lower().replace("_", "-") in ("utf-8", "utf8"):
            enc = "utf-8-sig"
        # Decode strictly: if input is malformed, abort instead of rewriting
        # unrelated bytes as replacement characters.
        content = decode_keep(self.original_bytes, self.encoding or "utf-8")
        structures = [s for s in self.lines_structure if s.get("type") == "entry"]
        matches = list(self._FC_PATTERN.finditer(content))
        if len(matches) != len(structures):
            raise ValueError("تعذّر مطابقة سجلات الدوال الأصلية بأمان؛ لم يُحفظ الملف.")
        edits = []
        for m, structure in zip(matches, structures):
            idx = structure.get("index", -1)
            if idx < 0 or idx >= len(entries):
                continue
            entry = entries[idx]
            if str(entry.get("key", "")) != clean_raw(m.group(2)):
                raise ValueError("تعذّر مطابقة مفتاح السجل بأمان؛ لم يُحفظ الملف.")
            translated = entry.get("translated", "") or ""
            if not translated or translated == entry.get("value", ""):
                continue
            # The table stores logical newlines as literal backslash-n; the
            # original function-call handler uses actual newlines on disk.
            val = translated.replace('\\n', '\n')
            val = val.replace('\\', '\\\\').replace('"', '\\"')
            val = val.replace('\r\n', '\n').replace('\r', '\n')
            if self.line_ending == '\r\n':
                val = val.replace('\n', '\r\n')
            edits.append((m.start(3), m.end(3), val))
        if not edits and encoding_family(enc) == encoding_family(self.encoding):
            with open(file_path, "wb") as f:
                f.write(self.original_bytes)
            return
        result = apply_spans(content, edits)
        # Fail on an unsupported output character instead of silent data loss.
        encoded = result.encode(enc, errors="gft_strict")
        with open(file_path, "wb") as f:
            f.write(encoded)
