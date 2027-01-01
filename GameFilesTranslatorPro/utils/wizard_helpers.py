#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""منطق مساعد لمعالج الأنماط (بلا Qt): كشف الترميز ونوع الملف وتوليد التعبير وبناء نموذج XML."""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

from collections import Counter
import os
import re

from file_handlers.filter_core import (
    ESCAPE_NONE,
    ESCAPE_BACKSLASH,
    ESCAPE_DOUBLE,
    ESCAPE_XML,
    detect_quote_context,
    value_regex_for,
)
from file_handlers.xml_structural_handler import parse_tree

XML_EXTS = {".xml", ".mxml", ".exml", ".fxml", ".resx", ".resw", ".xliff", ".xlf", ".tmx"}


def _sniff_encoding(raw, truncated=False):
    """ترميز ملف نصي — مثل معالج الملفات عند التحميل، فيرى المعالج النص نفسه.

    BOM ⇒ UTF-16/UTF-8 · UTF-8 صارم · ثم chardet (Shift-JIS / GBK / Big5 / EUC-KR / cp1252 …
    بالمجموعة الأوسع cp932 / GB18030 …) · ثم cp1252.
    كان يقفز من UTF-8 إلى cp1252 مباشرة فيظهر النص الياباني والصيني رموزاً مشوّهة."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return "utf-16"
    from file_handlers.base_handler import decodes_cleanly, sniff_legacy_encoding
    # القراءة المحدودة قد تقطع حرفاً متعدد البايتات في آخرها
    if decodes_cleanly(raw, "utf-8", partial=truncated):
        return "utf-8-sig"
    try:
        return sniff_legacy_encoding(raw[:10000]) or "cp1252"
    except Exception:
        _swallowed()
        return "cp1252"


def _read_text(path, limit=None):
    """نص الملف كما يقرؤه تحميل الملفات — المعالج يعرض ما ستعرضه النافذة الرئيسية.

    كان له كشف ترميز خاص به: ملف cp1251 يظهر هنا حروفاً مشوّهة و UTF-16 بلا BOM يظهر
    وبعد كل حرف NUL، مع أن النافذة الرئيسية تقرؤهما صحيحاً."""
    if not limit:
        from file_handlers.base_handler import read_text_file
        return read_text_file(path)
    with open(path, "rb") as f:
        raw = f.read(limit)
    truncated = len(raw) >= limit
    from file_handlers.base_handler import sniff_utf16_no_bom
    enc = sniff_utf16_no_bom(raw) if raw[:2] not in (b"\xff\xfe", b"\xfe\xff") else None
    if enc:
        return raw[:len(raw) - (len(raw) % 2)].decode(enc, errors="ignore")
    enc = _sniff_encoding(raw, truncated=truncated)
    for e in (enc, "cp1252", "latin-1"):
        try:
            # القراءة المقطوعة: الحرف المبتور في الآخر فقط يُهمَل
            return raw.decode(e, errors="ignore" if (truncated and e == enc) else "strict")
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def looks_like_tree(path):
    """YAML / CSV — تُعرَّف بالمثال."""
    return bool(path) and os.path.splitext(path)[1].lower() in (".yaml", ".yml", ".csv", ".tsv")


def looks_like_json(path):
    if not path or not os.path.exists(path):
        return False
    if os.path.splitext(path)[1].lower() == ".json":
        return True
    try:
        head = _read_text(path, 2048).lstrip()
        return head[:1] in ("{", "[") and not head.startswith("[[")
    except Exception:
        _swallowed()
        return False


def looks_like_xml(path):
    if not path or not os.path.exists(path):
        return False
    if os.path.splitext(path)[1].lower() in XML_EXTS:
        return True
    try:
        head = _read_text(path, 4096).lstrip()
        return head.startswith("<") or "<?xml" in head[:200]
    except Exception:
        _swallowed()
        return False


# ══════════════════════════════════════════════════════════════════
#  توليد تعبير الكشف (الوضع النصّي)
# ══════════════════════════════════════════════════════════════════
def _gen_ws(s, relaxed=False):
    """
    يهرّب نصاً ثابتاً ويجعل المسافات فيه مرنة: \\s+ إذا كانت فاصلاً حقيقياً
    (بين كلمتين، أو هي كل الفاصل مثل التبويب)، و \\s* حول الرموز مثل = و :
    relaxed: الكلمات والأرقام الثابتة تصبح عامة (\\d+ / \\w+) وتبقى الرموز الفاصلة حرفية.
    """
    if s and s.isspace():
        return r"\s+"
    toks = [t for t in re.split(r"(\s+)", s) if t]
    out = []
    for i, tok in enumerate(toks):
        if tok.isspace():
            prev = toks[i - 1] if i > 0 else ""
            nxt = toks[i + 1] if i + 1 < len(toks) else ""
            word = bool(prev) and bool(nxt) and (prev[-1].isalnum() or prev[-1] == "_") \
                and (nxt[0].isalnum() or nxt[0] == "_")
            out.append(r"\s+" if word else r"\s*")
        elif relaxed:
            for part in re.findall(r"\w+|\W+", tok):
                if part[0].isalnum() or part[0] == "_":
                    out.append(r"\d+" if part.isdigit() else r"\w+")
                else:
                    out.append(re.escape(part))
        else:
            out.append(re.escape(tok))
    return "".join(out)


def _count_matches(detect, lines, cap=5000):
    try:
        rx = re.compile(detect)
    except re.error:
        return 0
    return sum(1 for l in lines[:cap] if rx.search(l.strip()))


def _prefers_doubled_quotes(lines, quote, cap=5000):
    """CSV وما شابه: العلامة داخل النص تُكتب مضاعفة "" لا ‎\\"‎."""
    q = re.escape(quote)
    doubled = re.compile(r"[^\s,;=:(\[{" + q + r"]" + q + q + r"|" + q + q + r"[^\s,;)\]}" + q + r"]")
    escaped = re.compile(r"\\" + q)
    n_d = n_e = 0
    for l in lines[:cap]:
        if doubled.search(l):
            n_d += 1
        if escaped.search(l):
            n_e += 1
    return n_d > 0 and n_e == 0


