#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
فهرس ملف JSON/المثال: الكشف والتعلّم من المثال — كان داخل `json_paths_handler.py`.

نقل بنيوي بلا تغيير سلوك: `file_handlers.json_paths_handler` يعيد التصدير.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import json
import re
from collections import Counter

from .json_paths_text import (ANY_IDX, ANY_KEY, COPY_TRANSFORMS, DEEP, LENGTH_FORMULAS, LINK_LABELS, format_path, has_letters, is_wild, lang_of_key, majority_script, match_path, parse_path, script_of, substitute)

# ══════════════════════════════════════════════════════════════════
#  4) فهرس الملف: الكشف والتعلّم من المثال
# ══════════════════════════════════════════════════════════════════
class JsonIndex:
    """قراءة واحدة للملف: كل القيم بمواضعها + الحاويات — يخدم المعالج والمعاينة والحفظ."""

    def __init__(self, text: str, syntax: str = "json", path: str = ""):
        from file_handlers.tree_syntax import scan_any
        self.text = text
        self.syntax = syntax or "json"
        self.path = path
        self.encoding, self.has_bom = "utf-8", False
        self.scalars, self.containers = scan_any(text, self.syntax, path)
        self.by_path = {s.path: s for s in self.scalars}
        self._cache = {}

    @classmethod
    def from_file(cls, path, syntax: str | None = None):
        """JSON / YAML / CSV — الصيغة من الامتداد ما لم تُحدَّد."""
        from file_handlers.tree_syntax import decode_text, syntax_of
        syntax = syntax or syntax_of(path)
        with open(path, "rb") as f:
            raw = f.read()
        text, enc, bom = decode_text(raw, syntax)
        idx = cls(text, syntax, path)
        idx.encoding, idx.has_bom = enc, bom
        return idx

    # ── المطابقة ──
    def matches(self, pattern, kinds=("str",)):
        segs = parse_path(pattern) if isinstance(pattern, str) else pattern
        ck = (format_path(segs), tuple(kinds or ()))
        hit = self._cache.get(ck)
        if hit is not None:
            return hit
        if len(self._cache) > 256:
            self._cache.clear()
        out = self._cache[ck] = []
        for s in self.scalars:
            if kinds and s.kind not in kinds:
                continue
            b = match_path(segs, s.path)
            if b is not None:
                out.append((s, b))
        return out

    def count(self, pattern) -> int:
        return sum(1 for s, _b in self.matches(pattern) if has_letters(s.value))

    def root_keys(self):
        if self.syntax == "csv":                # CSV: أسماء الأعمدة هي «توقيع» الملف
            from file_handlers.tree_syntax import csv_header
            return list(csv_header(self.text, self.path))
        c = self.containers.get(())
        return sorted(c[1]) if c and c[0] == "dict" else []

    # ── التعميم ──
    def _list_is_positional(self, cont_paths, own_path):
        """المصفوفة «خانات ثابتة» (tuple) أم «قائمة عناصر» (collection)؟"""
        own = self.containers.get(own_path)
        if not own or own[0] != "list":
            return False
        lists = [self.containers[p] for p in cont_paths if self.containers.get(p, ("",))[0] == "list"]
        # أنواع مختلفة داخل مصفوفة واحدة (ولو في غير المثال) ⇒ خانات: ["Actor1", 0, 0, 2]
        for c in [own] + lists[:500]:
            if len(set(c[2]) - {"null"}) > 1:
                return True
        # مصفوفة كائنات = سجلات (أحداث، أوامر، أسطر) ⇒ أي عنصر، مهما ثبت طولها
        if set(own[2]) - {"null"} == {"dict"}:
            return False
        if len(lists) > 1:
            lengths = {c[1] for c in lists}
            if len(lengths) == 1 and next(iter(lengths)) <= 8:   # طول ثابت صغير ⇒ خانات موازية
                return True
        return False

    def _is_language_slots(self, cont_paths, prefix, rest) -> bool:
        """[null, {text: English}, {text: 中文}] — مصفوفة قصيرة ثابتة الطول كل خانة فيها لغة.
        قاعدة «مصفوفة كائنات = سجلات» كانت تعمّمها إلى [*] فتختلط اللغات في الجدول (3.8.6)."""
        lists = [self.containers[p] for p in cont_paths if self.containers.get(p, ("",))[0] == "list"]
        if not lists:
            return False
        lengths = {c[1] for c in lists}
        if not all(2 <= x <= 8 for x in lengths):       # سطر بلا خانة لغة (أقصر) لا يُلغي الكشف
            return False
        n = max(lengths)
        rest = list(rest)
        scripts = set()
        for j in range(n):
            vals = [s.value for s, _b in self.matches(list(prefix) + [j] + rest) if has_letters(s.value)]
            if vals:
                scripts.add(majority_script(vals[:60]))
        scripts.discard("—")
        return len(scripts) >= 2

    def _dict_is_collection(self, own_path):
        """كائن مفاتيحه معرّفات (id_001, id_002…) وقيمه متشابهة ⇒ أي مفتاح (*)."""
        own = self.containers.get(own_path)
        if not own or own[0] != "dict" or len(own[1]) < 3:
            return False
        sigs = []
        for k in own[1]:
            c = self.containers.get(own_path + (k,))
            if not c:
                return False
            sigs.append(c[0] + ":" + (",".join(sorted(c[1])) if c[0] == "dict" else str(min(c[1], 9))))
        top = Counter(sigs).most_common(1)[0][1]
        return top >= 0.6 * len(sigs)

    def generalize(self, path) -> list:
        """من مسار مثال واحد إلى نمط عام: المصفوفات-القوائم ← [*]، والخانات تبقى ثابتة."""
        path = tuple(path)
        segs = []
        for i, p in enumerate(path):
            prefix = segs[:]                         # النمط حتى الحاوية
            own = path[:i]
            if isinstance(p, int):
                conts = [c for c in self.containers if len(c) == i and match_path(prefix, c) is not None]
                positional = (self._list_is_positional(conts, own)
                              or self._is_language_slots(conts, prefix, path[i + 1:]))
                segs.append(p if positional else ANY_IDX)
            else:
                segs.append(ANY_KEY if self._dict_is_collection(own) else p)
        return segs

    # ── الاقتراحات ──
    def _language_option(self, alt, index, *, current: bool, script=None):
        """خيار «لغة موازية» واحد: عيّنة جملة حقيقية + عدد + سكربت الأغلبية."""
        vals = [s.value for s, _ in self.matches(alt) if has_letters(s.value)]
        if not vals:
            return None
        sample = next((v for v in vals[:300] if sentence_like(v) and "{" not in v), vals[0])
        return {
            "path": format_path(alt), "index": index, "count": len(vals), "sample": sample,
            "script": script if script is not None else majority_script(vals[:40]),
            "current": current,
        }

    def _positional_languages(self, segs, found):
        """(أ) خانة ثابتة في مصفوفة متجانسة ثابتة الطول ⇒ لغات موازية."""
        for pos in range(len(segs) - 1, -1, -1):
            sg = segs[pos]
            if not isinstance(sg, int):
                continue
            own_lists = []
            for s, _b in found[:200]:
                c = self.containers.get(s.path[:pos])
                if c and c[0] == "list":
                    own_lists.append(c)
            if not own_lists:
                continue
            kinds = set(own_lists[0][2]) - {"null"}
            n = max(c[1] for c in own_lists)
            if len(kinds) != 1 or not all(2 <= c[1] <= 8 for c in own_lists):
                continue
            opts = []
            for j in range(n):
                alt = segs[:pos] + [j] + segs[pos + 1:]
                opt = self._language_option(alt, j, current=(j == sg))
                if opt:
                    opts.append(opt)
            if len(opts) >= 2:
                return opts
        return []

    def _sibling_keys(self, segs, found):
        """مفاتيح/فهارس الحاوية الأب للسطر، بلا خانة السطر الحالي."""
        last = segs[-1]
        sib_keys = set()
        for s, _b in found[:300]:
            c = self.containers.get(s.path[:-1])
            if not c:
                continue
            if c[0] == "list":
                sib_keys.update(range(c[1]))
            else:
                sib_keys.update(c[1])
        sib_keys.discard(last)
        return sorted(sib_keys, key=lambda x: (isinstance(x, str), x))

    def _length_link(self, alt, nums, pairs):
        """حقل رقمي = طول النص بصيغة معروفة ⇒ حقل «مرتبط» يُحدَّث مع الترجمة."""
        if len(nums) < max(1, 0.9 * len(pairs)):
            return None
        for how, fn in LENGTH_FORMULAS.items():
            if sum(1 for a, v in nums if fn(a) == v) >= max(1, 0.9 * len(nums)):
                return ("linked", {"path": format_path(alt), "kind": "length", "how": how,
                                   "label": LINK_LABELS[("length", how)], "count": len(nums)})
        return None

    def _copy_link(self, alt, strs):
        """حقل نصّي = نسخة من النص (كما هو / بلا ‎\\n‎ / ‎\\n‎ فيها مسافة) ⇒ «مرتبط»."""
        for how, fn in COPY_TRANSFORMS.items():
            if sum(1 for a, v in strs if fn(a) == v) >= max(1, 0.9 * len(strs)) and len(strs) >= 1:
                return ("linked", {"path": format_path(alt), "kind": "copy", "how": how,
                                   "label": LINK_LABELS[("copy", how)], "count": len(strs)})
        return None

    def _context_link(self, alt, pairs, strs):
        """أسماء قصيرة متكرّرة (اسم المتحدث) ⇒ «سياق قريب» يُعرض بجانب الترجمة."""
        vals = [v for _a, v in strs if v and v.strip()]
        if not vals or _mostly_codes(vals):        # ca01_04.txt / *start ليست أسماء متحدثين
            return None
        if len(vals) < 0.5 * len(pairs):
            return None
        distinct = len(set(vals))
        avg = sum(len(v) for v in vals) / len(vals)
        if avg <= 30 and distinct <= max(3, 0.5 * len(vals)) and any(has_letters(v) for v in vals):
            return ("context", {"path": format_path(alt), "distinct": distinct,
                                "samples": [v for v, _ in Counter(vals).most_common(4)],
                                "near": True, "cover": len(vals)})
        return None

    def _classify_sibling(self, alt, pairs):
        """يُصنّف حقل إخوة: «مرتبط» (طول/نسخة) أو «سياق» (اسم متكرّر). None = يُهمَل."""
        nums = [(a, x.value) for a, x in pairs if x.kind == "num" and isinstance(x.value, int)]
        strs = [(a, x.value) for a, x in pairs if x.kind == "str"]
        got = self._length_link(alt, nums, pairs)
        if got:
            return got
        if not strs:
            return None
        got = self._copy_link(alt, strs)
        if got:
            return got
        return self._context_link(alt, pairs, strs)

    def _fill_sibling_fields(self, segs, found, src, res) -> None:
        """(ب) الإخوة في نفس الحاوية: مرتبط (طول/نسخة) أو سياق (اسم قصير متكرّر)."""
        parent_segs = segs[:-1]
        for k in self._sibling_keys(segs, found):
            alt = parent_segs + [k]
            pairs = []
            for s, b in self.matches(alt, kinds=("str", "num")):
                o = src.get(tuple(b))
                if o is not None:
                    pairs.append((o.value, s))
            if not pairs:
                continue
            got = self._classify_sibling(alt, pairs)
            if got:
                res[got[0]].append(got[1])

    def _higher_level_context(self, segs, found, src):
        """سياق من مستوى أعلى (مثل texts[*][0] = اسم المتحدث الأصلي)."""
        for up in range(len(segs) - 2, 0, -1):
            base = segs[:up]
            seen = set()
            for s, _b in found[:300]:
                c = self.containers.get(s.path[:up])
                if c and c[0] == "list":
                    seen.update(range(c[1]))
                elif c:
                    seen.update(c[1])
            out = []
            for k in sorted(seen, key=lambda x: (isinstance(x, str), x)):
                if k == segs[up]:
                    continue
                alt = base + [k]
                vals = [s.value for s, _b2 in self.matches(alt)]
                vals = [v for v in vals if v and v.strip()]
                if not vals or _mostly_codes(vals):
                    continue
                distinct = len(set(vals))
                avg = sum(len(v) for v in vals) / len(vals)
                if avg <= 30 and distinct <= max(3, 0.5 * len(vals)) and len(vals) >= 0.5 * len(src):
                    out.append({"path": format_path(alt), "distinct": distinct,
                                "samples": [v for v, _ in Counter(vals).most_common(4)],
                                "near": False})
            if out:
                return out
        return []

    def suggest(self, pattern) -> dict:
        """اللغات الموازية + اسم المتحدث + الحقول المرتبطة لنمط ترجمة."""
        segs = parse_path(pattern) if isinstance(pattern, str) else list(pattern)
        found = self.matches(segs)
        res = {"count": sum(1 for s, _ in found if has_letters(s.value)),
               "samples": [s.value for s, _ in found if has_letters(s.value)][:5],
               "languages": [], "context": [], "linked": [], "where": []}
        if not found:
            return res
        src = {tuple(b): s for s, b in found}

        res["languages"] = self._positional_languages(segs, found) or self._key_languages(segs)
        self._fill_sibling_fields(segs, found, src, res)
        # الأكمل أولاً (اسم المتحدث في كل سطر) ثم الأكثر تكراراً — لا الترتيب الأبجدي
        # (CSV: «Notes» الفارغ غالباً كان يسبق «speaker»)
        res["context"].sort(key=lambda c: (-c.get("cover", 0), c["distinct"]))
        if not res["context"]:
            res["context"] = self._higher_level_context(segs, found, src)
        res["where"] = self._suggest_where(segs, found)
        return res

    def _key_languages(self, segs):
        """{"en": …, "fr": …} / أعمدة CSV: مفتاح ثابت اسمه لغة، وإخوته مفاتيح لغات أخرى."""
        for pos in range(len(segs) - 1, -1, -1):
            sg = segs[pos]
            if not isinstance(sg, str) or is_wild(sg) or not lang_of_key(sg):
                continue
            keys = Counter()
            for s, _b in self.matches(segs)[:200]:
                c = self.containers.get(s.path[:pos])
                if c and c[0] == "dict":
                    keys.update(k for k in c[1] if lang_of_key(k))
            opts = []
            for k, _n in sorted(keys.items(), key=lambda kv: str(kv[0])):
                alt = segs[:pos] + [k] + segs[pos + 1:]
                vals = [s.value for s, _ in self.matches(alt) if has_letters(s.value)]
                if vals:
                    sample = next((v for v in vals[:300] if sentence_like(v) and "{" not in v), vals[0])
                    opts.append({"path": format_path(alt), "index": k, "count": len(vals), "sample": sample,
                                 "script": "{} ({})".format(lang_of_key(k), k), "current": k == sg})
            if len(opts) >= 2 and any(o["current"] for o in opts):
                return opts
        return []

    def _where_value(self, sample, wsegs, n_wild):
        """قيمة حقل التمييز لهذا النموذج (JSON نصّاً للعدّ)، أو None إن لم تكن قابلة للمقارنة."""
        wp = substitute(wsegs, sample[1][:n_wild])
        x = self.by_path.get(wp) if wp else None
        return None if x is None or x.kind not in ("num", "str", "bool") else json.dumps(x.value)

    def _where_keys(self, good, segs, depth):
        """مفاتيح السجل (غير المفتاح نفسه) على هذا العمق — مرشّحةً للتمييز."""
        keys = Counter()
        for s, _b in good[:300]:
            c = self.containers.get(s.path[:depth])
            if c and c[0] == "dict":
                keys.update(k for k in c[1] if k != s.path[depth])
        return [k for k, _n in keys.most_common(30)]

    def _where_try(self, wsegs, n_wild, good, bad):
        """هل يفصل هذا الحقل الجملَ عن غيرها؟ ⇒ (score, القيم المسموحة, المحذوف) أو None."""
        gv = Counter(v for v in (self._where_value(sb, wsegs, n_wild) for sb in good)
                     if v is not None)
        if not gv or len(gv) > 12:
            return None
        bv = Counter(v for v in (self._where_value(sb, wsegs, n_wild) for sb in bad)
                     if v is not None)
        allowed = [v for v in gv if gv[v] >= bv.get(v, 0)]
        kept_good = sum(gv[v] for v in allowed)
        kept_bad = sum(bv.get(v, 0) for v in allowed)
        if kept_good < 0.9 * len(good) or kept_bad > 0.3 * len(bad):
            return None
        return (len(bad) - kept_bad, kept_good), allowed, len(bad) - kept_bad

    def _suggest_where(self, segs, found):
        """إن كان المسار يلتقط جملاً وأسماء ملفات معاً: ابحث عن حقل في السجل يفرّقهما
        (مثل code = 401 في RPG Maker). يُرجع [] أو [{"path", "in", "label", "removed"}]."""
        good = [(s, b) for s, b in found if sentence_like(s.value)]
        bad = [(s, b) for s, b in found if not sentence_like(s.value)]
        if not good or len(bad) < max(2, 0.05 * len(found)):
            return []
        best = None
        for d in range(len(segs) - 1, 0, -1):
            n_wild = sum(1 for x in segs[:d] if is_wild(x))
            for k in self._where_keys(good, segs, d):
                wsegs = list(segs[:d]) + [k]
                got = self._where_try(wsegs, n_wild, good, bad)
                if got is None:
                    continue
                score = got[0]
                if best is None or score > best[0]:
                    best = (score, wsegs, got[1], got[2])
            if best:
                break
        if not best:
            return []
        _sc, wsegs, allowed, removed = best
        vals = [json.loads(v) for v in sorted(allowed)]
        return [{"path": format_path(wsegs), "in": vals, "removed": removed,
                 "label": "فقط حين {} = {}".format(format_path(wsegs[-1:]) or wsegs[-1],
                                                    "، ".join(str(v) for v in vals))}]

    def auto_target(self, path) -> dict:
        """مثال واحد ← هدف كامل بالاقتراحات الافتراضية (سياق قريب + كل المرتبط)."""
        segs = self.generalize(path)
        pat = format_path(segs)
        sug = self.suggest(pat)
        ctx = sug["context"][0]["path"] if sug["context"] else ""
        out = {"path": pat, "context": ctx, "names": False,
               "linked": [{"path": l["path"], "kind": l["kind"], "how": l["how"]} for l in sug["linked"]]}
        if sug.get("where"):
            out["where"] = [{"path": w["path"], "in": w["in"]} for w in sug["where"]]
        return out


