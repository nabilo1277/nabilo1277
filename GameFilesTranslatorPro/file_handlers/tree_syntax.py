# -*- coding: utf-8 -*-
"""
صيغ «بالمثال» غير JSON: YAML و CSV — بلا Qt.

الفكرة: كل صيغة تُقرأ إلى *الشكل نفسه* الذي يُنتجه ماسح JSON في json_paths_handler:
  scalars    = [Scalar(path, kind, start, end, value)]   (الموضع داخل النص — للاستبدال الدقيق)
  containers = {path: ("dict", keys) | ("list", n, kinds)}
فيعمل التعميم والاقتراحات والمعاينة والحفظ كما هي دون تكرار.

  YAML ← PyYAML compose (مواضع كل عقدة)؛ المسارات مثل JSON: ‎dialogs[*].text‎
  CSV  ← قارئ RFC-4180 يحفظ موضع كل خانة؛ كل صف كائن مفاتيحه أسماء الأعمدة:
         ‎[*].English‎ (بلا صف عناوين: ‎[*].col3‎)

الحفظ يستبدل نص القيمة فقط بالأسلوب نفسه (تنصيص، أسطر …) ويُبقي كل ما عداه بايتاً ببايت،
ثم يُعاد قراءة الناتج والتحقق من كل قيمة قبل الكتابة.
"""
from __future__ import annotations

from utils.errors import swallowed as _swallowed

import json
import os
import re

JSON, YAML, CSV = "json", "yaml", "csv"
SYNTAX_LABELS = {JSON: "JSON", YAML: "YAML", CSV: "CSV"}
SYNTAX_EXTS = {JSON: (".json",), YAML: (".yaml", ".yml"), CSV: (".csv", ".tsv")}


def syntax_of(path: str) -> str:
    ext = os.path.splitext(str(path or ""))[1].lower()
    for syn, exts in SYNTAX_EXTS.items():
        if ext in exts:
            return syn
    return JSON


def _scalar_cls():
    from file_handlers.json_paths_handler import Scalar
    return Scalar


# ══════════════════════════════════════════════════════════════════
#  فكّ الترميز (YAML / CSV قد تكون UTF-16 أو ترميزاً قديماً)
# ══════════════════════════════════════════════════════════════════
def decode_text(raw: bytes, syntax: str):
    """(النص، الترميز، BOM؟). JSON: UTF-8 فقط كما كان."""
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8"), "utf-8-sig", True
    if syntax == JSON:
        return raw.decode("utf-8"), "utf-8", False
    if raw[:2] == b"\xff\xfe":
        return raw.decode("utf-16"), "utf-16", True
    if raw[:2] == b"\xfe\xff":
        # BE يُحفظ BE: «utf-16» يكتب بترتيب الجهاز فينقلب ترتيب البايتات عند الحفظ
        import file_handlers.base_handler  # noqa: F401 — يسجّل المرمِّز utf-16-be-sig
        return raw.decode("utf-16-be-sig"), "utf-16-be-sig", True
    try:
        return raw.decode("utf-8"), "utf-8", False
    except UnicodeDecodeError:
        pass
    from file_handlers.base_handler import sniff_legacy_encoding
    enc = sniff_legacy_encoding(raw[:65536]) or "cp1252"
    try:
        return raw.decode(enc), enc, False
    except UnicodeDecodeError:
        return raw.decode("latin-1"), "latin-1", False


# ══════════════════════════════════════════════════════════════════
#  YAML
# ══════════════════════════════════════════════════════════════════
_YAML_KINDS = {"tag:yaml.org,2002:str": "str", "tag:yaml.org,2002:int": "num",
               "tag:yaml.org,2002:float": "num", "tag:yaml.org,2002:bool": "bool",
               "tag:yaml.org,2002:null": "null"}
_MERGE_TAG = "tag:yaml.org,2002:merge"


