#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج JSON بنمط «مفتاح/قيمة»: يلتقط النصوص التي تحتاج ترجمة فقط.

المشكلة: ملفات الترجمة في الألعاب (مثل TextAsset داخل حزم .ab) تكون بالشكل
    {"Title": "en",
     "Translations": [{"Key": "$$Item.Craft.X.DisplayName$$", "Version": 1, "Value": "Runebird Sculpture"}, ...]}
والمعالج العام JsonHandler يستخرج *كل* السلاسل (Title + كل Key + كل Value) فيتضاعف الجدول
وتختلط المعرّفات التي لا تُترجم أبداً بالنصوص الحقيقية.

هذا المعالج:
  • يكتشف القوائم التي عناصرها {Key..., Value...} ويستخرج حقل القيمة فقط (المفتاح يظهر كاسم للصف).
  • لا يلمس Key / Version / Title ولا أي حقل آخر.
  • يتخطى ما لا يحتاج ترجمة: فارغ، أرقام/رموز فقط، أو وسوم/متغيرات فقط ({0}, <size=50>10</size> ...).
  • الحفظ يستبدل مواضع النصوص المترجمة داخل الملف الأصلي حرفياً (التنسيق، CRLF، BOM،
    ترتيب الحقول كلها تبقى كما هي)، ولا يعيد كتابة الملف عبر json.dump.

الأنماط:
  1) أنماط المستخدم في  json_patterns.json  بجانب main.py (تُجرَّب أولاً).
  2) كشف تلقائي احتياطي (أسماء حقول شائعة) بشرط ألا يكون في العنصر نصوص أخرى غير المفتاح والقيمة،
     حتى لا يبتلع ملفات JSON العادية فيُضيّع نصوصها.