def prefers_paths(index: "JsonIndex") -> bool:
    """هل الجمل في هذا الملف داخل مصفوفات بلا أسماء؟ ⇒ «JSON بالمثال» أنسب من «حقول JSON»."""
    total = in_lists = 0
    for s in index.scalars:
        if s.kind != "str" or not s.path or " " not in s.value.strip() or not sentence_like(s.value):
            continue
        total += 1
        if isinstance(s.path[-1], int):
            in_lists += 1
    return (total >= 3 and in_lists >= 0.5 * total) or has_language_slots(index)


def has_language_slots(index: "JsonIndex", limit: int = 2000) -> bool:
    """الجملة نفسها بلغات أخرى في خانات مجاورة ([null, {en}, {zh}] أو [ja, en, zh]) ⇒ «حقول JSON»
    سيخلط اللغات؛ «بالمثال» يختار خانة القراءة وخانة الكتابة."""
    seen = hits = 0
    for s in index.scalars:
        if s.kind != "str" or not sentence_like(s.value):
            continue
        seen += 1
        if seen > limit:
            break
        mine = script_of([s.value])
        for k in range(len(s.path) - 1, -1, -1):
            if not isinstance(s.path[k], int):
                continue
            c = index.containers.get(s.path[:k])
            if not c or c[0] != "list" or not 2 <= c[1] <= 8:
                continue
            for j in range(c[1]):
                if j == s.path[k]:
                    continue
                sib = index.by_path.get(s.path[:k] + (j,) + s.path[k + 1:])
                if sib is not None and sib.kind == "str" and has_letters(sib.value) \
                        and script_of([sib.value]) not in ("—", mine):
                    hits += 1
                    break
            else:
                continue
            break
    return seen >= 3 and hits >= max(3, 0.1 * seen)


