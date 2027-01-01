#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Pattern Analyzer — كشف الأنماط الجديدة إحصائياً بدون API خارجي.

الخوارزمية:
1. تجميع السطور ذات المحتوى من الملف
2. اختبار كل regex مرشح وحساب نسبة التغطية
3. إذا نسبة ≥ 60% → نمط محتمل
4. استخراج key/value samples لتأكيد المنطق
5. إرجاع PatternSuggestion جاهزة للـ Wizard أو الحفظ المباشر
"""

import re


# ─────────────────────────────────────────────────────────
#  Candidates: أنماط مرشحة مع regex وطريقة استخراج key/value
# ─────────────────────────────────────────────────────────
CANDIDATES = [
    # XML attribute: <tag name="KEY" text="VALUE" />
    {
        "name":        "xml_attr_name_text",
        "detect":      r'<\w[\w:]*\s+\w+\s*=\s*"([^"]+)"\s+\w+\s*=\s*"([^"]*)"',
        "key_group":   1,
        "value_group": 2,
        "hint":        "XML attribute pattern",
        "rebuild_fn":  None,   # يُحسب لاحقاً
    },
    # INI/Properties: KEY = VALUE  أو  KEY=VALUE
    {
        "name":        "key_value_equal",
        "detect":      r'^([\w.\-/\\]+)\s*=\s*(.+)$',
        "key_group":   1,
        "value_group": 2,
        "hint":        "KEY = VALUE",
        "rebuild_fn":  None,
    },
    # Colon: KEY: VALUE
    {
        "name":        "key_value_colon",
        "detect":      r'^([\w.\-/ ]+?)\s*:\s*(.+)$',
        "key_group":   1,
        "value_group": 2,
        "hint":        "KEY: VALUE",
        "rebuild_fn":  None,
    },
    # Tab separated: KEY\tVALUE
    {
        "name":        "key_value_tab",
        "detect":      r'^([^\t]+)\t(.+)$',
        "key_group":   1,
        "value_group": 2,
        "hint":        "KEY[TAB]VALUE",
        "rebuild_fn":  None,
    },
    # Quoted pairs: "KEY" "VALUE"
    {
        "name":        "quoted_pairs",
        "detect":      r'^"([^"]+)"\s+"([^"]*)"',
        "key_group":   1,
        "value_group": 2,
        "hint":        '"KEY" "VALUE"',
        "rebuild_fn":  None,
    },
    # KEY="VALUE"
    {
        "name":        "key_quoted_value",
        "detect":      r'^(\w+)\s*=\s*"([^"]*)"',
        "key_group":   1,
        "value_group": 2,
        "hint":        'KEY="VALUE"',
        "rebuild_fn":  None,
    },
    # Function call: Func("KEY","VALUE")
    {
        "name":        "function_call",
        "detect":      r'[A-Za-z_]\w*\s*\(\s*"([^"]+)"\s*,\s*"([^"]*)"',
        "key_group":   1,
        "value_group": 2,
        "hint":        'Func("KEY","VALUE")',
        "rebuild_fn":  None,
    },
    # XML tag value: <KEY>VALUE</KEY>  أو  <tag id="KEY">VALUE</tag>
    {
        "name":        "xml_tag_value",
        "detect":      r'<(\w+)[^>]*>([^<]+)</\1>',
        "key_group":   1,
        "value_group": 2,
        "hint":        "<KEY>VALUE</KEY>",
        "rebuild_fn":  None,
    },
    # Pipe separated: KEY|VALUE
    {
        "name":        "pipe_separated",
        "detect":      r'^([^|]+)\|(.+)$',
        "key_group":   1,
        "value_group": 2,
        "hint":        "KEY|VALUE",
        "rebuild_fn":  None,
    },
    # Semicolon: KEY;VALUE
    {
        "name":        "semicolon_separated",
        "detect":      r'^([^;]+);(.+)$',
        "key_group":   1,
        "value_group": 2,
        "hint":        "KEY;VALUE",
        "rebuild_fn":  None,
    },
    # Localization format: [KEY]\nVALUE  (single-line approximation)
    {
        "name":        "bracket_key",
        "detect":      r'^\[([^\]]+)\]\s*=\s*(.+)$',
        "key_group":   1,
        "value_group": 2,
        "hint":        "[KEY] = VALUE",
        "rebuild_fn":  None,
    },
    # UE4 Localization: (Key="KEY",SourceString="VALUE")
    {
        "name":        "ue4_locres",
        "detect":      r'Key="([^"]+)",\s*SourceString="([^"]*)"',
        "key_group":   1,
        "value_group": 2,
        "hint":        'Key="KEY",SourceString="VALUE"',
        "rebuild_fn":  None,
    },
]

# أنماط مدمجة نتجاهلها (تُعالَج بالـ handlers الأصلية)
BUILTIN_NAMES = {
    "key_value_equal", "key_value_colon", "key_value_tab",
    "quoted_pairs", "key_quoted_value", "function_call",
}


class PatternSuggestion:
    """نتيجة التحليل الإحصائي"""

    def __init__(self, name, detect, key_group, value_group,
                 coverage, samples, hint, rebuild_template=""):
        self.name             = name
        self.detect           = detect
        self.key_group        = str(key_group)
        self.value_group      = str(value_group)
        self.coverage         = coverage        # 0.0 – 1.0
        self.samples          = samples         # [(key, value), ...]
        self.hint             = hint
        self.rebuild_template = rebuild_template

    def to_dict(self):
        return {
            "name":        self.name,
            "detect":      self.detect,
            "key_group":   self.key_group,
            "value_group": self.value_group,
            "rebuild":     self.rebuild_template,
            "priority":    1,
        }

    def __repr__(self):
        return (f"<PatternSuggestion name={self.name!r} "
                f"coverage={self.coverage:.0%} samples={len(self.samples)}>")


class PatternAnalyzer:
    """
    يحلل ملفاً نصياً ويقترح أنماطاً مناسبة.
    """

    MIN_COVERAGE   = 0.40   # نسبة السطور المتطابقة الدنيا
    SAMPLE_COUNT   = 5      # عدد الأمثلة في الاقتراح
    MAX_LINES      = 200    # أقصى سطور للتحليل

    # فواصل عامة لأي لعبة جديدة — أحرف نادراً ما تظهر في النثر العادي،
    # لذلك التغطية العالية إشارة قوية (تتفوق على تخمين regex ثابت).
    GENERIC_DELIMS = {
        "=>":  "arrow_eq",
        "->":  "arrow",
        "::":  "dbl_colon",
        "==":  "dbl_eq",
        ">>":  "dbl_gt",
        "@@":  "dbl_at",
        "###": "hash3",
        "~~":  "dbl_tilde",
        "||":  "dbl_pipe",
        "^^":  "dbl_caret",
    }

    def analyze(self, file_path: str) -> list[PatternSuggestion]:
        """
        يحلل الملف ويرجع قائمة مرتبة من PatternSuggestion.
        """
        lines = self._read_lines(file_path)
        if not lines:
            return []

        # السطور الفعّالة فقط (ليست فارغة أو تعليقات)
        active = [
            l.strip() for l in lines
            if l.strip() and not l.strip().startswith(("#", "//", ";", "--", "/*", "*"))
        ]
        if not active:
            return []

        results = []
        for cand in CANDIDATES:
            suggestion = self._test_candidate(cand, active, lines)
            if suggestion:
                results.append(suggestion)

        # كشف عام: أي فاصل جديد غير مذكور في القائمة الثابتة
        generic = self._infer_generic_delim(active)
        if generic:
            results.append(generic)

        # ترتيب: الأعلى تغطية أولاً، مع تفضيل الأنماط الجديدة
        results.sort(key=lambda s: s.coverage, reverse=True)
        return results

    def _infer_generic_delim(self, active: list[str]) -> PatternSuggestion | None:
        """
        يجرّب فواصل GENERIC_DELIMS على أول occurrence في كل سطر.
        يُرجع أفضل اقتراح (الأعلى تغطية) أو None.
        """
        best = None
        for delim, slug in self.GENERIC_DELIMS.items():
            matched = []
            for line in active:
                idx = line.find(delim)
                if idx <= 0:
                    continue
                key = line[:idx].strip().strip("\"'")
                val = line[idx + len(delim):].strip()
                if not val or not re.search(r'[^\W\d_]', val):
                    continue
                if re.search(r'[<>]', key):
                    continue
                if not key or len(key) > 80:
                    continue
                matched.append((key, val, line))

            coverage = len(matched) / len(active) if active else 0
            if coverage < self.MIN_COVERAGE or len(matched) < 3:
                continue
            if best is not None and coverage <= best.coverage:
                continue

            samples = [(k, v) for k, v, _ in matched[:self.SAMPLE_COUNT]]
            # rebuild يحافظ على المسافات الأصلية حول الفاصل
            first = matched[0][2]
            i = first.find(delim)
            left, right = first[:i], first[i + len(delim):]
            sep_left = left[len(left.rstrip()):] if left.strip() else " "
            sep_right = right[:len(right) - len(right.lstrip())] if right.strip() else " "
            if not sep_left:
                sep_left = " "
            if not sep_right:
                sep_right = " "
            rebuild = "{key}" + sep_left + delim + sep_right + "{translated}"
            best = PatternSuggestion(
                name="auto_" + slug,
                detect="^(.+?)\\s*" + re.escape(delim) + "\\s*(.+)$",
                key_group=1,
                value_group=2,
                coverage=coverage,
                samples=samples,
                hint="AUTO '{}' separator".format(delim),
                rebuild_template=rebuild,
            )
        return best

    def _read_lines(self, file_path: str) -> list[str]:
        for enc in ("utf-8", "utf-8-sig", "latin-1", "cp1252"):
            try:
                with open(file_path, "r", encoding=enc, errors="strict") as f:
                    return f.readlines()[:self.MAX_LINES]
            except (UnicodeDecodeError, LookupError):
                continue
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            return f.readlines()[:self.MAX_LINES]

    def _test_candidate(self, cand: dict, active: list[str],
                        raw_lines: list[str]) -> PatternSuggestion | None:
        rx_str = cand["detect"]
        try:
            rx = re.compile(rx_str)
        except re.error:
            return None

        key_grp = cand["key_group"]
        val_grp = cand["value_group"]

        matched = []
        for line in active:
            m = rx.search(line)
            if not m:
                continue
            try:
                key = m.group(key_grp).strip()
                val = m.group(val_grp).strip()
            except IndexError:
                continue
            # قيمة فارغة أو مجرد أرقام → تجاهل
            if not val or not re.search(r'[^\W\d_]', val):
                continue
            # key يحتوي XML tags → false positive → تجاهل
            if re.search(r'[<>]', key):
                continue
            # key أطول جداً (سطر كامل) → false positive
            if len(key) > 120:
                continue
            matched.append((key, val, line))

        coverage = len(matched) / len(active) if active else 0
        if coverage < self.MIN_COVERAGE:
            return None

        samples = [(k, v) for k, v, _ in matched[:self.SAMPLE_COUNT]]

        # بناء rebuild template تلقائياً
        rebuild = self._infer_rebuild(cand, matched[:3], rx)

        return PatternSuggestion(
            name             = cand["name"],
            detect           = rx_str,
            key_group        = key_grp,
            value_group      = val_grp,
            coverage         = coverage,
            samples          = samples,
            hint             = cand["hint"],
            rebuild_template = rebuild,
        )

    def _infer_rebuild(self, cand: dict, matched: list,
                       rx: re.Pattern) -> str:
        """
        يستنتج rebuild template من أمثلة فعلية.
        يأخذ سطراً كاملاً ويستبدل القيمة بـ {translated}.
        """
        if not matched:
            return "{key}\t{translated}"

        name = cand["name"]
        val_grp = cand["value_group"]

        # نأخذ أول مثال
        key, val, orig_line = matched[0]
        orig_stripped = orig_line.strip()

        # نبحث عن القيمة في السطر ونستبدلها بـ placeholder
        try:
            m = rx.search(orig_stripped)
            if m:
                val_start = m.start(val_grp)
                val_end   = m.end(val_grp)
                template  = (orig_stripped[:val_start] +
                             "{translated}" +
                             orig_stripped[val_end:])
                # نستبدل القيمة الفعلية للـ key بـ {key} إن وجدت
                if key and key in template:
                    template = template.replace(key, "{key}", 1)
                return template
        except (IndexError, re.error):
            pass

        # Fallback حسب النوع
        fallbacks = {
            "key_value_equal":   "{key} = {translated}",
            "key_value_colon":   "{key}: {translated}",
            "key_value_tab":     "{key}\t{translated}",
            "quoted_pairs":      '"{key}" "{translated}"',
            "key_quoted_value":  '{key}="{translated}"',
            "function_call":     'String("{key}","{translated}")',
            "xml_tag_value":     "<{key}>{translated}</{key}>",
            "pipe_separated":    "{key}|{translated}",
            "semicolon_separated": "{key};{translated}",
            "bracket_key":       "[{key}] = {translated}",
            "ue4_locres":        'Key="{key}",SourceString="{translated}"',
        }
        return fallbacks.get(name, "{key}\t{translated}")