def _yaml_roots(text: str):
    import yaml
    docs = list(yaml.compose_all(text, Loader=yaml.SafeLoader))
    docs = [d for d in docs if d is not None]
    return docs


def scan_yaml(text: str):
    """(scalars, containers) لملف YAML. عدة مستندات (---) ⇒ قائمة مستندات [0] [1] …"""
    import yaml
    from yaml.nodes import MappingNode, ScalarNode, SequenceNode
    Scalar = _scalar_cls()
    off = 1 if text.startswith("\ufeff") else 0
    body = text[off:]
    try:
        docs = _yaml_roots(body)
    except yaml.YAMLError as exc:
        raise ValueError("YAML غير صالح: {}".format(str(exc).splitlines()[0] if str(exc) else exc)) from exc
    cons = yaml.constructor.SafeConstructor()
    scalars, containers, seen = [], {}, set()

    def kind_of(n):
        if isinstance(n, MappingNode):
            return "dict"
        if isinstance(n, SequenceNode):
            return "list"
        return _YAML_KINDS.get(n.tag, "other")

    def walk(n, path):
        if id(n) in seen:                 # مرساة/اسم مستعار (&a / *a): القيمة نفسها مرة واحدة
            return
        seen.add(id(n))
        if isinstance(n, MappingNode):
            keys = []
            for kn, vn in n.value:
                if kn.tag == _MERGE_TAG or not isinstance(kn, ScalarNode):
                    continue
                key = kn.value if kn.tag == "tag:yaml.org,2002:str" else str(cons.construct_object(kn))
                keys.append(key)
                walk(vn, path + (key,))
            containers[path] = ("dict", tuple(keys))
        elif isinstance(n, SequenceNode):
            kinds = [kind_of(x) for x in n.value]
            for i, x in enumerate(n.value):
                walk(x, path + (i,))
            containers[path] = ("list", len(n.value), tuple(kinds))
        else:
            k = kind_of(n)
            if k == "str":
                val = n.value
            else:
                try:
                    val = cons.construct_object(n)
                except Exception:
                    _swallowed()
                    val = n.value
                if k == "other":
                    k, val = "str", n.value          # تاريخ وغيره: نص لا يُترجم عادة (بلا حروف)
            scalars.append(Scalar(path, k, n.start_mark.index + off, n.end_mark.index + off, val))

    if len(docs) == 1:
        walk(docs[0], ())
    else:
        for i, d in enumerate(docs):
            walk(d, (i,))
        containers[()] = ("list", len(docs), tuple(kind_of(d) for d in docs))
    return scalars, containers


def _yaml_dq(s: str) -> str:
    """نص YAML بين علامتي تنصيص مزدوجتين (هروب JSON صالح في YAML)، مع فواصل الأسطر الخاصة."""
    out = json.dumps(s, ensure_ascii=False)
    return out.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029").replace("\x85", "\\x85")


_PLAIN_BAD_START = tuple("-?:,[]{}#&*!|>'\"%@` ")


def _yaml_plain_ok(s: str) -> bool:
    if not s or s != s.strip() or any(c in s for c in "\n\r\t,[]{}") or s.startswith(_PLAIN_BAD_START):
        return False
    if ": " in s or " #" in s or s.endswith(":"):
        return False
    try:
        import yaml
        return yaml.safe_load(s) == s           # لا يصير رقماً/منطقياً/null
    except Exception:
        _swallowed()
        return False


def yaml_block_value(text: str, s, new_val):
    """كتلة «|» تنتهي قيمتها بسطر جديد؛ الترجمة التي أسقطته تستعيده (وإلا تغيّر المعنى في اللعبة)."""
    if (s.kind == "str" and isinstance(new_val, str) and text[s.start:s.start + 1] in ("|", ">")
            and s.value.endswith("\n") and not new_val.endswith("\n")):
        return new_val + "\n"
    return new_val