_CODE_TOKEN = re.compile(r"^[$*#@%]|_|[a-z][A-Z]|\d[A-Za-z]|[A-Za-z]\d|\.[A-Za-z0-9]{2,4}$|^[a-z]+$")


def _mostly_codes(vals) -> bool:
    """أغلب القيم أسماء ملفات/رموز (ca01_04.txt، ‎*start‎، FU_00052) لا أسماء أشخاص."""
    vals = [v.strip() for v in vals[:200] if v and v.strip()]
    return bool(vals) and sum(1 for v in vals if " " not in v and _CODE_TOKEN.search(v)
                              and not v[:1].isupper()) > 0.6 * len(vals)


def sentence_like(s: str) -> bool:
    """تقريب «هذه جملة للترجمة» لقائمة الأمثلة. ‎$eye‎ و‎*start‎ و‎bg56d_8411…‎ و‎FU_00052‎
    و‎crossfade‎ ليست جملاً؛ «Ah...» و«Fu-kun!!» و«Load Game» و«よぉ、待たせたな。» جمل."""
    s = (s or "").strip()
    if not s or not has_letters(s):
        return False
    words = s.split()
    if len(words) >= 2:                                   # كلمتان: جملة ما لم تكن كلها أكواداً
        return not all(_CODE_TOKEN.search(w) for w in words)
    if re.search(r"[^\x00-\x7f]", s):                     # ياباني/صيني/عربي بلا مسافات
        return not re.search(r"[_/\\:$]|\.[a-z0-9]{2,4}$|^[\x00-\x7f]", s)
    # كلمة لاتينية واحدة: جملة إن انتهت بعلامة («Ah...» · «Fu-kun!!» · «Yes?»)
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z'\-]*[.!?…,~]+", s))


