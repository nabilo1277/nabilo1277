#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج ملفات DAT - يكتشف الصيغة تلقائياً ويعالجها بالطريقة الصحيحة
يدعم: plain text, key=value, key:value, INI sections, CSV/TSV, XML, JSON
"""

from utils.errors import swallowed as _swallowed

import re
import os
from .base_handler import FileHandler


class DatHandler(FileHandler):
    """
    معالج ذكي لملفات .dat
    يكتشف صيغة الملف تلقائياً ثم يفوّض المعالجة للـ handler المناسب
    """

    @property
    def has_raw_bytes(self) -> bool:
        return bool(getattr(getattr(self, "_delegate", None), "has_raw_bytes", False))

    def __init__(self):
        super().__init__()
        self.dat_format   = "unknown"   # الصيغة المكتشفة
        self._delegate    = None        # الـ handler الفعلي
        self.ini_sections = []          # لصيغة INI فقط

    # ============================================================
    #  التحميل
    # ============================================================

    def load(self, file_path):
        self.file_path = file_path
        self.encoding  = self.detect_encoding(file_path)
        self.entries   = []

        # قراءة الملف مع كشف line endings من البايت الخام
        with open(file_path, "rb") as f:
            raw = f.read()
        self._raw_line_ending = "\r\n" if b"\r\n" in raw else "\n"

        with open(file_path, "r", encoding=self.encoding, errors="replace", newline="") as f:
            self.original_content = f.read()

        # كشف ثنائي على الخام أولاً — قبل فك الترميز الخاطئ
        if self._looks_binary(raw):
            self.dat_format = "binary"
            self.entries = []
            return self.entries

        # كشف الصيغة
        self.dat_format = self._detect_format(self.original_content)

        # معالجة حسب الصيغة
        if self.dat_format == "json":
            from .json_handler import JsonHandler
            self._delegate = JsonHandler()
            self.entries   = self._delegate.load(file_path)

        elif self.dat_format == "xml":
            from .xml_handler import XmlHandler
            self._delegate = XmlHandler()
            self.entries   = self._delegate.load(file_path)

        elif self.dat_format == "mxml":
            from .mxml_handler import MxmlHandler
            self._delegate = MxmlHandler()
            self.entries   = self._delegate.load(file_path)

        elif self.dat_format in ("csv", "tsv"):
            from .csv_handler import CsvHandler
            self._delegate = CsvHandler()
            self.entries   = self._delegate.load(file_path)

        elif self.dat_format == "yaml":
            from .yaml_handler import YamlHandler
            self._delegate = YamlHandler()
            self.entries   = self._delegate.load(file_path)

        elif self.dat_format == "po":
            from .po_handler import PoHandler
            self._delegate = PoHandler()
            self.entries   = self._delegate.load(file_path)

        elif self.dat_format == "lua":
            from .lua_handler import LuaHandler
            self._delegate = LuaHandler()
            self.entries   = self._delegate.load(file_path)

        elif self.dat_format == "ini":
            self._load_ini()

        elif self.dat_format == "binary":
            # ملف ثنائي - لا يمكن ترجمته
            self.entries = []

        else:
            # plain_text / key=value / key:value → TxtHandler
            from .txt_handler import TxtHandler
            self._delegate = TxtHandler()
            self.entries   = self._delegate.load(file_path)
            self.dat_format = "text:" + self._delegate.detected_pattern

        return self.entries

    # ============================================================
    #  كشف الصيغة
    # ============================================================

    def _looks_binary(self, raw: bytes) -> bool:
        """فحص ثنائي على البايتات الخام — لا على النص المفكوك.
        FF DE AD يفكها cp1252 إلى ÿÞ­ (فوق 32) فلا تُحسب كـ control إن فحصنا النص.
        """
        if not raw:
            return False
        # UTF-16/32 الشرعي فيه NUL في كل خانة ثانية — لا نعتبره ثنائياً
        try:
            from .base_handler import encoding_family, sniff_utf16_no_bom
            fam = encoding_family(getattr(self, "encoding", "") or "")
            if fam in ("utf_16", "utf_32"):
                # الاستثناء لـ UTF-16/32 **حقيقي** فقط: BOM، أو NUL منتظم في خانة واحدة. كاشف الترميز
                # قد يخمّن utf-16 لبايتات عشوائية (chardet) فكان الثنائي التالف يُفتح نصاً مشوّهاً.
                if (raw[:2] in (b"\xff\xfe", b"\xfe\xff") or raw[:4] in (b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")
                        or sniff_utf16_no_bom(raw)):
                    return False
        except Exception:
            pass
        if b"\x00" in raw:
            return True
        sample = raw[:8192]
        if not sample:
            return False
        control = sum(1 for b in sample if b < 9 or (13 < b < 32))
        return control / len(sample) > 0.10

    def _detect_format(self, content):
        """يكتشف صيغة ملف DAT من محتواه"""

        stripped = content.lstrip()

        # JSON
        if stripped.startswith(("{", "[")):
            try:
                import json
                # نزيل التعليقات أولاً
                cleaned = re.sub(r'//.*?\n', '\n', stripped)
                cleaned = re.sub(r'/\*.*?\*/', '', cleaned, flags=re.DOTALL)
                cleaned = re.sub(r',\s*([}\]])', r'\1', cleaned)
                json.loads(cleaned)
                return "json"
            except Exception:
                _swallowed()

        # MXML
        if stripped.startswith("<") and (
            "xmlns:mx=" in stripped[:500] or
            "xmlns:fx=" in stripped[:500] or
            "xmlns:s=" in stripped[:500] or
            "<mx:" in stripped[:500]
        ):
            return "mxml"

        # XML
        if stripped.startswith("<") and re.search(r'<\w[^>]*>', stripped[:500]):
            return "xml"

        # PO/Gettext
        if "msgid" in content[:1000] and "msgstr" in content[:1000]:
            return "po"

        # YAML
        yaml_lines = [l for l in content[:2000].splitlines() if l.strip()]
        yaml_kv = sum(1 for l in yaml_lines[:15] if re.match(r"^\s*[\w\-\.]+\s*:\s*.+", l))
        if yaml_kv >= 3 and not any(l.strip().startswith("[") for l in yaml_lines[:5]):
            return "yaml"

        # LUA
        if re.search(r'(?:local\s+\w+\s*=|function\s+\w+|L\["|--)', content[:1000]):
            return "lua"

        lines = content.splitlines()
        non_empty = [l.strip() for l in lines if l.strip() and not l.strip().startswith(("#", ";", "//"))]

        if not non_empty:
            return "text"

        # CSV/TSV: تحقق من الفواصل المتسقة
        tab_counts   = [l.count("\t")   for l in non_empty[:20]]
        comma_counts = [l.count(",")    for l in non_empty[:20]]
        pipe_counts  = [l.count("|")    for l in non_empty[:20]]

        if len(set(tab_counts[:5])) == 1 and tab_counts[0] >= 2:
            return "tsv"
        if len(set(comma_counts[:5])) == 1 and comma_counts[0] >= 2:
            return "csv"
        if len(set(pipe_counts[:5])) == 1 and pipe_counts[0] >= 2:
            return "csv"

        # INI: يحتوي على [sections]
        section_lines = sum(1 for l in non_empty if re.match(r'^\[.+\]$', l))
        if section_lines >= 1:
            return "ini"

        # الافتراضي: نص عادي أو key=value أو key:value
        return "text"

    # ============================================================
    #  معالجة صيغة INI
    # ============================================================

    def _load_ini(self):
        """تحميل ملف INI مع الحفاظ على بنيته الكاملة"""
        self.entries      = []
        self.ini_sections = []
        current_section   = None

        lines = self.original_content.splitlines()

        for line_num, line in enumerate(lines, 1):
            stripped = line.strip()

            # سطر فارغ أو تعليق
            if not stripped or stripped.startswith(("#", ";", "//")):
                if current_section is not None:
                    self.ini_sections.append({
                        "type": "comment", "content": line, "line": line_num
                    })
                continue

            # قسم جديد [Section]
            m = re.match(r'^\[(.+)\]$', stripped)
            if m:
                current_section = m.group(1)
                self.ini_sections.append({
                    "type": "section", "name": current_section,
                    "content": line, "line": line_num
                })
                continue

            # key = value أو key : value
            sep_match = re.match(r'^([^=:]+?)(\s*[=:]\s*)(.*)$', stripped)
            if sep_match:
                key       = sep_match.group(1).rstrip()
                separator = sep_match.group(2)
                value     = sep_match.group(3).strip().strip('"')

                # نتحقق أن القيمة تحتوي نصاً قابلاً للترجمة
                if value and re.search(r'[^\W\d_]', value):
                    section_prefix = "[{}]".format(current_section) if current_section else ""
                    full_key = "{}.{}".format(section_prefix, key) if section_prefix else key

                    entry = {
                        "key":       full_key,
                        "value":     value,
                        "line":      line_num,
                        "type":      "ini_entry",
                        "ini_key":   key,
                        "separator": separator,
                        "section":   current_section or "",
                        "original_line": line,
                    }
                    self.entries.append(entry)
                    self.ini_sections.append({
                        "type":       "entry",
                        "index":      len(self.entries) - 1,
                        "line":       line_num,
                        "content":    line,
                    })
                    continue

            # سطر عادي بدون فاصل
            self.ini_sections.append({
                "type": "raw", "content": line, "line": line_num
            })

    # ============================================================
    #  الحفظ
    # ============================================================

    def save(self, file_path, entries, encoding="utf-8"):
        """يحفظ حسب الصيغة المكتشفة"""

        if self._delegate:
            self._delegate.save(file_path, entries, encoding)
            return

        if self.dat_format == "ini":
            self._save_ini(file_path, entries, encoding)
        elif self.dat_format == "binary":
            raise ValueError("Cannot save binary DAT files")
        else:
            # نص عادي - نستبدل القيم مباشرة في النص الأصلي
            self._save_text(file_path, entries, encoding)

    def _save_ini(self, file_path, entries, encoding):
        """حفظ ملف INI مع الحفاظ على التنسيق الكامل بما فيه الأسطر الفارغة"""
        # بناء خريطة line_num → (entry, ترجمة)
        translation_map = {}
        for entry in entries:
            tr = entry.get("translated", "")
            if tr.strip() and tr != entry.get("value", ""):
                translation_map[entry.get("line")] = (entry, tr)

        # نعيد بناء الملف من splitlines للحفاظ على كل الأسطر بما فيها الفارغة
        lines = self.original_content.splitlines()
        result_lines = []

        for i, line in enumerate(lines, 1):
            if i in translation_map:
                entry, tr = translation_map[i]
                key     = entry.get("ini_key", "")
                sep     = entry.get("separator", " = ")
                leading = line[:len(line) - len(line.lstrip())]
                result_lines.append("{}{}{}{}".format(leading, key, sep, tr))
            else:
                result_lines.append(line)

        # الحفاظ على line endings الأصلية
        line_ending = "\r\n" if "\r\n" in self.original_content else "\n"
        content = line_ending.join(result_lines)

        # الحفاظ على نهاية الملف الأصلية
        if self.original_content.endswith("\n"):
            content += line_ending

        with open(file_path, "w", encoding=encoding, errors="replace", newline="") as f:
            f.write(content)

    def _save_text(self, file_path, entries, encoding):
        """حفظ نص عادي بالاستبدال المباشر مع الحفاظ على line endings"""
        import json as _json
        content = self.original_content

        for entry in entries:
            original   = entry.get("value", "")
            translated = entry.get("translated", "")
            if not translated.strip() or translated == original:
                continue
            quoted_orig = _json.dumps(original, ensure_ascii=False)
            quoted_new  = _json.dumps(translated, ensure_ascii=False)
            if quoted_orig[1:-1] in content:
                content = content.replace(quoted_orig[1:-1], quoted_new[1:-1], 1)

        # الحفاظ على line endings الأصلية
        line_ending = "\r\n" if "\r\n" in self.original_content else "\n"
        if line_ending == "\r\n":
            content = content.replace("\r\n", "\n").replace("\n", "\r\n")
        with open(file_path, "w", encoding=encoding, errors="replace", newline="") as f:
            f.write(content)

    # ============================================================
    #  معلومات الملف
    # ============================================================

    def get_file_info(self):
        info = {
            "format":        "DAT ({})".format(self.dat_format),
            "encoding":      self.encoding,
            "total_entries": len(self.entries),
            "file_size":     os.path.getsize(self.file_path) if self.file_path else 0,
        }
        if self._delegate and hasattr(self._delegate, "get_file_info"):
            delegate_info = self._delegate.get_file_info()
            info.update({k: v for k, v in delegate_info.items() if k not in info})
        return info
