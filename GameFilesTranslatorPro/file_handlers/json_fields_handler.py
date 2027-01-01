#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
فلتر JSON هيكلي قابل للتهيئة (مثل JSON Filter في Okapi / memoQ / Trados).

يصف المستخدم مرة واحدة في «معالج الأنماط» أي الحقول نص للترجمة وأيها سياق
(اسم المتحدث) — وكل ما عداها (op_code، file_name، target_jump…) لا يظهر أصلاً
ولا يُلمس عند الحفظ.

النمط في custom_patterns.json:
    {
      "type": "json_fields",
      "name": "MAGES scenario",
      "translate": ["text", "label_text"],     # أسماء الحقول (الاسم الأخير في المسار)
      "context":   ["speaker_name"],           # تظهر بجانب النص ولا تُترجم (إلا إن كانت في translate)
      "signature": ["op_code", "args", ...],   # أسماء حقول الملف — للكشف التلقائي
      "extensions": [".json"]
    }

الحفظ: كل قيمة تُستبدل في موضعها بالضبط (بايت بايت)؛ لا بحث بالقيمة، فلا تتأثر
قيمة مطابقة في حقل آخر. باقي الملف يبقى كما هو حرفياً.
"""

from utils.errors import swallowed as _swallowed

import json
import re

from .json_handler import JsonHandler
from .filter_core import apply_spans
from .json_lenient import loads_for_detect

JSON_FIELDS_TYPE = "json_fields"


# ── ماسح JSON يحفظ موضع كل قيمة نصية ──────────────────────────────
class _Scan:
    _WS = " \t\r\n"

    def __init__(self, text):
        self.t, self.i, self.out = text, 0, []   # out: (path, start, end) لكل قيمة نصية

    def ws(self):
        t, i = self.t, self.i
        while i < len(t):
            c = t[i]
            if c in self._WS:
                i += 1
            elif t.startswith("//", i):
                j = t.find("\n", i)
                i = len(t) if j < 0 else j + 1
            elif t.startswith("/*", i):
                j = t.find("*/", i + 2)
                if j < 0:
                    raise ValueError("تعليق غير مغلق")
                i = j + 2
            else:
                break
        self.i = i

    def string(self):
        t, i = self.t, self.i
        if t[i] != '"':
            raise ValueError("متوقع \" عند الموضع %d" % i)
        j = i + 1
        while True:
            k = t.find('"', j)
            if k < 0:
                raise ValueError("نص غير مغلق")
            b, n = k - 1, 0
            while t[b] == "\\":
                n += 1
                b -= 1
            if n % 2 == 0:
                break
            j = k + 1
        self.i = k + 1
        return i, k + 1

    def value(self, path):
        self.ws()
        c = self.t[self.i]
        if c == "{":
            self.i += 1
            self.ws()
            if self.t[self.i] == "}":
                self.i += 1
                return
            while True:
                self.ws()
                ks, ke = self.string()
                key = json.loads(self.t[ks:ke])
                self.ws()
                if self.t[self.i] != ":":
                    raise ValueError("متوقع : عند الموضع %d" % self.i)
                self.i += 1
                self.value("{}.{}".format(path, key) if path else key)
                self.ws()
                c = self.t[self.i]
                self.i += 1
                if c == "}":
                    return
                if c != ",":
                    raise ValueError("متوقع , أو } عند الموضع %d" % (self.i - 1))
                self.ws()
                if self.t[self.i] == "}":          # فاصلة زائدة
                    self.i += 1
                    return
        elif c == "[":
            self.i += 1
            self.ws()
            if self.t[self.i] == "]":
                self.i += 1
                return
            n = 0
            while True:
                self.value("{}[{}]".format(path, n))
                n += 1
                self.ws()
                c = self.t[self.i]
                self.i += 1
                if c == "]":
                    return
                if c != ",":
                    raise ValueError("متوقع , أو ] عند الموضع %d" % (self.i - 1))
                self.ws()
                if self.t[self.i] == "]":
                    self.i += 1
                    return
        elif c == '"':
            s, e = self.string()
            self.out.append((path, s, e))
        else:
            m = re.compile(r"[^\s,\]\}]+").match(self.t, self.i)
            if not m:
                raise ValueError("قيمة غير مفهومة عند الموضع %d" % self.i)
            self.i = m.end()


def scan_string_spans(text: str) -> dict:
    """{path: (start, end)} لكل قيمة نصية — الموضع يشمل علامتي التنصيص."""
    sc = _Scan(text.lstrip("\ufeff"))
    off = len(text) - len(sc.t)
    sc.value("")
    return {p: (s + off, e + off) for p, s, e in sc.out}


# ── أدوات مشتركة مع المعالج ─────────────────────────────────────
def leaf_of(path: str) -> str:
    p = re.sub(r"(\[\d+\])+$", "", path or "")
    return p.rsplit(".", 1)[-1]


def collect_fields(data) -> dict:
    """{اسم الحقل: {"count", "samples", "strings", "sentences"}} لكل الحقول النصية."""
    from .code_detect import is_sentence
    out = {}

    def add(name, v):
        d = out.setdefault(name, {"count": 0, "samples": [], "strings": 0, "sentences": 0})
        d["count"] += 1
        if isinstance(v, str):
            d["strings"] += 1
            if v.strip() and len(d["samples"]) < 3 and v not in d["samples"]:
                d["samples"].append(v)
            if is_sentence(v):
                d["sentences"] += 1

    def walk(x, name):
        if isinstance(x, dict):
            for k, v in x.items():
                walk(v, k)
        elif isinstance(x, list):
            for v in x:
                walk(v, name)
        elif name is not None:
            add(name, x)

    walk(data, None)
    return out


def all_key_names(data) -> set:
    names = set()

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                names.add(k)
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(data)
    return names


def suggest_roles(fields: dict) -> dict:
    """اقتراح أولي: translate / context / ignore لكل حقل."""
    from .code_detect import is_code_key, is_context_key, looks_like_code
    roles = {}
    for name, d in fields.items():
        if not d["strings"]:
            roles[name] = "ignore"
            continue
        if is_context_key(name):
            roles[name] = "context"
        elif d["sentences"] and not is_code_key(name):
            roles[name] = "translate"
        elif d["sentences"] * 2 >= d["strings"]:
            roles[name] = "translate"
        elif d["samples"] and not is_code_key(name) and not all(looks_like_code(s) for s in d["samples"]):
            roles[name] = "translate"
        else:
            roles[name] = "ignore"
    return roles


def detect_score(pattern: dict, path: str, sample: str = "") -> float:
    """مدى تطابق ملف JSON مع النمط (0..1)."""
    exts = [e.lower() for e in (pattern.get("extensions") or [".json"])]
    if exts and not str(path).lower().endswith(tuple(exts)):
        return 0.0
    try:
        with open(path, "rb") as f:
            raw = f.read(60 * 1024 * 1024)
        data = loads_for_detect(raw)
    except Exception:
        _swallowed()
        return 0.0
    names = all_key_names(data)
    if not names & set(pattern.get("translate") or []):
        return 0.0
    sig = set(pattern.get("signature") or []) or set(pattern.get("translate") or [])
    return len(sig & names) / max(1, len(sig | names))


class JsonFieldsHandler(JsonHandler):
    KEEP_BYTES = False          # له تحميل وحفظ خاصان

    """JSON بحقول مختارة فقط — الباقي مخفي ومحمي."""

    AUTO_SKIP_CODES = False

    def __init__(self, pattern: dict | None = None):
        super().__init__()
        self.custom_pattern = pattern
        self.detected_pattern = (pattern or {}).get("name", JSON_FIELDS_TYPE)
        self.separator = ""
        self._pattern_forced = True
        self.hidden_count = 0

    def _sets(self):
        p = self.custom_pattern or {}
        return set(p.get("translate") or []), set(p.get("context") or [])

    def load(self, file_path):
        self.hidden_count = 0
        return super().load(file_path)

    def _extract(self, data, path, ctx=None):
        tr, cx = self._sets()
        if isinstance(data, dict):
            for k in sorted(cx):                          # سياق من نفس الكائن أو أعلى
                v = data.get(k)
                if isinstance(v, str) and v.strip():
                    ctx = (v.strip(), k)
                    break
            for k, v in data.items():
                cp = "{}.{}".format(path, k) if path else k
                if isinstance(v, str):
                    self._add(cp, k, v, ctx, "string", tr)
                elif isinstance(v, (dict, list)):
                    self._extract(v, cp, ctx)
        elif isinstance(data, list):
            name = leaf_of(path)
            for i, item in enumerate(data):
                cp = "{}[{}]".format(path, i)
                if isinstance(item, str):
                    self._add(cp, name, item, ctx, "array_string", tr, index=i)
                elif isinstance(item, (dict, list)):
                    self._extract(item, cp, ctx)

    def _add(self, cp, name, v, ctx, typ, tr, index=None):
        if name not in tr or not v.strip():
            self.hidden_count = getattr(self, "hidden_count", 0) + 1
            return
        # السياق يدخل في المفتاح فقط إن كان حقله «سياق فقط» (لا يُترجم) — وإلا
        # تغيّر المفتاح بعد الترجمة وضاع الربط مع التقدّم المحفوظ.
        ctx_val, ctx_key = ctx if ctx else ("", "")
        in_key = ctx_val and ctx_val != v.strip() and ctx_key not in tr
        e = {"key": "[{}] {}".format(ctx_val, cp) if in_key else cp,
             "value": self._flatten(v), "path": cp, "type": typ, "json_key": name}
        if ctx_val:
            e["context"] = ctx_val
        if index is not None:
            e["index"] = index
        self.entries.append(e)

    def save(self, file_path, entries, encoding="utf-8"):
        """استبدال كل قيمة في موضعها بالضبط؛ باقي البايتات كما هي."""
        text = self.original_content
        try:
            from . import json_lenient
            spans_by_path = json_lenient.scan_spans(
                getattr(self, "_scan_text", None) or text,
                getattr(self, "json_mode", json_lenient.JSON),
            )
        except Exception:
            _swallowed()
            return super().save(file_path, entries, encoding)
        spans = []
        for e in entries:
            orig = e.get("value", "")
            tr = e.get("translated", "") or orig
            if not tr.strip() or tr == orig or e.get("status") in ("⏭️", "skip"):
                continue
            sp = spans_by_path.get(e.get("path", ""))
            if not sp:
                continue
            try:
                raw_orig = json.loads(text[sp[0]:sp[1]])
            except ValueError:
                raw_orig = ""
            quoted = json.dumps(self._unflatten_for(tr, raw_orig), ensure_ascii=False)
            spans.append((sp[0], sp[1], quoted))
        if not spans and self.original_bytes:
            with open(file_path, "wb") as f:
                f.write(self.original_bytes)
            return
        result = apply_spans(text, spans)
        if (self.original_bytes or b"").startswith(b"\xef\xbb\xbf") and not result.startswith("\ufeff") \
                and str(encoding).lower().replace("_", "-") in ("utf-8", "utf8"):
            encoding = "utf-8-sig"
        with open(file_path, "w", encoding=encoding, errors="replace", newline="") as f:
            f.write(result)

    def get_file_info(self):
        info = super().get_file_info() if hasattr(super(), "get_file_info") else {}
        info = dict(info or {})
        info["format"] = "JSON — " + str(self.detected_pattern)
        info["hidden_fields"] = self.hidden_count
        return info

    @staticmethod
    def get_supported_extensions():
        return [".json"]
