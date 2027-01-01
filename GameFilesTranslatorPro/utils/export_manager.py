# -*- coding: utf-8 -*-
"""
مدير التصدير — «حفظ باسم» بصيغة مختلفة عن الملف الأصلي.

المعالجات (handlers) تعدّل الملف الأصلي في مكانه، فلا تصلح لتحويل صيغة إلى أخرى
(معالج جديد لم يقرأ أي ملف يكتب ملفاً فارغاً). لذلك يُبنى الملف هنا من الصفر
من قائمة الإدخالات (key / value / translated).

القاعدة: النص المصدَّر = الترجمة إن وُجدت، وإلا النص الأصلي.
"""
import csv
import io
import json
import re
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape as _xml_text_escape


class ExportError(RuntimeError):
    pass


def _text(e):
    tr = e.get("translated", "")
    return tr if tr and str(tr).strip() else str(e.get("value", ""))


def _rows(entries):
    """[(key, original, text)] مع مفاتيح فريدة، وتجاهل الإدخالات المساعدة."""
    rows, seen = [], {}
    for i, e in enumerate(entries or []):
        if e.get("type") in ("lua_locale_ref",):
            continue
        key = str(e.get("key") or f"entry_{i + 1}")
        n = seen.get(key, 0) + 1
        seen[key] = n
        if n > 1:
            key = f"{key}#{n}"
        rows.append((key, str(e.get("value", "")), _text(e)))
    return rows


def _nl_literal(s):
    """سطر حقيقي → \\n حرفية (للصيغ ذات السطر الواحد لكل نص)."""
    return s.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n")


def _c_escape(s):
    """escape بأسلوب C/Lua/PO: \\ " سطر تبويب."""
    return (s.replace("\\", "\\\\").replace('"', '\\"')
             .replace("\r\n", "\n").replace("\n", "\\n").replace("\t", "\\t"))


def _attr(s):
    return (_xml_text_escape(s, {'"': "&quot;", "\n": "&#xA;", "\r": "&#xD;", "\t": "&#x9;"}))


