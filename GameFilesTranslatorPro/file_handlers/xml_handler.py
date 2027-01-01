#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج ملفات XML - يحافظ على التنسيق الأصلي
"""

from utils.errors import swallowed as _swallowed

import os
import re
from xml.etree import ElementTree as ET
from .base_handler import (FileHandler, xml_escape_text, xml_escape_attr,
                           xml_locate)


class XmlHandler(FileHandler):
    """معالج XML مع حفظ التنسيق"""

    TRANSLATABLE_ATTRS = [
        "text", "value", "label", "title", "description",
        "name", "tooltip", "caption", "message", "hint",
        "displayname", "display_name", "string", "content",
        "desc", "summary", "subtitle", "header", "placeholder", "prompt", "msg", "help",
    ]
    # خصائص هي في الغالب معرّف العنصر لا نصّه (Android: <string name="app_name">)
    ID_LIKE_ATTRS = ("name",)
    _IDENT_RE = re.compile(r"^[A-Za-z0-9]+(?:[_.:/\-][A-Za-z0-9]+)+$|^[a-z0-9]+$|^[A-Z0-9]+$")

    @classmethod
    def _attr_is_identifier(cls, el, aname, aval) -> bool:
        """`name="app_name"` معرّف تقرؤه اللعبة — ترجمته تكسر الربط بين المفتاح ونصّه.

        يُعدّ معرّفاً إن كان للعنصر نص أو عناصر فرعية (الاسم مفتاحُ ذلك المحتوى)، أو إن
        كان شكله شكل معرّف: `snake_case` · `dotted.key` · كلمة واحدة كلها صغيرة/كبيرة.
        `<item name="Iron Sword" desc="…"/>` (عنصر فارغ، اسم معروض) يبقى قابلاً للترجمة."""
        if aname.lower() not in cls.ID_LIKE_ATTRS:
            return False
        if (el.text and el.text.strip()) or len(el):
            return True
        return bool(cls._IDENT_RE.match(aval.strip()))

    def __init__(self):
        super().__init__()
        self.tree = None
        self.root_element = None
        self.original_content = ""
        self.preserve_formatting = True
        self.line_ending = "\n"

    def load(self, file_path):
        self.file_path = file_path
        self.encoding = self.detect_encoding(file_path)
        self.entries = []

        # قراءة البايتات الخام
        self.load_raw(file_path)
        self.line_ending = "\r\n" if b"\r\n" in self.original_bytes else "\n"
        self.original_content = self.original_bytes.decode(self.encoding, errors="replace")

        try:
            self.tree = ET.parse(file_path)
            self.root_element = self.tree.getroot()
            self._extract(self.root_element, "")
        except ET.ParseError:
            self._load_broken(file_path)
        return self.entries

    def _load_broken(self, path):
        patterns = [r'>([^<>]+)</', r'text="([^"]+)"', r'value="([^"]+)"',
                    r'name="([^"]+)"', r'string="([^"]+)"']
        idx = 0
        for pat in patterns:
            for m in re.finditer(pat, self.original_content):
                t = m.group(1).strip()
                if t and len(t) > 1 and re.search(r'[^\W\d_]', t):
                    self.entries.append({
                        "key": "text_{}".format(idx), "value": t,
                        "path": "regex_{}".format(idx), "type": "regex",
                        "position": m.start()
                    })
                    idx += 1

    def _extract(self, el, path):
        tag = el.tag.split("}")[-1] if "}" in el.tag else el.tag
        cur = "{}/{}".format(path, tag) if path else tag

        if el.text and el.text.strip():
            txt = el.text.strip()
            if re.search(r'[^\W\d_]', txt):
                key = el.get("id") or el.get("name") or el.get("key") or cur
                self.entries.append({
                    "key": str(key), "value": txt, "path": cur,
                    "type": "element_text", "element_tag": el.tag
                })

        for aname, aval in el.attrib.items():
            if aname.lower() in self.TRANSLATABLE_ATTRS and aval.strip():
                if re.search(r'[^\W\d_]', aval):
                    entry = {
                        "key": "{}/@{}".format(cur, aname), "value": aval.strip(),
                        "path": cur, "type": "attribute",
                        "attr_name": aname, "element_tag": el.tag
                    }
                    if self._attr_is_identifier(el, aname, aval):
                        # يبقى ظاهراً ويمكن إلغاء تجاوزه، لكنه لا يُرسل للترجمة ولا يُكتب
                        entry["translated"] = entry["value"]
                        entry["status"] = "⏭️"
                        entry["auto_skip"] = True
                    self.entries.append(entry)

        if el.tail and el.tail.strip():
            tail = el.tail.strip()
            if re.search(r'[^\W\d_]', tail):
                self.entries.append({
                    "key": "{}/tail".format(cur), "value": tail,
                    "path": cur, "type": "tail_text", "element_tag": el.tag
                })

        for child in el:
            self._extract(child, cur)

    def save(self, file_path, entries, encoding="utf-8"):
        if self.preserve_formatting and self.original_content:
            self._save_preserving(file_path, entries, encoding)
        elif self.tree and self.root_element is not None:
            self._save_tree(file_path, entries, encoding)
        else:
            self._save_replace(file_path, entries, encoding)

    def _save_preserving(self, file_path, entries, encoding):
        """حفظ بنهج البايتات — مثل Notepad++"""
        spans = []
        used = set()          # مواضع استُخدمت (حل مشكلة النصوص المكررة)
        content = self.original_content
        # استبعاد محتوى تعليقات XML مع الحفاظ التام على الطول والمواضع
        search_content = re.sub(
            r"<!--.*?-->", lambda m: " " * len(m.group(0)), content, flags=re.S)
        for entry in entries:
            original   = entry.get("value", "")
            translated = entry.get("translated", "")
            if not original:
                continue
            changed = bool(translated and translated != original)

            etype = entry.get("type", "")
            loc = None
            new_text = None
            if etype == "attribute":
                aname = entry.get("attr_name", "")
                for q in ('"', "'"):
                    loc = xml_locate(
                        search_content, f"{aname}={q}", q, original,
                        lambda v, q=q: xml_escape_attr(v, q), used,
                        before_re=re.escape(aname) + r"\s*=\s*" + re.escape(q),
                        after_re=re.escape(q))
                    if loc:
                        if changed:
                            new_text = xml_escape_attr(translated, q)
                        break
            elif etype in ("element_text", "tail_text"):
                loc = xml_locate(search_content, ">", "<", original, xml_escape_text, used,
                                 before_re=r">\s*", after_re=r"\s*<")
                if loc:
                    if changed:
                        new_text = xml_escape_text(translated)
                else:
                    # النص داخل <![CDATA[…]]>: لا entities هناك، والترجمة كانت تُهمل بصمت
                    loc = self._locate_cdata(search_content, original, used)
                    if loc and changed:
                        new_text = translated.replace("]]>", "]]]]><![CDATA[>")
            elif changed:
                # regex / أنواع أخرى: الاستبدال الحرفي كما هو
                pos = search_content.find(original)
                while pos != -1 and pos in used:
                    pos = search_content.find(original, pos + 1)
                if pos != -1:
                    used.add(pos)
                    loc = (pos, pos + len(original))
                    new_text = translated
            if loc and changed:
                spans.append({"start": loc[0], "end": loc[1], "new_text": new_text})

        # نهج البايتات مع save_by_spans (حتى عند عدم وجود ترجمات لحفظ BOM ونهايات الأسطر)
        if self.original_bytes:
            if self.save_by_spans(file_path, spans, encoding):
                return

        # fallback: استبدال نصي مباشر مع escape صحيح
        text = self.original_content
        for entry in entries:
            orig = entry.get("value", "")
            tr   = entry.get("translated", "")
            if not tr or tr == orig:
                continue
            etype = entry.get("type", "")
            if etype == "attribute":
                aname = entry.get("attr_name", "")
                text = text.replace(f'{aname}="{xml_escape_attr(orig)}"',
                                    f'{aname}="{xml_escape_attr(tr)}"', 1) \
                    if f'{aname}="{xml_escape_attr(orig)}"' in text else \
                    text.replace(f'{aname}="{orig}"', f'{aname}="{xml_escape_attr(tr)}"', 1)
            elif etype in ("element_text", "tail_text"):
                a, b = ">" + xml_escape_text(orig) + "<", ">" + xml_escape_text(tr) + "<"
                text = text.replace(a, b, 1) if a in text else text.replace(">" + orig + "<", b, 1)
            else:
                text = text.replace(orig, tr, 1)
        if self.line_ending == "\r\n":
            text = text.replace("\r\n", "\n").replace("\n", "\r\n")
        with open(file_path, "w", encoding=encoding, errors="replace", newline="") as f:
            f.write(self.sync_xml_declaration(text, encoding))

    @staticmethod
    def _locate_cdata(content, original, used):
        """موضع النص داخل قسم CDATA (المسافات المحيطة تبقى) — أول موضع غير مستخدم."""
        pat = re.compile(r"<!\[CDATA\[\s*(?P<v>" + re.escape(original) + r")\s*\]\]>")
        for m in pat.finditer(content):
            st, en = m.span("v")
            if st not in used:
                used.add(st)
                return st, en
        return None

    def _save_tree(self, file_path, entries, encoding):
        emap = {}
        for e in entries:
            # ✅ الإصلاح: استخدم translated فقط إذا كان موجوداً
            tr = e.get("translated", "")
            if not tr:
                tr = e.get("value", "")  # استخدم الأصلي إذا لم يترجم
            emap[e.get("key", "")] = {
                "translated": tr, "type": e.get("type", ""),
                "attr_name": e.get("attr_name", "")
            }
        self._apply(self.root_element, "", emap)

        # ── احفظ بنفس طريقة الملف الأصلي ───────────────────────
        try:
            # استخدم _save_preserving إذا عندنا original_content
            if self.original_content:
                self._save_preserving(file_path, entries, encoding)
                return
            # fallback: اكتب بدون toprettyxml لأنه يُخرب التنسيق
            xml_str = ET.tostring(self.root_element, encoding="unicode")
            # أضف xml declaration إذا كان الأصل يحتويها
            # This branch is used only without original text, so there is no
            # XML declaration that can be preserved from the source document.
            content = xml_str
            if self.line_ending == "\r\n":
                content = content.replace("\r\n", "\n").replace("\n", "\r\n")
            with open(file_path, "w", encoding=encoding, errors="replace", newline="") as f:
                f.write(self.sync_xml_declaration(content, encoding))
        except Exception:
            _swallowed()
            self.tree.write(file_path, encoding=encoding, xml_declaration=True)

    def _apply(self, el, path, emap):
        tag = el.tag.split("}")[-1] if "}" in el.tag else el.tag
        cur = "{}/{}".format(path, tag) if path else tag
        key = el.get("id") or el.get("name") or el.get("key") or cur
        if str(key) in emap and emap[str(key)]["type"] == "element_text":
            el.text = emap[str(key)]["translated"]
        for aname in list(el.attrib.keys()):
            ak = "{}/@{}".format(cur, aname)
            if ak in emap:
                el.set(aname, emap[ak]["translated"])
        for child in el:
            self._apply(child, cur, emap)

    def _save_replace(self, path, entries, enc):
        content = self.original_content
        for e in entries:
            orig = e.get("value", "")
            tr = e.get("translated", orig)
            if orig and tr and orig != tr:
                content = content.replace(orig, tr, 1)
        if self.line_ending == "\r\n":
            content = content.replace("\r\n", "\n").replace("\n", "\r\n")
        with open(path, "w", encoding=enc, errors="replace", newline="") as f:
            f.write(self.sync_xml_declaration(content, enc))

    def get_file_info(self):
        root_tag = self.root_element.tag if self.root_element is not None else ""
        return {
            "format": "XML", "encoding": self.encoding,
            "root_element": root_tag,
            "preserve_formatting": self.preserve_formatting,
            "total_entries": len(self.entries),
            "file_size": os.path.getsize(self.file_path) if self.file_path else 0,
        }
