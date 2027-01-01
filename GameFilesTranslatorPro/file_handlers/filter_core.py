#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
نواة «المرشّحات القابلة للإعداد» — مشتركة بين:
  • النمط النصّي (Regex) في TxtHandler
  • النمط الهيكلي (XML) في XmlStructuralHandler

الفكرة مأخوذة من Okapi / memoQ / Trados:
  1) الاستبدال في الموضع: لا يتغيّر من الملف إلا موضع النص المترجَم،
     وكل ما عداه يبقى حرفاً بحرف (Skeleton).
  2) الهروب (Escaping) حسب سياق القيمة: اقتباس مزدوج/مفرد، XML...
  3) التحقق بالرجوع (Round-trip): حفظ بلا ترجمة = الأصل تماماً،
     وحفظ بترجمة تجريبية ثم إعادة القراءة = نفس السجلات والنصوص.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import html
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field

# ══════════════════════════════════════════════════════════════
#  1) الاستبدال في الموضع
# ══════════════════════════════════════════════════════════════

def apply_spans(text: str, spans) -> str:
    """
    يطبّق قائمة استبدالات (start, end, new_text) على النص.
    يسمح بالإدراج (start == end) — ضروري لحقل هدف فارغ مثل value="".
    المواضع المتداخلة تُتجاهل (الأولى تفوز) بدل إفساد الملف.
    """
    items = sorted(((int(s), int(e), t) for s, e, t in spans), key=lambda x: (x[0], x[1]))
    out, pos = [], 0
    n = len(text)
    for s, e, t in items:
        if s < pos or s < 0 or e < s or e > n:
            continue
        out.append(text[pos:s])
        out.append(t)
        pos = e
    out.append(text[pos:])
    return "".join(out)


# ══════════════════════════════════════════════════════════════
#  2) الهروب حسب السياق
# ══════════════════════════════════════════════════════════════
ESCAPE_NONE      = "none"        # بلا هروب
ESCAPE_BACKSLASH = "backslash"   # "..." مع \"  (ini / lua / cfg / C-like)
ESCAPE_XML       = "xml"         # قيمة خاصية XML: &quot; &lt; &amp; ...
ESCAPE_DOUBLE    = "double"      # CSV: "" داخل "..."
ESCAPE_AUTO      = "auto"        # الأنماط القديمة: يُستنتج من سياق كل سطر

ESCAPE_LABELS = {
    ESCAPE_NONE:      "بلا هروب",
    ESCAPE_BACKSLASH: "شرطة مائلة  \\\"",
    ESCAPE_XML:       "رموز XML  &quot;",
    ESCAPE_DOUBLE:    "مضاعفة  \"\"",
    ESCAPE_AUTO:      "تلقائي حسب السطر",
}


def detect_quote_context(line: str, start: int, end: int):
    """
    ينظر حول موضع القيمة: هل هي محاطة باقتباس؟ وهل السياق XML؟
    يرجع (quote, looks_xml) — quote = '"' أو "'" أو "".
    """
    before = line[start - 1] if start > 0 else ""
    after  = line[end] if end < len(line) else ""
    quote = before if before in ("\"", "'") and after == before else ""
    looks_xml = bool(quote) and bool(re.search(r"<[\w:.-]+[^<>]*=\s*$", line[:start - 1]))
    return quote, looks_xml


def _escape_unescaped(text: str, quote: str) -> str:
    """يهرّب علامة الاقتباس غير المهرَّبة فقط (لا يضاعف \\\" الموجودة)."""
    if not quote:
        return text
    return re.sub(r'(?<!\\)((?:\\\\)*)' + re.escape(quote), lambda m: m.group(1) + "\\" + quote, text)


def encode_value(text: str, mode: str, quote: str = '"', context=None) -> str:
    """
    يحوّل نص الترجمة إلى الشكل الذي يُكتب في الملف.
    context = (line, start, end) — مطلوب فقط للوضع التلقائي.
    """
    if mode == ESCAPE_XML:
        s = (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                 .replace("\r", "&#xD;").replace("\n", "&#xA;").replace("\t", "&#x9;"))
        if quote == "'":
            return s.replace("'", "&apos;")
        return s.replace('"', "&quot;")
    if mode == ESCAPE_BACKSLASH:
        return _escape_unescaped(text, quote or '"')
    if mode == ESCAPE_DOUBLE:
        q = quote or '"'
        return text.replace(q, q + q)
    if mode == ESCAPE_AUTO and context is not None:
        # آمن للأنماط القديمة: نعالج فقط ما يكسر الملف يقيناً — علامة
        # الاقتباس المحيطة بالقيمة — دون لمس & أو \\n التي قد ينسخها المترجم حرفياً.
        line, s, e = context
        q, looks_xml = detect_quote_context(line, s, e)
        if not q:
            return text
        if looks_xml:
            return text.replace(q, "&quot;" if q == '"' else "&apos;")
        return _escape_unescaped(text, q)
    return text