class ExportManager:
    SUPPORTED = (".txt", ".csv", ".tsv", ".json", ".xml", ".po", ".pot", ".sui", ".yaml",
                 ".yml", ".strings", ".resx", ".resw", ".lua", ".cfg", ".vdf",
                 ".res", ".ini", ".properties", ".lang", ".dat", ".mxml", ".fxml")

    @classmethod
    def supports(cls, ext):
        return ext.lower() in cls.SUPPORTED

    # ── بناء المحتوى ────────────────────────────────────────────
    @classmethod
    def build(cls, ext, entries):
        ext = ext.lower()
        rows = _rows(entries)
        if ext == ".txt":
            return "".join(_nl_literal(t) + "\n" for _, _, t in rows)
        if ext in (".csv", ".tsv"):
            buf = io.StringIO()
            w = csv.writer(buf, delimiter="\t" if ext == ".tsv" else ",",
                           lineterminator="\n")
            w.writerow(["key", "original", "translation"])
            for k, o, t in rows:
                w.writerow([k, o, t])
            return buf.getvalue()
        if ext == ".json":
            return json.dumps({k: t for k, _, t in rows}, ensure_ascii=False, indent=4) + "\n"
        if ext in (".po", ".pot"):
            out = ['msgid ""', 'msgstr ""', '"Content-Type: text/plain; charset=UTF-8\\n"', ""]
            for k, o, t in rows:
                out += [f'msgctxt "{_c_escape(k)}"', f'msgid "{_c_escape(o)}"',
                        f'msgstr "{_c_escape(t)}"', ""]
            return "\n".join(out)
        if ext == ".sui":
            return "".join(f'\tkey[]: "{_c_escape(k)}"\n\tval[]: "{_c_escape(t)}"\n\n' for k, _, t in rows)
        if ext in (".yaml", ".yml"):
            out = []
            for k, _, t in rows:
                yk = re.sub(r"[^\w.\-]", "_", k)
                out.append(f'{yk}: "{_c_escape(t)}"')
            return "\n".join(out) + "\n"
        if ext == ".strings":
            return "".join(f'"{_c_escape(k)}" = "{_c_escape(t)}";\n' for k, _, t in rows)
        if ext in (".resx", ".resw"):
            body = "".join(
                f'  <data name="{_attr(k)}" xml:space="preserve">\n'
                f'    <value>{_xml_text_escape(t)}</value>\n  </data>\n' for k, _, t in rows)
            return '<?xml version="1.0" encoding="utf-8"?>\n<root>\n' + body + "</root>\n"
        if ext == ".xml":
            body = "".join(f'  <string id="{_attr(k)}" text="{_attr(t)}" />\n' for k, _, t in rows)
            return '<?xml version="1.0" encoding="utf-8"?>\n<strings>\n' + body + "</strings>\n"
        if ext in (".mxml", ".fxml"):
            parts = []
            for k, _, t in rows:
                safe_id = _attr(re.sub(r"[^A-Za-z0-9_]", "_", k))
                parts.append('  <s:String id="' + safe_id + '">' + _xml_text_escape(t) + "</s:String>\n")
            return ('<?xml version="1.0" encoding="utf-8"?>\n'
                    '<fx:Declarations xmlns:fx="http://ns.adobe.com/mxml/2009" '
                    'xmlns:s="library://ns.adobe.com/flex/spark">\n' + "".join(parts) +
                    "</fx:Declarations>\n")
        if ext == ".lua":
            return "".join(f'L["{_c_escape(k)}"] = "{_c_escape(t)}"\n' for k, _, t in rows)
        if ext in (".cfg", ".vdf", ".res"):
            body = "".join(f'  "{_c_escape(k)}" "{_c_escape(t)}"\n' for k, _, t in rows)
            return '"lang"\n{\n' + body + "}\n"
        if ext == ".dat":
            parts = []
            for k, _, t in rows:
                parts.append(re.sub(r"[=\s]", "_", k) + "=" + _nl_literal(t) + "\n")
            return "".join(parts)
        if ext == ".ini":
            parts = ["[Strings]\n"]
            for k, _, t in rows:
                safe_k = re.sub(r"[=\r\n]", "_", k)
                parts.append(f'{safe_k} = "{_c_escape(t)}"\n')
            return "".join(parts)
        if ext in (".properties", ".lang"):
            parts = []
            for k, _, t in rows:
                safe_k = re.sub(r"[=:\s]", "_", k) if ext == ".properties" else re.sub(r"[=\s]", "_", k)
                val = t.replace("\\", "\\\\").replace("\r\n", "\n").replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t")
                parts.append(f"{safe_k}={val}\n")
            return "".join(parts)
        raise ExportError(f"التصدير إلى {ext} غير مدعوم.")

    # ── الكتابة ─────────────────────────────────────────────────
    @classmethod
    def write(cls, path, entries, ext, encoding="utf-8"):
        content = cls.build(ext, entries)
        with open(path, "w", encoding=encoding or "utf-8", errors="strict", newline="") as f:
            f.write(content)
        return True

    # ── التحقق بعد الكتابة ──────────────────────────────────────
    @classmethod
    def verify(cls, path, entries, ext, encoding="utf-8"):
        """يتحقق من الملف المكتوب؛ يرفع ExportError عند أي خلل."""
        ext = ext.lower()
        enc = encoding or "utf-8"
        with open(path, "rb") as f:
            raw = f.read()
        if not raw.strip():
            raise ExportError("الملف الناتج فارغ.")
        text = raw.decode(enc)
        rows = _rows(entries)
        if ext == ".txt":
            lines = text.split("\n")
            if lines and lines[-1] == "":
                lines.pop()
            expected = [_nl_literal(t) for _, _, t in rows]
            if lines != expected:
                raise ExportError(f"عدد/محتوى الأسطر لا يطابق المتوقع ({len(lines)} من {len(expected)}).")
        elif ext == ".json":
            data = json.loads(text.lstrip("\ufeff"))
            if list(data.values()) != [t for _, _, t in rows]:
                raise ExportError("محتوى JSON لا يطابق الترجمات.")
        elif ext in (".csv", ".tsv"):
            rd = list(csv.reader(io.StringIO(text.lstrip("\ufeff"), newline=""),
                                 delimiter="\t" if ext == ".tsv" else ","))
            if [r[2] for r in rd[1:]] != [t for _, _, t in rows]:
                raise ExportError("محتوى CSV لا يطابق الترجمات.")
        elif ext in (".xml", ".resx", ".resw", ".mxml", ".fxml"):
            try:
                ET.fromstring(raw)
            except ET.ParseError as exc:
                raise ExportError(f"الملف الناتج ليس XML صالحاً: {exc}") from exc
        return True