def generate_text_pattern(line, key, value, key_pos=None, value_pos=None, lines=None):
    """
    من سطر مثال + المفتاح + النص ← dict فيه:
      detect, key_group, value_group, escape, quote, rebuild
    أو None إذا تعذّر.

    key_pos / value_pos: موضع التظليل داخل السطر (إن عُرف) — حين يتكرر النص في السطر
    (مثل MSG_Hello=Hello) يُؤخذ الموضع الذي ظلّله المستخدم لا أول ظهور.
    lines: أسطر الملف (اختياري) لاختيار الصيغة التي تغطي الملف:
      • الأجزاء الثابتة في سطر المثال (رقم السطر، علامة في آخره) تُعمَّم إذا كان
        النمط الحرفي لا يطابق إلا سطر المثال نفسه.
      • علامة الاقتباس المضاعفة "" (CSV) تُكشف من الملف.
    النتيجة تحمل أيضاً «note» إن وُجد ما يستحق التنبيه.
    """
    if not line or not value or value not in line:
        return None

    def _at(text, pos):
        return pos is not None and 0 <= pos <= len(line) and line[pos:pos + len(text)] == text

    ki = -1
    if key:
        ki = key_pos if _at(key, key_pos) else line.find(key)
    if _at(value, value_pos):
        vi = value_pos
    else:
        vi = line.find(value)
        if ki >= 0 and ki <= vi < ki + len(key):
            # أول ظهور للنص يقع داخل المفتاح ⇒ النص المقصود هو الظهور التالي بعده
            nxt = line.find(value, ki + len(key))
            if nxt >= 0:
                vi = nxt
    if ki >= 0 and not (ki + len(key) <= vi or vi + len(value) <= ki):
        ki = -1                        # المفتاح والنص متداخلان ⇒ بلا مفتاح
    ve = vi + len(value)
    quote, is_xml = detect_quote_context(line, vi, ve)
    mode = ESCAPE_XML if is_xml else ESCAPE_BACKSLASH if quote else ESCAPE_NONE
    if mode == ESCAPE_BACKSLASH and lines and _prefers_doubled_quotes(lines, quote):
        mode = ESCAPE_DOUBLE
    val_rx = value_regex_for(mode, quote) if quote else r"(.*?)"

    def key_rx(k_start, k_end, last=False):
        q, _x = detect_quote_context(line, k_start, k_end)
        if q:
            return "([^" + re.escape(q) + "]*)"
        if last:                       # المفتاح آخر السطر: جشِع حتى لا يُقطع
            return r"(\S+)"
        return r"(.+?)" if " " in line[k_start:k_end] else r"(\S+?)"

    stripped_lead = len(line) - len(line.lstrip())

    def build(relaxed):
        ws = lambda s: _gen_ws(s, relaxed)       # noqa: E731
        if ki < 0:
            prefix, suffix = line[stripped_lead:vi], line[ve:]
            detect = "^" + ws(prefix) + val_rx
            detect += (re.escape(quote) + r".*$") if quote else (ws(suffix.rstrip()) + r"\s*$")
            return detect, 0, 1, line[:vi] + "{translated}" + line[ve:]
        ke = ki + len(key)
        if ki < vi:
            prefix, between = line[stripped_lead:ki], line[ke:vi]
            detect = "^" + ws(prefix) + key_rx(ki, ke) + ws(between) + val_rx
            detect += (re.escape(quote) + r".*$") if quote else (ws(line[ve:].rstrip()) + r"\s*$")
            return detect, 1, 2, line[:ki] + "{key}" + line[ke:vi] + "{translated}" + line[ve:]
        prefix, between = line[stripped_lead:vi], line[ve:ki]
        if quote:
            between = between[1:] if between.startswith(quote) else between
            detect = "^" + ws(prefix) + val_rx + re.escape(quote) + ws(between) + key_rx(ki, ke, True) + r".*$"
        else:
            detect = "^" + ws(prefix) + val_rx + ws(between) + key_rx(ki, ke, True) + r".*$"
        return detect, 2, 1, line[:vi] + "{translated}" + line[ve:ki] + "{key}" + line[ke:]

    def ok(detect, vg):
        try:
            m = re.search(detect, line.strip())
        except re.error:
            return False
        # النمط يجب أن يلتقط من سطر المثال النص الذي ظلّله المستخدم نفسه
        return bool(m) and m.group(vg) == value

    detect, kg, vg, rebuild = build(False)
    if not ok(detect, vg):
        try:
            if not re.search(detect, line.strip()):
                return None
        except re.error:
            return None
    note = ""
    if lines:
        exact_n = _count_matches(detect, lines)
        r_detect, r_kg, r_vg, _r = build(True)
        if r_detect != detect and ok(r_detect, r_vg):
            relaxed_n = _count_matches(r_detect, lines)
            if exact_n <= 1 < relaxed_n:
                # النمط الحرفي لا يطابق إلا سطر المثال: الأجزاء الثابتة فيه (رقم، علامة) متغيّرة في الملف
                detect, kg, vg = r_detect, r_kg, r_vg
                note = ("عُمّمت الأجزاء المتغيّرة في سطر المثال (أرقام/كلمات ثابتة) "
                        "فصار النمط يطابق {:,} سطراً بدل سطر واحد.".format(relaxed_n))
            elif relaxed_n >= 2 * max(exact_n, 1) and relaxed_n - exact_n >= 2:
                note = ("النمط يطابق {:,} سطراً، وهناك {:,} سطراً آخر بالشكل نفسه تختلف فيه الأجزاء "
                        "الثابتة. إن كانت نصوصاً أيضاً فاستبدل الجزء الثابت في التعبير بـ \\w+ ."
                        .format(exact_n, relaxed_n - exact_n))
    out = {"detect": detect, "key_group": str(kg), "value_group": str(vg),
           "escape": mode, "quote": quote or '"', "rebuild": rebuild.strip()}
    if note:
        out["note"] = note
    return out