def decode_value(raw: str, mode: str, quote: str = '"') -> str:
    """يحوّل القيمة المقروءة من الملف إلى ما يراه المترجم."""
    if mode == ESCAPE_XML:
        return html.unescape(raw)
    if mode == ESCAPE_DOUBLE:
        q = quote or '"'
        return raw.replace(q + q, q)
    # backslash / none / auto: نعرض كما هو (مثل \\n الحرفي في بقية البرنامج)
    return raw


def value_regex_for(mode: str, quote: str = '"') -> str:
    """تعبير القيمة المناسب لوضع الهروب (يقبل الاقتباس المهرَّب)."""
    q = re.escape(quote or '"')
    if mode == ESCAPE_BACKSLASH:
        return r'((?:[^' + q + r'\\\n]|\\.)*)'
    if mode == ESCAPE_DOUBLE:
        return r'((?:[^' + q + r'\n]|' + q + q + r')*)'
    if mode == ESCAPE_XML:
        return r'([^' + q + r'<\n]*)'
    return r'(.+?)'


# ══════════════════════════════════════════════════════════════
#  3) التحقق بالرجوع (Round-trip)
# ══════════════════════════════════════════════════════════════
PSEUDO_PREFIX = "تجربة "


def pseudo_translate(value: str, with_quote: str = "") -> str:
    """
    ترجمة تجريبية تحافظ على الرموز: نضيف بادئة عربية فقط، ونُدخل علامة
    الاقتباس (إن طُلب) لاختبار الهروب.
    """
    extra = f" {with_quote}ق{with_quote}" if with_quote else ""
    return PSEUDO_PREFIX + value + extra


@dataclass
class RoundTripReport:
    ok: bool = True
    identical_without_translation: bool = False
    entries: int = 0
    checked: int = 0
    problems: list = field(default_factory=list)
    diff_hint: str = ""
    notes: list = field(default_factory=list)      # معلومات لا تُفشل التحقق

    def summary_ar(self) -> str:
        if self.entries == 0:
            return "لم يُستخرج أي نص من الملف بهذا النمط."
        lines = []
        lines.append(("✔ " if self.identical_without_translation else "✘ ")
                     + ("الحفظ بلا ترجمة يطابق الأصل حرفاً بحرف."
                        if self.identical_without_translation
                        else "الحفظ بلا ترجمة غيّر الملف!"))
        if self.checked:
            bad = len(self.problems)
            lines.append(("✔ " if not bad else "✘ ")
                         + f"الترجمة التجريبية: {self.checked - bad:,} من {self.checked:,} عادت سليمة بعد إعادة القراءة.")
        for p in self.problems[:5]:
            lines.append("   • " + p)
        if self.diff_hint:
            lines.append("   • أول اختلاف: " + self.diff_hint)
        for n in self.notes:
            lines.append("ℹ " + n)
        return "\n".join(lines)


def _first_diff(a: bytes, b: bytes) -> str:
    n = min(len(a), len(b))
    i = next((k for k in range(n) if a[k] != b[k]), n)
    if i == n and len(a) == len(b):
        return ""
    ctx_a = a[max(0, i - 20):i + 30].decode("utf-8", "replace")
    ctx_b = b[max(0, i - 20):i + 30].decode("utf-8", "replace")
    return f"عند البايت {i:,}: «{ctx_a}» ← «{ctx_b}»"


