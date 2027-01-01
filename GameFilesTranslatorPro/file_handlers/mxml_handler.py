#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج ملفات MXML - ActionScript / Adobe AIR / Flash Games
يدعم:
  - MXML العادي (Adobe Flex / AIR)
  - ملفات الترجمة MXML (ResourceBundle)
  - كل properties النصية القابلة للترجمة
"""

from utils.errors import swallowed as _swallowed

import re
import os
from xml.etree import ElementTree as ET
from .base_handler import FileHandler, xml_escape_text, xml_escape_attr, xml_locate


class MxmlHandler(FileHandler):
    """
    معالج ملفات MXML لألعاب ActionScript / Adobe AIR / Flash.
    يستخرج النصوص القابلة للترجمة من:
      - خصائص label, text, title, tooltip, prompt, content, message
      - عناصر mx:String, fx:String, s:Label, s:TextInput وغيرها
      - ResourceBundle entries
      - كلاسات Flex UI (Button, Label, TextInput, Alert, ...)
    """

    # الامتدادات المدعومة
    SUPPORTED_EXTENSIONS = [".mxml", ".fxml"]

    # الخصائص القابلة للترجمة في MXML
    TRANSLATABLE_ATTRS = {
        "label", "text", "title", "tooltip", "prompt", "content",
        "message", "description", "placeholder", "hint", "value",
        "headerText", "dataField", "itemRenderer", "toolTip",
        "errorString", "requiredFieldError", "invalidFormatError",
        "trueLabel", "falseLabel", "selectedLabel", "unselectedLabel",
        "confirmLabel", "cancelLabel", "okLabel", "closeLabel",
    }

    # عناصر تحتوي نصاً مباشراً
    TEXT_ELEMENTS = {
        "String", "Label", "Text", "TextArea", "TextInput",
        "RichText", "RichTextEditor", "Alert", "Button", "CheckBox",
        "RadioButton", "ComboBox", "List", "DataGrid", "TabNavigator",
        "Panel", "TitleWindow", "ToolTip", "Validator",
        "mx:String", "fx:String", "s:Label", "s:Text", "s:Button",
        "s:CheckBox", "s:RadioButton", "s:TextInput", "s:TextArea",
        "mx:Label", "mx:Text", "mx:Button", "mx:TextInput",
        "mx:Alert", "mx:Panel", "mx:ToolTip",
    }

    # أنماط ResourceBundle
    RESOURCE_PATTERNS = [
        re.compile(r'resourceManager\.getString\s*\(\s*["\'](\w+)["\']\s*,\s*["\'](\w+)["\']\s*\)', re.I),
        re.compile(r'@Resource\s*\(\s*bundle\s*=\s*["\'](\w+)["\']\s*,\s*key\s*=\s*["\'](\w+)["\']\s*\)', re.I),
    ]

    def __init__(self):
        super().__init__()
        self.namespaces = {}
        self.line_ending = "\n"
        self.original_content = ""
        self.mxml_format = "generic"  # generic / resource_bundle

    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        """يتحقق هل الملف MXML."""
        ext = os.path.splitext(file_path)[1].lower()
        if ext in cls.SUPPORTED_EXTENSIONS:
            return True
        # كشف من المحتوى
        try:
            with open(file_path, "rb") as f:
                sample = f.read(2000).decode("utf-8", errors="replace")
            return (
                "xmlns:mx=" in sample or
                "xmlns:fx=" in sample or
                "xmlns:s=" in sample or
                "<mx:" in sample or
                "<fx:" in sample or
                "ResourceBundle" in sample
            )
        except Exception:
            _swallowed()
            return False

    def load(self, file_path: str) -> list:
        self.file_path = file_path
        self.encoding  = self.detect_encoding(file_path)
        self.entries   = []
        self.load_raw(file_path)

        self.line_ending = "\r\n" if b"\r\n" in self.original_bytes else "\n"
        self.original_content = self.original_bytes.decode(
            self.encoding or "utf-8", errors="replace"
        )

        # كشف نوع الملف
        if "ResourceBundle" in self.original_content or "@Resource" in self.original_content:
            self.mxml_format = "resource_bundle"

        # حاول Parse XML أولاً
        try:
            # تسجيل namespaces شائعة
            for prefix, uri in [
                ("mx", "http://www.adobe.com/2006/mxml"),
                ("fx", "http://ns.adobe.com/mxml/2009"),
                ("s",  "library://ns.adobe.com/flex/spark"),
                ("mx2", "library://ns.adobe.com/flex/mx"),
            ]:
                ET.register_namespace(prefix, uri)

            root = ET.fromstring(self.original_content.encode(self.encoding or "utf-8"))
            self._extract_from_element(root, "")
        except ET.ParseError:
            # إذا فشل XML → استخدم regex
            self._extract_with_regex()

        # استخرج ResourceBundle references
        self._extract_resource_refs()

        return self.entries

    def _extract_from_element(self, el, path: str):
        """استخراج النصوص من عناصر XML."""
        # استخرج اسم العنصر بدون namespace
        tag = el.tag
        if "}" in tag:
            tag = tag.split("}", 1)[1]

        cur_path = f"{path}/{tag}" if path else tag

        # ── خصائص قابلة للترجمة ──────────────────────────────
        for attr, val in el.attrib.items():
            attr_clean = attr.split("}")[-1] if "}" in attr else attr
            if attr_clean.lower() in {a.lower() for a in self.TRANSLATABLE_ATTRS}:
                val = val.strip()
                if val and not val.startswith("{") and self._is_translatable(val):
                    self.entries.append({
                        "key":      f"{cur_path}/@{attr_clean}",
                        "value":    val,
                        "path":     cur_path,
                        "type":     "attribute",
                        "attr_name": attr_clean,
                        "element_tag": tag,
                    })

        # ── نص العنصر المباشر ─────────────────────────────────
        # String/source له مسار الاستخراج المخصص أدناه؛ لا تضف النص مرتين.
        if tag not in ("String", "source") and el.text and el.text.strip():
            txt = el.text.strip()
            if self._is_translatable(txt) and not txt.startswith("{"):
                key = (el.get("id") or el.get("name") or
                       f"text_{len(self.entries)}")
                self.entries.append({
                    "key":       key,
                    "value":     txt,
                    "path":      cur_path,
                    "type":      "element_text",
                    "element_tag": tag,
                })

        # ── String / source elements ──────────────────────────
        if tag in ("String", "source") and el.text:
            txt = el.text.strip()
            if txt and self._is_translatable(txt):
                key = el.get("key") or el.get("id") or f"str_{len(self.entries)}"
                self.entries.append({
                    "key":   key,
                    "value": txt,
                    "path":  cur_path,
                    "type":  "string_element",
                    "element_tag": tag,
                })

        for child in el:
            self._extract_from_element(child, cur_path)

    def _extract_with_regex(self):
        """استخراج بـ regex عند فشل XML parse."""
        patterns = [
            # label="text"  text="text"  title="text"
            (re.compile(
                r'\b(label|text|title|tooltip|prompt|description|message|hint|placeholder)\s*=\s*"([^"]{2,})"',
                re.I),
             "attribute"),
            # <mx:String>text</mx:String>
            (re.compile(r'<(?:mx:|fx:|s:)?(?:String|Label|Text)\s*>(.*?)</(?:mx:|fx:|s:)?(?:String|Label|Text)>', re.S),
             "element_text"),
        ]
        idx = 0
        for pat, etype in patterns:
            for m in pat.finditer(self.original_content):
                if etype == "attribute":
                    attr, val = m.group(1), m.group(2).strip()
                    if self._is_translatable(val) and not val.startswith("{"):
                        self.entries.append({
                            "key":   f"regex_{idx}_{attr}",
                            "value": val,
                            "path":  "regex",
                            "type":  "attribute",
                            "attr_name": attr,
                            "position": m.start(),
                        })
                        idx += 1
                else:
                    val = m.group(1).strip()
                    if val and self._is_translatable(val):
                        self.entries.append({
                            "key":   f"regex_{idx}_text",
                            "value": val,
                            "path":  "regex",
                            "type":  "element_text",
                            "position": m.start(),
                        })
                        idx += 1

    def _extract_resource_refs(self):
        """استخراج مراجع ResourceBundle.

        مراجع `@Resource/bundle/key` تُعامَل كوسوم محمية عبر التعبيرات في
        `RESOURCE_PATTERNS` (تُستثنى من الاستخراج)، ولا تدخل جدول الترجمة.
        كانت هنا حلقة تحسب `ref_key` لكل مطابقة ثم تُهمله — أُزيل الحساب الميت
        (لا سلوك مفقود: لا أحد يقرأ الناتج).
        """
        return None

    @staticmethod
    def _is_translatable(text: str) -> bool:
        """يتحقق هل النص يستحق الترجمة."""
        if not text or len(text) < 2:
            return False
        # تجاهل: أرقام فقط، مسارات، ألوان، قيم CSS، class names
        if re.match(r'^[\d\s\.\-\+#%,]+$', text):
            return False
        if re.match(r'^#[0-9a-fA-F]{3,8}$', text):
            return False
        if re.match(r'^(?:true|false|null|undefined|NaN|Infinity)$', text, re.I):
            return False
        if "/" in text and not " " in text:  # مسار
            return False
        # يجب أن يحتوي حروفاً
        return bool(re.search(r'[^\W\d_]', text))

    def save(self, file_path: str, entries: list, encoding: str = "utf-8"):
        """حفظ الملف مع الحفاظ على التنسيق الأصلي."""
        if not self.original_content:
            return

        content = self.original_content
        enc = encoding or self.encoding or "utf-8"
        spans = []
        used = set()

        for entry in entries:
            orig = entry.get("value", "")
            tr   = entry.get("translated", "") or orig
            if not tr or tr == orig:
                continue

            etype = entry.get("type", "")
            if etype == "attribute" and entry.get("attr_name"):
                attr = entry["attr_name"]
                # القيمة بين علامتي اقتباس؛ نكتشف نوع الاقتباس من الملف نفسه
                for q in ('"', "'"):
                    loc = xml_locate(
                        content, f"{attr}={q}", q, orig,
                        lambda v, q=q: xml_escape_attr(v, q), used,
                        before_re=r"\b" + re.escape(attr) + r"\s*=\s*" + re.escape(q),
                        after_re=re.escape(q))
                    if loc:
                        spans.append((loc[0], loc[1], xml_escape_attr(tr, q)))
                        break
                else:
                    loc = None
                if loc:
                    continue
            elif etype in ("element_text", "string_element"):
                loc = xml_locate(content, ">", "<", orig, xml_escape_text, used,
                                 before_re=r">\s*", after_re=r"\s*<")
                if loc:
                    spans.append((loc[0], loc[1], xml_escape_text(tr)))
                    continue

            # fallback: استبدال مباشر (حرفي) لأول ظهور غير مستخدم
            pos = content.find(orig)
            while pos != -1 and pos in used:
                pos = content.find(orig, pos + 1)
            if pos != -1:
                used.add(pos)
                spans.append((pos, pos + len(orig), tr))

        from file_handlers.filter_core import apply_spans     # تمريرة واحدة (لا نسخ للملف لكل سطر)
        content = apply_spans(content, spans)

        # حفظ الملف
        if self.line_ending == "\r\n":
            content = content.replace("\r\n", "\n").replace("\n", "\r\n")

        with open(file_path, "w", encoding=enc, errors="replace", newline="") as f:
            f.write(self.sync_xml_declaration(content, enc))

    def get_file_info(self) -> dict:
        return {
            "format":        "MXML",
            "encoding":      self.encoding,
            "mxml_format":   self.mxml_format,
            "total_entries": len(self.entries),
            "file_size":     os.path.getsize(self.file_path) if self.file_path else 0,
        }

    @staticmethod
    def get_supported_extensions() -> list:
        return MxmlHandler.SUPPORTED_EXTENSIONS