def encode_yaml(text: str, s, new_val) -> str:
    """النص الجديد لموضع القيمة s بأسلوبها الأصلي ما أمكن."""
    if s.kind != "str" or not isinstance(new_val, str):
        if isinstance(new_val, bool):
            return "true" if new_val else "false"
        return json.dumps(new_val)
    orig = text[s.start:s.end]
    c = orig[:1]
    if c in "|>":
        # كتلة أسطر: تُكتب نصاً بين تنصيص (مكافئ تماماً) مع إبقاء فواصل الأسطر بعدها كما هي
        core = orig.rstrip("\r\n \t")
        tail = orig[len(core):]
        return _yaml_dq(yaml_block_value(text, s, new_val)) + tail
    if c == '"':
        return _yaml_dq(new_val)
    if c == "'":
        if "\n" in new_val or "\r" in new_val:
            return _yaml_dq(new_val)
        return "'" + new_val.replace("'", "''") + "'"
    return new_val if _yaml_plain_ok(new_val) else _yaml_dq(new_val)


def yaml_data(text: str):
    import yaml
    body = text[1:] if text.startswith("\ufeff") else text
    docs = [d for d in yaml.safe_load_all(body) if d is not None]
    return docs[0] if len(docs) == 1 else docs


# ══════════════════════════════════════════════════════════════════
#  CSV
# ══════════════════════════════════════════════════════════════════
_NUM_FULL = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?")
_IDENT_HEAD = re.compile(r"^[^\n]{1,48}$")


def sniff_delimiter(text: str, path: str = "") -> str:
    if str(path).lower().endswith(".tsv"):
        return "\t"
    head = text[:20000]
    best, best_n = ",", -1
    lines = [l for l in head.splitlines()[:30] if l.strip()]
    for d in (",", ";", "\t", "|"):
        counts = [_count_outside_quotes(l, d) for l in lines]
        if not counts or counts[0] == 0:
            continue
        same = sum(1 for c in counts if c == counts[0])
        score = same * 100 + counts[0]
        if score > best_n:
            best, best_n = d, score
    return best


def _count_outside_quotes(line: str, d: str) -> int:
    n, q = 0, False
    for ch in line:
        if ch == '"':
            q = not q
        elif ch == d and not q:
            n += 1
    return n


def _csv_rows(text: str, delim: str):
    """[[ (start, end, value, quoted) ]] — المواضع داخل النص (الخانة المنصّصة تشمل علامتيها)."""
    t, n = text, len(text)
    i = 1 if t.startswith("\ufeff") else 0
    rows, row = [], []
    while i <= n:
        if i == n:
            if row:
                rows.append(row)
            break
        if t[i] == '"':
            j = i + 1
            buf = []
            while True:
                k = t.find('"', j)
                if k < 0:
                    raise ValueError("خانة CSV منصّصة غير مغلقة عند الموضع %d" % i)
                buf.append(t[j:k])
                if k + 1 < n and t[k + 1] == '"':
                    buf.append('"')
                    j = k + 2
                    continue
                break
            end = k + 1
            row.append((i, end, "".join(buf), True))
            i = end
            while i < n and t[i] not in (delim, "\r", "\n"):   # بقايا بعد التنصيص (نادر)
                i += 1
        else:
            j = i
            while j < n and t[j] not in (delim, "\r", "\n"):
                j += 1
            row.append((i, j, t[i:j], False))
            i = j
        if i < n and t[i] == delim:
            i += 1
            if i == n:
                row.append((i, i, "", False))
            continue
        # نهاية سطر
        if i < n and t[i] == "\r":
            i += 2 if (i + 1 < n and t[i + 1] == "\n") else 1
        elif i < n and t[i] == "\n":
            i += 1
        rows.append(row)
        row = []
        if i == n:
            break
    # أسطر فارغة تماماً لا تُعدّ صفوفاً
    return [r for r in rows if not (len(r) == 1 and r[0][2] == "" and not r[0][3])]


