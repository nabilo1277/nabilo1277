# -*- coding: utf-8 -*-
"""قراءة JSON المتسامحة: تعليقات، فواصل زائدة، و JSON Lines — دون المساس بالنصوص.

كل التنظيف «بنفس الطول»: التعليق والفاصلة الزائدة يصيران مسافات، فتبقى مواضع
النصوص في النص المنظَّف مطابقة لمواضعها في الملف الأصلي، ويستطيع الحفظ أن يستبدل
النص المترجم في مكانه ويُبقي التعليقات كما كتبها صاحب الملف.
"""
import json

JSON, RELAXED, JSONL = "json", "relaxed", "jsonl"


class JsonReadError(ValueError):
    """خطأ قراءة برسالة عربية تحمل السطر والعمود."""


def blank_noise(text: str) -> str:
    """يستبدل ‎// …‎ و ‎/* … */‎ والفواصل الزائدة قبل ‎}‎ أو ‎]‎ بمسافات (نفس الطول).

    الماسح يعرف حدود النصوص، فـ ‎"http://x"‎ و ‎"a /* b */"‎ و ‎",}"‎ لا تُمسّ."""
    out = list(text)
    n = len(text)
    i = 0
    last_comma = -1                 # فاصلة لم يأتِ بعدها إلا فراغ/تعليق
    while i < n:
        c = text[i]
        if c == '"':
            last_comma = -1
            i += 1
            while i < n and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
            i += 1
        elif c == "/" and i + 1 < n and text[i + 1] == "/":
            j = i
            while j < n and text[j] not in "\r\n":
                out[j] = " "
                j += 1
            i = j
        elif c == "/" and i + 1 < n and text[i + 1] == "*":
            end = text.find("*/", i + 2)
            end = n if end < 0 else end + 2
            for j in range(i, end):
                if out[j] not in "\r\n":
                    out[j] = " "
            i = end
        elif c == ",":
            last_comma = i
            i += 1
        elif c in "}]":
            if last_comma >= 0:
                out[last_comma] = " "
            last_comma = -1
            i += 1
        else:
            if not c.isspace():
                last_comma = -1
            i += 1
    return "".join(out)


def jsonl_lines(text: str):
    """[(offset, line)] للأسطر غير الفارغة."""
    out, pos = [], 0
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        if body.strip() and body.strip() != "\ufeff":
            out.append((pos, body))
        pos += len(line)
    return out


def _try_jsonl(text: str):
    lines = jsonl_lines(text)
    if len(lines) < 2:
        return None
    docs = []
    for _off, body in lines:
        try:
            docs.append(json.loads(body.lstrip("\ufeff")))
        except ValueError:
            return None
    # JSON Lines: كل سطر كائن أو قائمة (لا نعدّ ملفاً من أرقام/كلمات JSONL)
    if not all(isinstance(d, (dict, list)) for d in docs):
        return None
    return docs


def describe(exc: "json.JSONDecodeError", text: str) -> str:
    kinds = (
        ("Expecting property name", "اسم مفتاح بين علامتي تنصيص \" \" متوقع هنا"),
        ("Expecting ',' delimiter", "فاصلة , ناقصة بين عنصرين، أو قوس غير مغلق"),
        ("Expecting ':' delimiter", "النقطتان : ناقصتان بعد اسم المفتاح"),
        ("Expecting value", "قيمة متوقعة هنا (الملف فارغ أو مقطوع أو فيه رمز زائد)"),
        ("Unterminated string", "نص بدأ بعلامة \" ولم يُغلق"),
        ("Invalid control character", "سطر جديد أو رمز تحكم داخل نص (يجب كتابته \\n)"),
        ("Invalid \\escape", "شرطة مائلة \\ غير صالحة داخل نص"),
        ("Invalid \\u", "رمز \\uXXXX غير مكتمل"),
        ("Extra data", "يوجد محتوى زائد بعد نهاية بنية JSON"),
    )
    why = next((ar for en, ar in kinds if exc.msg.startswith(en)), exc.msg)
    lines = text.splitlines()
    shown = lines[exc.lineno - 1].strip()[:80] if 0 < exc.lineno <= len(lines) else ""
    msg = "ملف JSON غير صالح — السطر {} العمود {}: {}".format(exc.lineno, exc.colno, why)
    if shown:
        msg += "\n« {} »".format(shown)
    return msg


def loads(text: str):
    """(data, mode, scan_text). scan_text بطول text تماماً وصالح لماسح المواضع.

    mode: JSON قياسي · RELAXED تعليقات/فواصل زائدة · JSONL وثيقة في كل سطر
    (data عندها قائمة الوثائق، ومسار السطر i يبدأ بـ ‎[i]‎)."""
    body = text[1:] if text.startswith("\ufeff") else text
    if not body.strip():
        raise JsonReadError("ملف JSON فارغ — لا يحتوي أي بيانات.")
    try:
        return json.loads(body), JSON, text
    except json.JSONDecodeError as first:
        docs = _try_jsonl(text)
        if docs is not None:
            return docs, JSONL, text
        cleaned = blank_noise(text)
        if cleaned != text:
            cbody = cleaned[1:] if cleaned.startswith("\ufeff") else cleaned
            try:
                return json.loads(cbody), RELAXED, cleaned
            except json.JSONDecodeError as second:
                raise JsonReadError(describe(second, cbody)) from second
        raise JsonReadError(describe(first, body)) from first
    except RecursionError as exc:
        raise JsonReadError("ملف JSON متداخل بعمق أكبر مما يمكن قراءته.") from exc


def scan_spans(scan_text: str, mode: str) -> dict:
    """{path: (start, end)} لكل نص، بمواضع الملف الأصلي، لكل الأنماط الثلاثة."""
    from .json_fields_handler import scan_string_spans, _Scan
    if mode != JSONL:
        return scan_string_spans(scan_text)
    spans = {}
    for i, (off, body) in enumerate(jsonl_lines(scan_text)):
        skip = len(body) - len(body.lstrip("\ufeff"))
        sc = _Scan(body[skip:])
        sc.value("[{}]".format(i))
        for p, s, e in sc.out:
            spans[p] = (s + off + skip, e + off + skip)
    return spans


def loads_for_detect(raw: bytes):
    """بيانات JSON من بايتات الملف لكشف النمط المحفوظ — بنفس تسامح التحميل.

    الكشف كان يقبل UTF-8 القياسي فقط: ملف فيه تعليقات أو فاصلة زائدة أو بترميز UTF-16
    يقبله المعالج ويحفظ له المستخدم نمطاً، ثم لا يُطبَّق النمط عند الفتح."""
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        from file_handlers.base_handler import sniff_file_encoding
        enc, _bom = sniff_file_encoding(raw)
        text = raw.decode(enc, errors="replace")
    if text.startswith("\ufeff"):
        text = text[1:]
    try:
        return json.loads(text)
    except ValueError:
        return loads(text)[0]