# ══════════════════════════════════════════════════════════════════
#  فحص تعبير النمط النصّي قبل استعماله
# ══════════════════════════════════════════════════════════════════
def _regex_parser():
    try:
        return re._parser, re._constants          # Python ≥ 3.11
    except AttributeError:                        # pragma: no cover
        import sre_parse
        import sre_constants
        return sre_parse, sre_constants


def regex_backtracking_risk(rx: str) -> bool:
    """تكرار غير محدود جسمه كله تكرار غير محدود — مثل ‎(a+)+‎ و ‎(.*)*‎ و ‎((a+)+)+‎.

    هذا الشكل يجعل المطابقة أُسّية على سطر طويل لا يطابق فيتجمّد البرنامج، ومحرك re
    لا يقبل مهلة. الفحص شكلي: يلتقط الحالة الشائعة لا كل تعبير بطيء."""
    try:
        parser, const = _regex_parser()
        tree = parser.parse(rx)
    except Exception:
        return False
    repeats = {const.MAX_REPEAT, const.MIN_REPEAT}
    if hasattr(const, "POSSESSIVE_REPEAT"):
        repeats.add(const.POSSESSIVE_REPEAT)
    big = 64

    def sole_repeat(seq):
        """هل التسلسل (بعد فكّ الأقواس) عنصر واحد هو تكرار غير محدود؟"""
        items = list(seq)
        while len(items) == 1 and items[0][0] == const.SUBPATTERN:
            items = list(items[0][1][-1])
        if len(items) != 1:
            return False
        op, av = items[0]
        if op in repeats:
            return av[1] == const.MAXREPEAT or av[1] >= big
        if op == const.BRANCH:
            return any(sole_repeat(b) for b in av[1])
        return False

    def walk(seq):
        for op, av in seq:
            if op in repeats:
                lo, hi, body = av
                if (hi == const.MAXREPEAT or hi >= big) and sole_repeat(body):
                    return True
                if walk(body):
                    return True
            elif op == const.SUBPATTERN:
                if walk(av[-1]):
                    return True
            elif op == const.BRANCH:
                if any(walk(b) for b in av[1]):
                    return True
            elif op in (const.ASSERT, const.ASSERT_NOT):
                if walk(av[1]):
                    return True
        return False

    return walk(tree)