def _has_header(rows) -> bool:
    if len(rows) < 2:
        return False
    head = [c[2].strip() for c in rows[0]]
    if not all(head) or len(set(head)) != len(head):
        return False
    if any(_NUM_FULL.fullmatch(h) for h in head):
        return False
    return all(_IDENT_HEAD.match(h) for h in head)


def csv_layout(text: str, path: str = ""):
    """(الفاصل، صف عناوين؟، المفاتيح، الصفوف)."""
    delim = sniff_delimiter(text, path)
    rows = _csv_rows(text, delim)
    header = _has_header(rows)
    if header:
        keys, seen = [], {}
        for c in rows[0]:
            k = c[2].strip()
            seen[k] = seen.get(k, 0) + 1
            keys.append(k if seen[k] == 1 else "{}#{}".format(k, seen[k]))
        data = rows[1:]
    else:
        keys, data = [], rows
    return delim, header, keys, data


def _col_key(keys, j):
    return keys[j] if j < len(keys) else "col{}".format(j + 1)


def scan_csv(text: str, path: str = ""):
    Scalar = _scalar_cls()
    _delim, _header, keys, data = csv_layout(text, path)
    scalars, containers = [], {}
    for r, row in enumerate(data):
        ks = []
        for j, (st, en, val, _q) in enumerate(row):
            k = _col_key(keys, j)
            ks.append(k)
            if _NUM_FULL.fullmatch(val.strip() or "x") and val == val.strip():
                num = int(val) if re.fullmatch(r"-?\d+", val) else float(val)
                scalars.append(Scalar((r, k), "num", st, en, num))
            else:
                scalars.append(Scalar((r, k), "str", st, en, val))
        containers[(r,)] = ("dict", tuple(ks))
    containers[()] = ("list", len(data), ("dict",) * len(data))
    return scalars, containers


def encode_csv(text: str, s, new_val, delim: str) -> str:
    if not isinstance(new_val, str):
        return str(new_val)
    quoted = text[s.start:s.start + 1] == '"' and s.end - s.start >= 2
    need = (quoted or any(c in new_val for c in (delim, '"', "\n", "\r"))
            or new_val != new_val.strip())
    return '"' + new_val.replace('"', '""') + '"' if need else new_val


def csv_data(text: str, path: str = ""):
    """الملف كقائمة كائنات — للتحقق بعد الحفظ وللكشف."""
    _delim, _header, keys, data = csv_layout(text, path)
    out = []
    for row in data:
        d = {}
        for j, (_s, _e, val, _q) in enumerate(row):
            d[_col_key(keys, j)] = val
        out.append(d)
    return out


def csv_header(text: str, path: str = ""):
    return csv_layout(text, path)[2]


# ══════════════════════════════════════════════════════════════════
#  واجهة موحّدة
# ══════════════════════════════════════════════════════════════════
def scan_any(text: str, syntax: str, path: str = ""):
    if syntax == YAML:
        return scan_yaml(text)
    if syntax == CSV:
        return scan_csv(text, path)
    from file_handlers.json_paths_handler import scan
    return scan(text)


def data_any(text: str, syntax: str, path: str = ""):
    if syntax == YAML:
        return yaml_data(text)
    if syntax == CSV:
        return csv_data(text, path)
    body = text[1:] if text.startswith("\ufeff") else text
    return json.loads(body)


def lookup(data, path):
    """قيمة المسار في البيانات المقروءة — مفاتيح YAML غير النصية (1: …) تُقارن نصاً."""
    node = data
    for p in path:
        if isinstance(node, dict):
            if p in node:
                node = node[p]
                continue
            hit = [k for k in node if str(k) == str(p)]
            if not hit:
                raise KeyError(p)
            node = node[hit[0]]
        else:
            node = node[p]
    return node


def values_equal(a, b, syntax: str) -> bool:
    if a == b:
        return True
    if syntax == CSV:                       # CSV: كل شيء نص عند القراءة الخام
        return str(a) == str(b)
    return False