def round_trip_check(make_handler, path: str, quote_probe: str = "",
                     max_checked: int = 2000) -> RoundTripReport:
    """
    make_handler: دالة بلا وسائط ترجع معالجاً مضبوطاً على النمط (غير محمَّل).
    1) تحميل → حفظ بلا ترجمة → مقارنة بايت ببايت مع الأصل.
    2) ترجمة تجريبية لكل السجلات → حفظ → إعادة تحميل بنفس النمط →
       نفس العدد، نفس المفاتيح، والترجمة تُقرأ كما كُتبت.
    لا يلمس الملف الأصلي (يعمل على نسخ مؤقتة).
    """
    rep = RoundTripReport()
    tmpdir = tempfile.mkdtemp(prefix="gtp_rt_")
    try:
        ext = os.path.splitext(path)[1]
        src = os.path.join(tmpdir, "source" + ext)
        shutil.copyfile(path, src)
        with open(src, "rb") as f:
            original = f.read()

        h = make_handler()
        entries = h.load(src) or []
        rep.entries = len(entries)
        if not entries:
            rep.ok = False
            rep.problems.append("لم يُستخرج أي سجل.")
            return rep
        enc = getattr(h, "encoding", "utf-8") or "utf-8"

        # ── (1) بلا ترجمة ───────────────────────────────────────
        out1 = os.path.join(tmpdir, "same" + ext)
        # السجلات كما قُرئت تماماً (المعالج الهيكلي يقرأ الهدف الموجود في
        # "translated" ولا يعيد كتابته ما دام لم يتغيّر).
        blank = [dict(e) for e in entries]
        h.save(out1, blank, enc)
        with open(out1, "rb") as f:
            same = f.read()
        rep.identical_without_translation = (same == original)
        if not rep.identical_without_translation:
            rep.ok = False
            rep.diff_hint = _first_diff(original, same)

        # ── (2) ترجمة تجريبية ───────────────────────────────────
        out2 = os.path.join(tmpdir, "pseudo" + ext)
        work = []
        expected = {}
        fit = getattr(h, "fit_translation", None)    # معالجات المكان الثابت (الثنائي) تقصّ التجربة
        for i, e in enumerate(entries):
            e2 = dict(e)
            if i < max_checked and str(e.get("value", "")).strip() and not e.get("skip_translate"):
                e2["translated"] = pseudo_translate(str(e.get("value", "")), quote_probe)
                if fit:
                    e2["translated"] = fit(e, e2["translated"])
                expected[i] = e2["translated"]
            work.append(e2)
        if not expected:
            # كل ما استُخرج فارغ: لا شيء يُترجم، والحفظ لا يُختبر — نمط كهذا ليس «ناجحاً»
            rep.ok = False
            rep.problems.append("كل النصوص المستخرجة فارغة ({:,} سجل) — رقم «مجموعة النص» لا يشير "
                                "إلى موضع النص في التعبير.".format(len(entries)))
            return rep
        # الترميز القديم (Shift-JIS / cp1251 …) لا يحمل العربية: الحفظ الفعلي يتحول إلى UTF-8
        # مع تنبيه. التحقق يفعل المثل بدل أن يكتب &#1578; ثم يُعلن فشل نمط سليم.
        enc2 = enc
        if not getattr(h, "binary_output", False):
            try:
                "".join(expected.values()).encode(enc)
            except (UnicodeEncodeError, LookupError):
                enc2 = "utf-8"
                rep.notes.append("ترميز الملف ({}) لا يحمل العربية — الملف المترجم سيُحفظ UTF-8 "
                                 "(تأكد أن اللعبة تقرأ UTF-8).".format(str(enc).upper()))
        h.save(out2, work, enc2)

        h2 = make_handler()
        if getattr(h, "writes_elsewhere", False):      # الترجمة في خانة لغة أخرى (json_paths)
            h2.read_written = True
        again = h2.load(out2) or []
        rep.checked = len(expected)
        if len(again) != len(entries):
            rep.ok = False
            rep.problems.append(f"عدد السجلات تغيّر بعد الحفظ: {len(entries):,} ← {len(again):,}")
        expect_fn = getattr(h2, "expected_readback", None)
        for i, want in expected.items():
            if i >= len(again):
                break
            got_e = again[i]
            if str(got_e.get("key", "")) != str(entries[i].get("key", "")):
                rep.problems.append(f"السجل {i + 1}: المفتاح تغيّر «{entries[i].get('key', '')}» ← «{got_e.get('key', '')}»")
                continue
            target = expect_fn(entries[i], want) if expect_fn else want
            got = got_e.get("translated") or got_e.get("value", "")
            # Preserve legacy comparisons for other handlers. Field-role and
            # function-call values have exact boundaries, so whitespace matters.
            exact = ('text_fields' in (entries[i].get('_custom_pattern') or {})
                     or entries[i].get('type') == 'function_call')
            actual, wanted = str(got), str(target)
            if (actual != wanted if exact else actual.strip() != wanted.strip()):
                rep.problems.append(f"السجل {i + 1}: كُتب «{target[:40]}» وقُرئ «{str(got)[:40]}»")
        if rep.problems:
            rep.ok = False
        return rep
    except Exception as exc:  # التحقق لا يجب أن يُسقط الواجهة
        _swallowed()
        rep.ok = False
        rep.problems.append(f"خطأ أثناء التحقق: {exc}")
        return rep
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