"""

from utils.errors import swallowed as _swallowed

import json
import os
import re

from .base_handler import FileHandler
from .json_handler import JsonHandler

PATTERN_FILE = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "json_patterns.json"))
try:                                     # ملف المستخدم في مجلد بياناته (يُرحَّل من جوار البرنامج)
    from utils.app_paths import user_file as _uf
    PATTERN_FILE = _uf("json_patterns.json")
except Exception:                        # noqa: BLE001 — يبقى المسار القديم
    _swallowed()

# كشف تلقائي (صارم عمداً)
AUTO_KEY_FIELDS = ("Key", "key", "KEY", "Id", "ID", "id", "Term", "term")
AUTO_VALUE_FIELDS = ("Value", "value", "VALUE", "Translation", "translation", "Text", "text")
AUTO_MIN_ITEMS = 2
AUTO_COVERAGE = 0.9
MAX_FILE_BYTES = 300 * 1024 * 1024

_TAG_RE = re.compile(r"<[^<>\n]*>")
_VAR_RE = re.compile(r"\{[^{}\n]*\}")
_LETTER_RE = re.compile(r"[^\W\d_]")
_TOKEN_RE = re.compile(r'"(?:[^"\\]|\\.)*"|[{}\[\]:,]|[^\s{}\[\]:,"]+')


def has_translatable_letters(text: str) -> bool:
    """هل يبقى حرف بعد حذف الوسوم <...> والمتغيرات {...}؟"""
    return bool(_LETTER_RE.search(_VAR_RE.sub("", _TAG_RE.sub("", text))))


_USER_PATTERNS_CACHE: dict[str, tuple[int, int, list]] = {}
_AUTO_KEY_BYTES = tuple(f'"{k}"'.encode("ascii") for k in AUTO_KEY_FIELDS)
_AUTO_VAL_BYTES = tuple(f'"{v}"'.encode("ascii") for v in AUTO_VALUE_FIELDS)


def load_user_patterns(path: str = PATTERN_FILE) -> list:
    """أنماط المستخدم من json_patterns.json (الفاسد أو المفقود يُتجاهل بصمت)."""
    try:
        st = os.stat(path)
        mtime_ns = int(getattr(st, "st_mtime_ns", st.st_mtime * 1_000_000_000))
        size = int(st.st_size)
        cached = _USER_PATTERNS_CACHE.get(path)
        if cached is not None and cached[0] == mtime_ns and cached[1] == size:
            return cached[2]
        with open(path, "r", encoding="utf-8") as f:
            pats = json.load(f).get("patterns", [])
        res = [p for p in pats if isinstance(p, dict) and p.get("enabled", True)
               and p.get("key_field") and p.get("value_field")]
        _USER_PATTERNS_CACHE[path] = (mtime_ns, size, res)
        return res
    except Exception:
        _swallowed()
        return []


def _walk_path(data, path):
    node = data
    for p in path:
        try:
            node = node[p]
        except (KeyError, IndexError, TypeError):
            return None
    return node


def _split_path(s: str) -> tuple:
    """'A.B[2].C' → ('A','B',2,'C')   ('' → ())"""
    out = []
    for part in re.findall(r"[^.\[\]]+|\[\d+\]", s or ""):
        out.append(int(part[1:-1]) if part.startswith("[") else part)
    return tuple(out)


class JsonPatternHandler(FileHandler):
    """JSON: يستخرج حقول القيمة فقط من قوائم {Key, Value}."""

    SUPPORTED_EXTENSIONS = [".json"]

    def __init__(self):
        super().__init__()
        self.json_data = None
        self.targets: list[dict] = []        # [{path, key_field, value_field, name, skip...}]
        self.pattern_name = ""
        self.skipped = 0                     # عناصر وُجدت لكن لا تحتاج ترجمة
        self.total_items = 0

    # ── الكشف ────────────────────────────────────────────────
    @staticmethod
    def _auto_targets(data) -> list:
        """يبحث (بعمق محدود) عن قوائم عناصرها {key_field, value_field} وليس فيها نصوص أخرى."""
        found = []

        def visit(node, path, depth):
            if depth > 6:
                return
            if isinstance(node, list):
                dicts = [x for x in node if isinstance(x, dict)]
                if len(dicts) >= AUTO_MIN_ITEMS and len(dicts) >= 0.9 * len(node):
                    for vf in AUTO_VALUE_FIELDS:
                        for kf in AUTO_KEY_FIELDS:
                            if kf == vf:
                                continue
                            ok = [d for d in dicts if kf in d and isinstance(d.get(vf), str)]
                            if len(ok) < AUTO_COVERAGE * len(dicts):
                                continue
                            others = sum(1 for d in ok for k, v in d.items()
                                         if k not in (kf, vf) and isinstance(v, str))
                            if others > 0.05 * len(ok):      # نصوص أخرى → ليس جدول ترجمة صرفاً
                                continue
                            found.append({"path": path, "key_field": kf, "value_field": vf,
                                          "name": "auto", "skip_no_letters": True})
                            return
                for i, x in enumerate(node[:50]):            # عينة تكفي للكشف عن الأعشاش
                    if isinstance(x, (dict, list)):
                        visit(x, path + (i,), depth + 1)
            elif isinstance(node, dict):
                for k, v in node.items():
                    if isinstance(v, (dict, list)):
                        visit(v, path + (k,), depth + 1)

        visit(data, (), 0)
        return found

    @classmethod
    def _resolve_targets(cls, data) -> list:
        targets = []
        for p in load_user_patterns():
            path = _split_path(p.get("list_path", ""))
            lst = _walk_path(data, path)
            if not isinstance(lst, list):
                continue
            vfs = p["value_field"] if isinstance(p["value_field"], list) else [p["value_field"]]
            rx = []
            for r in p.get("skip_regex", []) or []:
                try:
                    rx.append(re.compile(r))
                except re.error:
                    pass
            for vf in vfs:
                if any(isinstance(x, dict) and isinstance(x.get(vf), str) for x in lst):
                    targets.append({"path": path, "key_field": p["key_field"], "value_field": vf,
                                    "name": p.get("name", "user"),
                                    "skip_no_letters": p.get("skip_no_letters", True),
                                    "skip_regex": rx})
        return targets or cls._auto_targets(data)

    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        try:
            if os.path.getsize(file_path) > MAX_FILE_BYTES:
                return False
            with open(file_path, "rb") as f:
                raw = f.read()
            if not load_user_patterns():
                if b"[" not in raw:
                    return False
                if not any(kb in raw for kb in _AUTO_KEY_BYTES):
                    return False
                if not any(vb in raw for vb in _AUTO_VAL_BYTES):
                    return False
            data = json.loads(raw.decode("utf-8-sig"))
        except Exception:
            _swallowed()
            return False
        return bool(cls._resolve_targets(data))

    # ── القراءة ──────────────────────────────────────────────
    def load(self, file_path: str) -> list:
        self.file_path = file_path
        self.entries, self.skipped, self.total_items = [], 0, 0
        self.load_raw(file_path)
        raw = self.original_bytes
        if raw.startswith(b"\xef\xbb\xbf"):
            self.encoding, self.has_bom = "utf-8-sig", True
        else:
            self.encoding, self.has_bom = "utf-8", False
        try:
            self.original_content = raw.decode(self.encoding)
        except UnicodeDecodeError as exc:
            raise ValueError(f"الملف ليس UTF-8 صالحاً: {exc}") from exc
        try:
            self.json_data = json.loads(self.original_content)
        except json.JSONDecodeError as exc:
            raise ValueError(f"JSON غير صالح: {exc}") from exc

        self.targets = self._resolve_targets(self.json_data)
        if not self.targets:
            raise ValueError("لا يوجد نمط «مفتاح/قيمة» في هذا JSON — استخدم معالج JSON العام.")
        self.pattern_name = ", ".join(sorted({t["name"] for t in self.targets}))

        flatten = JsonHandler._flatten
        for ti, t in enumerate(self.targets):
            lst = _walk_path(self.json_data, t["path"])
            kf, vf = t["key_field"], t["value_field"]
            base = "".join(f"[{p}]" if isinstance(p, int) else f".{p}" for p in t["path"]).lstrip(".")
            for i, item in enumerate(lst):
                if not isinstance(item, dict) or not isinstance(item.get(vf), str):
                    continue
                self.total_items += 1
                val = item[vf]
                if not self._needs_translation(val, t):
                    self.skipped += 1
                    continue
                key = item.get(kf)
                self.entries.append({
                    "key": str(key) if key not in (None, "") else f"{base}[{i}]",
                    "value": flatten(val),
                    "path": f"{base}[{i}].{vf}",
                    "type": "json_kv",
                    "raw_value": val,                # الأصل كما في الملف (قبل تسطيح \\n)
                    "target": ti,
                    "index": i,
                })
        return self.entries

    @staticmethod
    def _needs_translation(val: str, t: dict) -> bool:
        if not val.strip():
            return False
        if t.get("skip_no_letters", True) and not has_translatable_letters(val):
            return False
        return not any(r.search(val) for r in t.get("skip_regex", ()))

    # ── الحفظ (استبدال حرفي لمواضع النصوص) ───────────────────
    @staticmethod
    def _scan_spans(content: str):
        """شجرة JSON خفيفة: السلاسل = (start, end) والحاويات = dict/list، والباقي None."""
        root = holder = []
        stack = []                      # [container, pending_key]
        expect_key = False

        def put(node):
            if not stack:
                holder.append(node)
                return
            cont = stack[-1]
            if isinstance(cont[0], dict):
                cont[0][cont[1]] = node
            else:
                cont[0].append(node)

        for m in _TOKEN_RE.finditer(content):
            tok = m.group(0)
            c = tok[0]
            if c == "{":
                d = {}
                put(d); stack.append([d, None]); expect_key = True
            elif c == "[":
                l = []
                put(l); stack.append([l, None]); expect_key = False
            elif c in "}]":
                stack.pop(); expect_key = False
            elif c == ",":
                expect_key = bool(stack) and isinstance(stack[-1][0], dict)
            elif c == ":":
                expect_key = False
            elif c == '"':
                if expect_key and stack and isinstance(stack[-1][0], dict):
                    stack[-1][1] = json.loads(tok)
                else:
                    put((m.start(), m.end()))
            else:
                put(None)
        return root[0] if root else None

    def save(self, file_path: str, entries: list, encoding: str = "utf-8"):
        unflatten = JsonHandler._unflatten
        changes = {}
        for e in entries or []:
            tr = e.get("translated", "") or ""
            if tr and tr != e.get("value", "") and e.get("target") is not None:
                changes[(e["target"], e["index"])] = (e.get("raw_value", unflatten(e["value"])), tr)

        enc = encoding or "utf-8"
        if self.encoding == "utf-8-sig" and enc.lower().replace("_", "-") in ("utf-8", "utf8"):
            enc = "utf-8-sig"

        if not changes:                                   # لا ترجمة → الملف حرفياً
            with open(file_path, "wb") as f:
                f.write(self.original_bytes)
            return True

        content = self.original_content
        tree = self._scan_spans(content)
        edits = []
        for (ti, i), (orig, tr) in changes.items():
            t = self.targets[ti]
            lst = _walk_path(tree, t["path"])
            span = None
            try:
                span = lst[i][t["value_field"]]
            except (KeyError, IndexError, TypeError):
                pass
            want = orig
            if not (isinstance(span, tuple) and json.loads(content[span[0]:span[1]]) == want):
                raise ValueError(
                    f"تعذّر تحديد موضع العنصر {i} في الملف الأصلي (الملف تغيّر منذ التحميل؟).")
            edits.append((span[0], span[1], json.dumps(unflatten(tr), ensure_ascii=False)))

        edits.sort()
        out, pos = [], 0
        for s, e_, new in edits:
            out.append(content[pos:s]); out.append(new); pos = e_
        out.append(content[pos:])
        data = "".join(out)
        try:
            data.encode(enc)
        except (UnicodeEncodeError, LookupError):
            enc = "utf-8"
        with open(file_path, "w", encoding=enc, errors="strict", newline="") as f:
            f.write(data)
        return True

    # ── معلومات ──────────────────────────────────────────────
    def get_file_info(self) -> dict:
        return {
            "format": f"JSON Key/Value ({self.pattern_name or 'auto'})",
            "encoding": self.encoding,
            "total_entries": len(self.entries),
            "skipped_no_translation": self.skipped,
            "file_size": os.path.getsize(self.file_path) if self.file_path else 0,
        }

    @staticmethod
    def get_supported_extensions() -> list:
        return [".json"]