def text_pattern_problem(pattern: dict) -> str:
    """رسالة عربية إن كان النمط النصّي لا يصلح للاستعمال، وإلا نص فارغ.

    يُستعمل في المعالج (المعاينة والتحقق والحفظ) وعند الاستيراد وعند كشف النمط،
    فلا يمرّ نمط يستخرج نصوصاً فارغة أو يكتب في غير موضع النص أو يجمّد البرنامج."""
    rx = (pattern or {}).get("detect", "")
    if not rx or not str(rx).strip():
        return "لا يوجد تعبير كشف."
    try:
        comp = re.compile(rx)
    except re.error as exc:
        return "تعبير الكشف غير صالح: {}".format(exc)
    except Exception as exc:                       # RecursionError / OverflowError
        return "تعذّرت قراءة تعبير الكشف: {}".format(exc)
    try:
        kg = int(pattern.get("key_group", 1))
        vg = int(pattern.get("value_group", 2))
    except (TypeError, ValueError):
        return "رقم مجموعة المفتاح أو النص ليس عدداً."
    n = comp.groups
    if n == 0:
        return ("التعبير بلا أقواس التقاط ( ) — ضع النص المراد ترجمته بين قوسين "
                "حتى يعرف البرنامج موضعه.")
    if vg < 1 or vg > n:
        return "«مجموعة النص» = {} لكن التعبير فيه {} مجموعة فقط.".format(vg, n)
    if kg < 0 or kg > n:
        return "«مجموعة المفتاح» = {} لكن التعبير فيه {} مجموعة فقط (0 = بلا مفتاح).".format(kg, n)
    if kg == vg:
        return "المفتاح والنص يشيران إلى المجموعة نفسها ({}) — اجعل المفتاح 0 إن لم يكن للسطر مفتاح.".format(vg)
    if regex_backtracking_risk(rx):
        return ("التعبير فيه تكرار داخل تكرار مثل ‎(a+)+‎ أو ‎(.*)*‎ — هذا الشكل يجمّد البرنامج "
                "على الأسطر الطويلة. احذف علامة التكرار الخارجية أو الداخلية.")
    return ""


# ══════════════════════════════════════════════════════════════════
#  أدوات الوضع الهيكلي
# ══════════════════════════════════════════════════════════════════
def _el_label(el, text, width=110):
    attrs = el.attrs(text)
    parts = " ".join(f'{k}="{v[0]}"' for k, v in attrs.items())
    s = f"<{el.tag}{(' ' + parts) if parts else ''}{'/' if el.sc else ''}>"
    if not el.sc and not el.children:
        inner = text[el.cs:el.ce].strip()
        if inner:
            s += "  " + inner[:60]
    return s if len(s) <= width else s[:width - 1] + "…"


class _XmlModel:
    """شجرة الملف + إحصاءات لاختيار سمات التمييز تلقائياً."""

    def __init__(self, text):
        self.text = text
        self.roots, self.els = parse_tree(text)
        self.parent = {}
        stack = [(r, None) for r in self.roots]
        while stack:
            el, par = stack.pop()
            self.parent[id(el)] = par
            stack.extend((c, el) for c in el.children)
        self.counts = Counter()
        for el in self.els:
            for k, v in el.attrs(text).items():
                self.counts[(el.tag, k, v[0])] += 1

    def record_step(self, el):
        attrs = el.attrs(self.text)
        cnts = {k: self.counts[(el.tag, k, v[0])] for k, v in attrs.items()}
        top = max(cnts.values()) if cnts else 0
        # القيمة الفارغة لا تصلح معرّفاً (value="" تتغيّر بعد الترجمة)
        keep = {k: attrs[k][0] for k, c in cnts.items()
                if attrs[k][0] != "" and c >= max(2, 0.3 * top)}
        return {"tag": el.tag, "attrs": keep}

    def child_step(self, el, n_records):
        attrs = el.attrs(self.text)
        need = max(2, 0.5 * n_records) if n_records > 1 else 1
        keep = {k: v[0] for k, v in attrs.items()
                if v[0] != "" and self.counts[(el.tag, k, v[0])] >= need}
        return {"tag": el.tag, "attrs": keep}

    def path_from(self, record_step, el, n_records):
        """مسار من السجل إلى العنصر، أو None إذا لم يكن داخل سجل."""
        from file_handlers.xml_structural_handler import _match
        chain = []
        cur = el
        while cur is not None:
            if _match(cur, self.text, record_step):
                return [self.child_step(c, n_records) for c in reversed(chain)]
            chain.append(cur)
            cur = self.parent.get(id(cur))
        return None
