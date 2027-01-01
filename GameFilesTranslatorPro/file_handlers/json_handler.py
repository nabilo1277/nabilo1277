#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج ملفات JSON - يحافظ على التنسيق والمحاذاة الأصلية
"""

from utils.errors import swallowed as _swallowed

import json
import os
import re
from .base_handler import FileHandler, clean_raw, decode_keep


class JsonHandler(FileHandler):
    """معالج JSON مع حفظ التنسيق"""
    KEEP_BYTES = True


    # تعليم القيم التي تبدو أكواداً (op_code، file_name، LBN_01_002A…) كـ «⏭️ متجاوز»
    # تلقائياً: تبقى ظاهرة ويمكن إلغاء تجاوزها، لكنها لا تُرسل للترجمة ولا تُكتب.
    AUTO_SKIP_CODES = True

    def __init__(self):
        super().__init__()
        self.json_data = None
        self.original_structure = None
        self.original_content = ""
        self.indent = 4
        self.preserve_formatting = True
        self.line_ending = "\n"  # سيُكتشف عند التحميل
        self.json_mode = "json"      # json | relaxed (تعليقات) | jsonl (وثيقة لكل سطر)
        self._scan_text = ""

    def load(self, file_path):
        self.file_path = file_path
        self.encoding = self.detect_encoding(file_path)
        self.entries = []

        # قراءة البايتات الخام
        self.load_raw(file_path)
        self.line_ending = "\r\n" if b"\r\n" in self.original_bytes else "\n"
        self.original_content = decode_keep(self.original_bytes, self.encoding)

        self._detect_indent(self.original_content)

        # قياسي · بتعليقات/فواصل زائدة · JSON Lines — والخطأ برسالة عربية فيها السطر والعمود
        from . import json_lenient
        self.json_data, self.json_mode, self._scan_text = json_lenient.loads(self.original_content)

        # original_structure لا يُعدَّل أبداً في الذاكرة (و_save_standard ينسخه قبل التعديل)
        self.original_structure = self.json_data
        self._extract(self.json_data, "")
        self.auto_skipped = self._auto_skip_codes() if self.AUTO_SKIP_CODES else 0
        for e in self.entries:          # path وjson_key يبقيان خامين للمطابقة عند الحفظ
            for k in ("key", "value", "translated"):
                if k in e:
                    e[k] = clean_raw(e[k])
        return self.entries

    @staticmethod
    def _leaf_name(path):
        """اسم الحقل الأخير في المسار (لعناصر القوائم: اسم القائمة)."""
        p = re.sub(r"\[\d+\]$", "", path or "")
        while p.endswith("]"):
            p = re.sub(r"\[\d+\]$", "", p)
        return p.rsplit(".", 1)[-1]

    def _auto_skip_codes(self):
        from .code_detect import should_skip
        n = 0
        for e in self.entries:
            if e.get("status"):
                continue
            key = e.get("json_key") or self._leaf_name(e.get("path", ""))
            if should_skip(key, self._unflatten(e.get("value", ""))):
                e["translated"] = e.get("value", "")
                e["status"] = "⏭️"
                e["auto_skip"] = True
                n += 1
        return n

    def _detect_indent(self, content):
        for line in content.split("\n")[1:5]:
            s = line.lstrip()
            if s:
                leading = line[:len(line) - len(s)]
                # نحفظ السلسلة النصية الفعلية (مسافات أو tab) وليس عدداً
                self.indent = leading if leading else "    "
                break

    def _fix_json(self, c):
        """يزيل التعليقات والفواصل الزائدة دون المساس بما داخل النصوص ("http://…")."""
        from .json_lenient import blank_noise
        return blank_noise(c)

    @staticmethod
    def _flatten(text):
        """تحويل السطر الجديد الحقيقي إلى \n نصية للعرض في الجدول"""
        return text.replace("\r\n", "\\r\\n").replace("\r", "\\r").replace("\n", "\\n")

    @staticmethod
    def _unflatten(text):
        """إرجاع \n النصية إلى سطر جديد حقيقي عند الحفظ"""
        return text.replace("\\r\\n", "\r\n").replace("\\r", "\r").replace("\\n", "\n")

    @classmethod
    def _unflatten_for(cls, text, raw_original):
        """لا تحوّل \r أو \n إلى سطر جديد حقيقي إلا إذا كان الأصل يحوي سطراً جديداً فعلياً."""
        if isinstance(raw_original, str) and ("\r" in raw_original or "\n" in raw_original):
            return cls._unflatten(text)
        return text

    def _extract(self, data, path):
        if isinstance(data, dict):
            for k, v in data.items():
                cp = "{}.{}".format(path, k) if path else k
                if isinstance(v, str):
                    if self._ok(v):
                        self.entries.append({
                            "key": cp, "value": self._flatten(v), "path": cp,
                            "type": "string", "json_key": k
                        })
                elif isinstance(v, (dict, list)):
                    self._extract(v, cp)
        elif isinstance(data, list):
            for i, item in enumerate(data):
                cp = "{}[{}]".format(path, i)
                if isinstance(item, str):
                    if self._ok(item):
                        self.entries.append({
                            "key": cp, "value": self._flatten(item), "path": cp,
                            "type": "array_string", "index": i
                        })
                elif isinstance(item, (dict, list)):
                    self._extract(item, cp)

    def _ok(self, t):
        # قبول كل القيم بما فيها الفارغة والرموز
        return True

    def save(self, file_path, entries, encoding="utf-8"):
        if self.preserve_formatting and self.original_content:
            self._save_preserving_format(file_path, entries, encoding)
        else:
            self._save_standard(file_path, entries, encoding)

    def _save_preserving_format(self, file_path, entries, encoding):
        """
        حفظ مع الحفاظ الكامل على التنسيق الأصلي.
        - يستبدل القيم فقط وليس المفاتيح حتى لو تطابقا
        - يدعم القيم المكررة: إذا ترجمنا قيمة في مفتاح واحد تُطبَّق على كل المفاتيح بنفس القيمة
        """
        # خريطة path -> ترجمة
        translation_map = {}
        # خريطة original_value -> ترجمة (للقيم المكررة)
        value_map = {}
        # الحقول المتجاوزة (⏭️ أكواد) لا تأخذ ترجمة قيمة مطابقة من حقل آخر أبداً
        # كل سطر ظاهر في الجدول يأخذ ترجمته هو فقط: السطر غير المترجم يبقى
        # أصلياً ولا يرث ترجمة توأمه («Open» زرّ غير «Open» حالة).
        protected_paths = {e.get("path") for e in entries if e.get("path")}

        # نبني قائمة بكل القيم النصية في البنية بالترتيب
        string_positions = []
        self._collect_string_paths(self.original_structure, "", string_positions)
        raw_by_path = dict(string_positions)

        for entry in entries:
            # ⏭️ مخطي → استخدم الأصل كما هو
            original   = entry.get("value", "")
            translated = entry.get("translated", "") or original
            if not translated.strip() or translated == original:
                continue
            path = entry.get("path", "")
            raw_orig = raw_by_path.get(path, "")
            translated_unflat = self._unflatten_for(translated, raw_orig)
            original_unflat   = self._unflatten_for(original, raw_orig)
            if path:
                translation_map[path] = translated_unflat
            if original_unflat and original_unflat not in value_map:
                value_map[original_unflat] = translated_unflat

        if not translation_map and not value_map:
            # لا تغييرات → اكتب البايتات مباشرة
            if self.original_bytes:
                with open(file_path, "wb") as f:
                    f.write(self.original_bytes)
            return

        # 3.8.3: المواضع الدقيقة لكل نص (يشمل عناصر القوائم ["…", "…"] التي كان البحث عن
        # «"مفتاح": "قيمة"» يتخطّاها فتبقى بالإنجليزية). أي شك ⇒ الطريقة القديمة كما هي.
        result = self._replace_by_spans(string_positions, translation_map, value_map, protected_paths)
        if result is not None:
            self._write_result(file_path, result, encoding)
            return

        file_content = self.original_content
        search_from  = 0
        replacements = []

        def _find_with_key(quoted_key, quoted_orig, start):
            """مثل البحث عن  key[ \t]*:[ \t]*orig  بدءاً من start — بلا Regex لكل سطر.
            (كان يُبنى نمط جديد لكل قيمة: آلاف التجميعات في الملفات الكبيرة.)"""
            pos = file_content.find(quoted_orig, start)
            while pos >= 0:
                j = pos
                while j > start and file_content[j - 1] in " \t":
                    j -= 1
                if j > start and file_content[j - 1] == ":":
                    j -= 1
                    while j > start and file_content[j - 1] in " \t":
                        j -= 1
                    k = j - len(quoted_key)
                    if k >= start and file_content.startswith(quoted_key, k):
                        return pos
                pos = file_content.find(quoted_orig, pos + 1)
            return -1

        for path, original_val in string_positions:
            # نجرب البحث بطريقتين لأن الملف قد يحتوي ê أو \u00ea
            quoted_orig_u = json.dumps(original_val, ensure_ascii=False)   # ê
            quoted_orig_a = json.dumps(original_val, ensure_ascii=True)    # \u00ea

            json_key   = path.split(".")[-1].split("[")[0]
            quoted_key = json.dumps(json_key, ensure_ascii=False)

            found_match = False
            for quoted_orig in [quoted_orig_u, quoted_orig_a]:
                pos = _find_with_key(quoted_key, quoted_orig, search_from)
                if pos >= 0:
                    val_start = pos
                    val_end   = pos + len(quoted_orig)
                    new_val   = translation_map.get(path) or (None if path in protected_paths else value_map.get(original_val))
                    if new_val:
                        quoted_new = json.dumps(new_val, ensure_ascii=False)
                        replacements.append((val_start, val_end, quoted_new))
                    search_from = val_end
                    found_match = True
                    break

            if not found_match:
                # fallback: بحث مباشر بالترتيب
                for quoted_orig in [quoted_orig_u, quoted_orig_a]:
                    pos = file_content.find(quoted_orig, search_from)
                    if pos >= 0:
                        prefix = file_content[max(0, pos - 30):pos].rstrip()
                        if prefix.endswith(":"):
                            new_val = translation_map.get(path) or (None if path in protected_paths else value_map.get(original_val))
                            if new_val:
                                quoted_new = json.dumps(new_val, ensure_ascii=False)
                                replacements.append((pos, pos + len(quoted_orig), quoted_new))
                        search_from = pos + len(quoted_orig)
                        break

        # تطبيق الاستبدالات بتمريرة واحدة (كان يُعاد نسخ الملف كله لكل سطر: 48 ثانية لـ30 ألف سطر)
        replacements.sort(key=lambda x: x[0])
        parts, cur = [], 0
        for start_pos, end_pos, new_val in replacements:
            if start_pos < cur:                 # تداخل (لا يحدث عادةً) — نفس نتيجة التطبيق من الآخر
                continue
            parts.append(file_content[cur:start_pos])
            parts.append(new_val)
            cur = end_pos
        parts.append(file_content[cur:])
        result = "".join(parts)
        self._write_result(file_path, result, encoding)

    def _write_result(self, file_path, result, encoding):
        with open(file_path, "w", encoding=encoding, errors="gft_replace", newline="") as f:
            f.write(result)

    def _replace_by_spans(self, string_positions, translation_map, value_map, protected_paths):
        """استبدال بالمواضع الدقيقة (file_handlers/json_fields_handler.scan_string_spans).
        يُرجع النص الجديد، أو None ⇒ يستعمل المستدعي الطريقة القديمة (تعليقات //، مسار
        مفقود، أو موضع لا يحمل النص الأصلي بالضبط)."""
        from . import json_lenient
        text = self.original_content
        try:
            # _scan_text بطول الأصل (التعليقات مسافات) ⇒ المواضع صالحة للأصل والتعليقات تبقى
            spans = json_lenient.scan_spans(getattr(self, "_scan_text", None) or text,
                                            getattr(self, "json_mode", json_lenient.JSON))
        except Exception:                       # JSON بتعليقات أو غير قياسي — كما كان
            _swallowed("json spans")
            return None
        replacements = []
        for path, original_val in string_positions:
            new_val = translation_map.get(path) or (
                None if path in protected_paths else value_map.get(original_val))
            if not new_val:
                continue
            span = spans.get(path)
            if span is None:
                return None
            start, end = span
            try:
                if json.loads(text[start:end]) != original_val:
                    return None
            except ValueError:
                return None
            replacements.append((start, end, json.dumps(new_val, ensure_ascii=False)))
        replacements.sort(key=lambda x: x[0])
        parts, cur = [], 0
        for start, end, new in replacements:
            if start < cur:                     # مفتاح مكرّر في كائن واحد — نفس الموضع
                continue
            parts.append(text[cur:start])
            parts.append(new)
            cur = end
        parts.append(text[cur:])
        return "".join(parts)

    def _collect_string_paths(self, data, path, results):
        """يجمع كل القيم النصية مع مساراتها بالترتيب"""
        if isinstance(data, dict):
            for k, v in data.items():
                cp = "{}.{}".format(path, k) if path else k
                if isinstance(v, str):
                    results.append((cp, v))
                elif isinstance(v, (dict, list)):
                    self._collect_string_paths(v, cp, results)
        elif isinstance(data, list):
            for i, item in enumerate(data):
                cp = "{}[{}]".format(path, i)
                if isinstance(item, str):
                    results.append((cp, item))
                elif isinstance(item, (dict, list)):
                    self._collect_string_paths(item, cp, results)

    def _save_standard(self, file_path, entries, encoding):
        """حفظ عادي باستخدام json.dump مع الحفاظ على line endings"""
        data = json.loads(json.dumps(self.original_structure))
        string_positions = []
        self._collect_string_paths(self.original_structure, "", string_positions)
        raw_by_path = dict(string_positions)
        for e in entries:
            if not e.get("translated") or e.get("translated") == e.get("value"):
                continue
            path = e.get("path", "")
            tr = self._unflatten_for(e["translated"], raw_by_path.get(path, ""))
            self._set(data, path, tr)

        import io
        if getattr(self, "json_mode", "json") == "jsonl":
            content = "\n".join(json.dumps(d, ensure_ascii=False) for d in data) + "\n"
        else:
            buf = io.StringIO()
            json.dump(data, buf, ensure_ascii=False, indent=self.indent)
            content = buf.getvalue()

        # الحفاظ على line endings الأصلية
        if getattr(self, "line_ending", "\n") == "\r\n":
            content = content.replace("\r\n", "\n").replace("\n", "\r\n")

        with open(file_path, "w", encoding=encoding, errors="gft_replace", newline="") as f:
            f.write(content)

    def _set(self, data, path, value):
        try:
            keys = self._parse_path(path)
            cur = data
            for k in keys[:-1]:
                cur = cur[k]
            cur[keys[-1]] = value
        except (KeyError, IndexError, TypeError):
            pass

    def _parse_path(self, path):
        parts = []
        cur = ""
        i = 0
        while i < len(path):
            if path[i] == ".":
                if cur:
                    parts.append(cur)
                    cur = ""
            elif path[i] == "[":
                if cur:
                    parts.append(cur)
                    cur = ""
                j = path.index("]", i)
                parts.append(int(path[i + 1:j]))
                i = j
            else:
                cur += path[i]
            i += 1
        if cur:
            parts.append(cur)
        return parts

    def get_file_info(self):
        dt = type(self.json_data).__name__ if self.json_data else "unknown"
        return {
            "format": "JSON",
            "encoding": self.encoding,
            "root_type": dt,
            "indent": self.indent,
            "preserve_formatting": self.preserve_formatting,
            "total_entries": len(self.entries),
            "file_size": os.path.getsize(self.file_path) if self.file_path else 0,
        }