def detect_score(pattern: dict, path: str, content: str = "") -> float:
    """0..1: هل ينطبق نمط المسارات على هذا الملف؟"""
    from file_handlers.tree_syntax import SYNTAX_EXTS, data_any, decode_text, csv_header
    syntax = pattern.get("syntax") or "json"
    exts = [e.lower() for e in (pattern.get("extensions") or SYNTAX_EXTS.get(syntax, (".json",)))]
    if exts and not str(path).lower().endswith(tuple(exts)):
        return 0.0
    try:
        with open(path, "rb") as f:
            raw = f.read(300 * 1024 * 1024)
        if syntax == "json":
            from file_handlers.json_lenient import loads_for_detect
            data = loads_for_detect(raw)
        else:
            text = decode_text(raw, syntax)[0]
            data = data_any(text, syntax, path)
    except Exception:
        _swallowed()
        return 0.0
    hits = 0
    for t in pattern.get("targets") or []:
        try:
            hits += _count_in_obj(data, parse_path(t.get("path", "")))
        except ValueError:
            continue
        if hits:
            break
    if not hits:
        return 0.0
    sig = set(pattern.get("signature") or [])
    if syntax == "csv":
        keys = set(csv_header(text, path))
    else:
        keys = set(map(str, data.keys())) if isinstance(data, dict) else set()
    sim = (len(sig & keys) / max(1, len(sig | keys))) if sig else 1.0
    return 0.8 + 0.2 * sim


def _count_in_obj(node, segs, limit=1) -> int:
    """عدّ مطابقات نص (مع حروف) بالمشي داخل كائن بايثون — للكشف السريع."""
    found = 0

    def walk(x, i):
        nonlocal found
        if found >= limit:
            return
        if i == len(segs):
            if isinstance(x, str) and has_letters(x):
                found += 1
            return
        sg = segs[i]
        if sg == DEEP:
            walk(x, i + 1)
            kids = x.values() if isinstance(x, dict) else x if isinstance(x, list) else ()
            for v in kids:
                walk(v, i)
            return
        if sg == ANY_IDX:
            if isinstance(x, list):
                for v in x:
                    walk(v, i + 1)
        elif sg == ANY_KEY:
            if isinstance(x, dict):
                for v in x.values():
                    walk(v, i + 1)
        elif isinstance(sg, int):
            if isinstance(x, list) and 0 <= sg < len(x):
                walk(x[sg], i + 1)
        elif isinstance(x, dict) and sg in x:
            walk(x[sg], i + 1)
    walk(node, 0)
    return found
