#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
JSON بالمثال — أنماط المسارات للملفات المعقّدة.

لماذا: نمط «حقول JSON» يعرف الحقول بأسمائها (text · speaker_name). لكن ملفات
كثيرة تضع النص في مصفوفات **بلا أسماء**، مثل سيناريو E-mote/KiriKiri
(‎.scn.m.json‎ من FreeMote):

    "texts": [ ["風太郎", [[null,"よぉ…",9], ["Futaro","Hey, sorry…",36], ["風太郎","抱歉…",7]], …], … ]

الإنجليزي هنا هو «العنصر 1 من العنصر 1 من العنصر 1» — لا اسم يميّزه عن الياباني
والصيني واسم المتحدث وملفات الصوت (13,742 قيمة نصية، الحوار منها 62 فقط).

الحل: يُعرَّف النص بـ**مسار عام**:

    scenes[*].texts[*][1][1][1]

    [*]   أي عنصر في مصفوفة          [3]   العنصر 3 تحديداً
    .*    أي مفتاح في كائن            .name / ["a.b"]   مفتاح بعينه
    **    أي عمق (صفر مستوى أو أكثر)

ويتعلّمه البرنامج **من مثال واحد** (generalize)، ثم يقترح (suggest):
  • اللغات الموازية (ياباني/إنجليزي/صيني في خانات متجاورة) لاختيار المصدر.
  • اسم المتحدث (سياق، أو «ترجمة الأسماء مرة واحدة» لكل اسم).
  • الحقول المرتبطة بالنص: عدد الحروف [2]، ونسخة بلا ‎\\n‎ في [3] و[4] — تُحدَّث
    تلقائياً عند الحفظ وإلا اختلّ تزامن اللعبة مع النص.

النمط في custom_patterns.json:
    {"type": "json_paths", "name": "...", "extensions": [".json"],
     "signature": [مفاتيح الجذر],
     "targets": [{"path": "scenes[*].texts[*][1][1][1]",
                  "context": "scenes[*].texts[*][1][1][0]",   # اختياري
                  "names": false,                               # ترجمة الأسماء مرة واحدة
                  "linked": [{"path": "...[2]", "kind": "length", "how": "len_no_nl"},
                             {"path": "...[3]", "kind": "copy",   "how": "no_nl"}]}],
     "skip_no_letters": true}

الحفظ: استبدال في الموضع فقط (بايت ببايت لباقي الملف)، والحقل المرتبط لا يُلمس
إلا إذا كانت علاقته بالأصل صحيحة فعلاً في ذلك السطر. بعد البناء: الملف يُقرأ JSON
من جديد ويُتحقّق أن كل قيمة كُتبت كما أُريد، وإلا يُرفض الحفظ.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import json
import hashlib
import os
from collections import OrderedDict

from .base_handler import FileHandler
from .filter_core import apply_spans
from . import tree_syntax as TS          # الصيغ (JSON/YAML/CSV) — مشتركة بين load/save

JSON_PATHS_TYPE = "json_paths"

from .json_paths_text import (  # noqa: F401 — إعادة تصدير للتوافق
    ANY_IDX, ANY_KEY, DEEP, _SEG_RE, _IDENT_RE, parse_path, format_path, is_wild, match_path, substitute, Scalar, _STR_RE, _NUM_RE, _WS_RE, scan, _no_nl, _nl_space, LENGTH_FORMULAS, COPY_TRANSFORMS, LINK_LABELS, apply_link, _LETTER_RE, _TAG_RE, has_letters, script_of, _LANG_NAMES, _LANG_KEY_RE, lang_of_key, majority_script
)
from .json_paths_index import (  # noqa: F401 — إعادة تصدير للتوافق
    JsonIndex, prefers_paths, has_language_slots, _CODE_TOKEN, _mostly_codes, sentence_like, detect_score, _count_in_obj
)


# ══════════════════════════════════════════════════════════════════
#  5) المعالج
# ══════════════════════════════════════════════════════════════════
def _fmt(path_tuple) -> str:
    return format_path(list(path_tuple))


class JsonPathsHandler(FileHandler):
    """JSON بمسارات عامة: النصوص المحدّدة فقط، والحقول المرتبطة تتحدّث معها."""

    SUPPORTED_EXTENSIONS = [".json", ".yaml", ".yml", ".csv", ".tsv"]

    def __init__(self, pattern: dict | None = None):
        super().__init__()
        self.custom_pattern = pattern or {}
        self.detected_pattern = self.custom_pattern.get("name", JSON_PATHS_TYPE)
        self._pattern_forced = True
        self.separator = ""
        self.hidden_count = 0
        self.linked_count = 0
        self.index: JsonIndex | None = None
        self._targets = []
        self.read_written = False        # المدقق بعد الحفظ: اقرأ من خانة الكتابة
        self.no_slot_count = 0           # أسطر بلا خانة للغة الكتابة (تُستبعد)

    @property
    def syntax(self) -> str:
        """من النمط دائماً — مدقق الحفظ يُنشئ معالجاً فارغاً ثم ينقل النمط إليه."""
        return (getattr(self, "custom_pattern", None) or {}).get("syntax") or "json"

    def _compile(self):
        out = []
        for t in self.custom_pattern.get("targets") or []:
            c = self._compile_target(t)
            if c is not None:
                out.append(c)
        return out

    # ── تفكيك `_compile` (بلا تغيير في النتيجة) ──────────────────────
    def _compile_target(self, t):
        """نمط هدف واحد → قاموس مترجم، أو None إن كان مساره غير صالح."""
        try:
            segs = parse_path(t.get("path", ""))
        except ValueError:
            return None
        if not segs:
            return None
        ctx = self._compile_ctx(t)
        links = self._compile_links(t)
        where = self._compile_where(t)
        wpos = self._compile_wpos(t, segs)
        c = {"segs": segs, "ctx": ctx, "names": bool(t.get("names")) and ctx is not None,
             "links": links, "where": where, "wpos": wpos, "rev": None}
        self._compile_read_written(c, wpos)
        return c

    @staticmethod
    def _compile_ctx(t):
        if not t.get("context"):
            return None
        try:
            return parse_path(t["context"])
        except ValueError:
            return None

    @staticmethod
    def _compile_links(t):
        links = []
        for l in t.get("linked") or []:
            try:
                if (l.get("kind"), l.get("how")) in LINK_LABELS:
                    links.append((parse_path(l["path"]), l["kind"], l["how"]))
            except (ValueError, KeyError):
                pass
        return links

    @staticmethod
    def _compile_where(t):
        where = []
        for w in t.get("where") or []:
            try:
                vals = w.get("in")
                if isinstance(vals, list) and vals:
                    where.append((parse_path(w["path"]), [json.dumps(v) for v in vals]))
            except (ValueError, KeyError, TypeError):
                pass
        return where

    @staticmethod
    def _compile_wpos(t, segs):
        """خانة الكتابة إن اختلف مسارها عن مسار المصدر في مقطع واحد فقط."""
        if not t.get("write"):
            return None
        try:
            wsegs = parse_path(t["write"])
        except ValueError:
            wsegs = None
        diff = [i for i, (a, b) in enumerate(zip(segs, wsegs or ())) if a != b]
        if wsegs and len(wsegs) == len(segs) and len(diff) == 1:
            a, b = segs[diff[0]], wsegs[diff[0]]
            if (isinstance(a, int) and isinstance(b, int)) or \
                    (isinstance(a, str) and isinstance(b, str) and not is_wild(a) and not is_wild(b)):
                return (diff[0], a, b)
        return None

    def _compile_read_written(self, c, wpos):
        if not (wpos and getattr(self, "read_written", False)):
            return
        # مدقق ما بعد الحفظ: يقرأ من خانة الكتابة (العربية) لا من خانة المصدر
        c["segs"] = self._to_write(c["segs"], wpos)
        c["ctx"] = self._to_write(c["ctx"], wpos) if c["ctx"] is not None else None
        c["links"] = [(self._to_write(ls, wpos), k, h) for ls, k, h in c["links"]]
        c["wpos"] = None
        c["rev"] = (wpos[0], wpos[2], wpos[1])  # المفاتيح تُعرض كما في خانة المصدر

    @staticmethod
    def _to_write(path, wpos):
        """نفس المسار في خانة لغة الكتابة: [..][1][..] ← [..][2][..] (إن كان في خانة المصدر)."""
        if not wpos or path is None:
            return path
        pos, src, dst = wpos
        p = list(path)
        if len(p) > pos and p[pos] == src:
            p[pos] = dst
        return tuple(p) if isinstance(path, tuple) else p

    @property
    def writes_elsewhere(self) -> bool:
        return any(t.get("wpos") for t in self._targets)

    def _where_ok(self, t, binds) -> bool:
        """الشروط: قيمة حقل آخر في السجل نفسه (مثل code = 401)."""
        for wsegs, allowed in t.get("where") or ():
            wp = substitute(wsegs, binds)
            ws = self.index.by_path.get(wp) if wp else None
            if ws is None or json.dumps(ws.value) not in allowed:
                return False
        return True

    # ── القراءة ──
    def load(self, file_path: str, index: "JsonIndex | None" = None) -> list:
        """index: فهرس جاهز للملف نفسه (المعاينة في المعالج) — يوفّر إعادة المسح."""
        idx = self._prepare_load(file_path, index)
        taken = self._collect_targets(idx)
        self._collect_names(idx, taken)
        self._finish_counts(idx, taken)
        return self.entries

    # ── تفكيك `load` (بلا تغيير في النتيجة) ──────────────────────────
    def _prepare_load(self, file_path, index):
        """فك الترميز + الفهرس + الأنماط المترجمة + طابع القرص + نمط الأسطر."""
        from file_handlers.tree_syntax import SYNTAX_LABELS, decode_text
        self.file_path = file_path
        self.load_raw(file_path)
        raw = self.original_bytes
        try:
            text, self.encoding, self.has_bom = decode_text(raw, self.syntax)
        except UnicodeDecodeError as exc:
            raise ValueError("الملف ليس UTF-8 صالحاً: {}".format(exc)) from exc
        self.original_content = text
        try:
            if index is not None and index.text == text and getattr(index, "syntax", "json") == self.syntax:
                self.index = index
            else:
                self.index = JsonIndex(text, self.syntax, file_path)
        except (ValueError, IndexError) as exc:
            raise ValueError("{} غير صالح: {}".format(SYNTAX_LABELS.get(self.syntax, "JSON"), exc)) from exc
        self._targets = self._compile()
        if not self._targets:
            raise ValueError("النمط بلا مسار ترجمة صالح.")
        self._disk_digest = hashlib.sha1(raw).hexdigest()
        self._skip_nl = self.custom_pattern.get("skip_no_letters", True)
        idx = self.index
        literal_nl = sum(1 for s in idx.scalars if s.kind == "str" and "\\n" in s.value)
        real_nl = sum(1 for s in idx.scalars if s.kind == "str" and "\n" in s.value)
        self._file_nl = "literal" if literal_nl > real_nl else "real"
        self.entries, self.no_slot_count = [], 0
        return idx

    def _collect_targets(self, idx):
        """مسار كل هدف → سطور النص. يُعيد مجموعة المسارات المأخوذة."""
        taken, names = set(), OrderedDict()      # (ti, القيمة) → [مسارات]
        for ti, t in enumerate(self._targets):
            for s, b in idx.matches(t["segs"]):
                if s.path in taken or not self._where_ok(t, b):
                    continue
                cs = self._context_scalar(idx, t, b)
                if cs is not None and t["names"]:      # الاسم يُترجم في كل سطر، ولو بلا حروف
                    names.setdefault((ti, cs.value), []).append(cs.path)
                if not s.value.strip() or (self._skip_nl and not has_letters(s.value)):
                    continue
                if t["wpos"] and not self._has_write_slot(idx, t, s):
                    self.no_slot_count += 1     # لا مكان للعربية في هذا السطر
                    continue
                taken.add(s.path)
                self.entries.append(self._entry_for(idx, ti, t, s, b, cs))
        self._names = names
        return taken

    def _collect_names(self, idx, taken):
        """أسماء المتحدثين: سطر واحد لكل اسم يُترجم مرة واحدة ويُوزّع على كل أسطره."""
        for (ti, val), paths in getattr(self, "_names", {}).items():
            paths = list(OrderedDict.fromkeys(p for p in paths if p not in taken))
            if not paths or not has_letters(val):
                continue
            taken.update(paths)
            rev = self._targets[ti]["rev"]
            k0 = self._to_write(paths[0], rev) if rev else paths[0]
            self.entries.append({"key": _fmt(k0), "value": self._display(val), "path": _fmt(k0),
                                 "type": "json_path_name", "target": ti, "occ": [_fmt(p) for p in paths],
                                 "context": "اسم ({} مرة)".format(len(paths)), "nl": self._nl_style(val)})
        self._names = {}

    def _finish_counts(self, idx, taken) -> None:
        self.linked_count = sum(len(t["links"]) for t in self._targets)
        self.hidden_count = sum(1 for s in idx.scalars if s.kind == "str") - len(taken)

    @staticmethod
    def _context_scalar(idx, t, b):
        """سياق السطر (اسم المتحدث مثلاً) إن كان نصاً غير فارغ."""
        if t["ctx"] is None:
            return None
        cp = substitute(t["ctx"], b)
        cs = idx.by_path.get(cp) if cp else None
        if cs is not None and (cs.kind != "str" or not cs.value.strip()):
            return None
        return cs

    def _has_write_slot(self, idx, t, s) -> bool:
        ws = idx.by_path.get(self._to_write(s.path, t["wpos"]))
        return ws is not None and ws.kind in ("str", "null")

    def _entry_for(self, idx, ti, t, s, b, cs):
        kp = self._to_write(s.path, t["rev"]) if t["rev"] else s.path
        e = {"key": _fmt(kp), "value": self._display(s.value), "path": _fmt(kp),
             "type": "json_path", "target": ti, "bind": list(b),
             "nl": self._nl_style(s.value)}
        if cs is not None:
            e["context"] = cs.value.strip()
        if (self.syntax == "yaml" and s.value.endswith("\n")
                and idx.text[s.start:s.start + 1] in ("|", ">")):
            e["block_nl"] = True        # الحفظ يعيد سطر الكتلة الأخير إن أسقطته الترجمة
        return e

    @staticmethod
    def _display(v: str) -> str:
        return v.replace("\r\n", "\\r\\n").replace("\r", "\\r").replace("\n", "\\n")

    def _nl_style(self, v: str) -> str:
        if "\\n" in v and "\n" not in v:
            return "literal"
        if "\n" in v:
            return "real"
        return getattr(self, "_file_nl", "real")

    @staticmethod
    def _to_raw(tr: str, style: str) -> str:
        if style == "literal":          # الملف يكتب ‎\n‎ حرفين: يبقى كما في الجدول
            return tr.replace("\r\n", "\\n").replace("\n", "\\n")
        return tr.replace("\\r\\n", "\r\n").replace("\\r", "\r").replace("\\n", "\n")

    def expected_readback(self, entry, written):
        if entry.get("block_nl") and isinstance(written, str) and not written.endswith(("\\n", "\n")):
            return written + "\\n"
        return written

    # ── الحفظ ──
    @staticmethod
    def _digest_of(path) -> str:
        """بصمة محتوى الملف على القرص (بلا اعتماد على mtime الذي قد يكون خشن الدقّة)."""
        try:
            with open(path, "rb") as fh:
                return hashlib.sha1(fh.read()).hexdigest()
        except OSError:
            return ""

    def _guard_external_change(self, file_path) -> None:
        """يمنع الحفظ فوق تعديل خارجي: كان `save` يكتب فوق نسخة الذاكرة بصمت
        فيضيع كل ما حُفظ من محرّر آخر أو من تحديث اللعبة (70-01)."""
        expected = getattr(self, "_disk_digest", None)
        if expected is None or os.path.abspath(file_path) != os.path.abspath(self.file_path or ""):
            return                       # "حفظ باسم" لملف آخر — لا حارس
        if self._digest_of(file_path) != expected:
            raise ValueError(
                "تغيّر الملف على القرص بعد فتحه (حفظه برنامج آخر؟) — "
                "أُعيدوا فتحه قبل الحفظ كي لا يُكتب فوق التغييرات.")

    def _writer(self, idx, text: str, syn: str, delim: str, edits: list, want: dict):
        """puts قيمة في موضعها بالصيغة الصحيحة (JSON/YAML/CSV) ويحفظ ما كُتب."""

        def put(path_t, new_val) -> None:
            s = idx.by_path.get(path_t)
            if s is None:
                return
            if syn == TS.YAML:
                new_val = TS.yaml_block_value(text, s, new_val)
                edits.append((s.start, s.end, TS.encode_yaml(text, s, new_val)))
            elif syn == TS.CSV:
                edits.append((s.start, s.end, TS.encode_csv(text, s, new_val, delim)))
            elif s.kind == "str":
                edits.append((s.start, s.end, json.dumps(new_val, ensure_ascii=False)))
            else:
                edits.append((s.start, s.end, json.dumps(new_val)))
            want[path_t] = new_val

        return put

    @staticmethod
    def _entry_is_writable(e) -> bool:
        """لا نكتب: بلا ترجمة، ترجمة مساوية للأصل، متجاوَز، أو ليس مسار JSON."""
        tr = e.get("translated", "") or ""
        if not tr.strip() or tr == e.get("value", "") or e.get("status") in ("⏭️", "skip"):
            return False
        return e.get("type") in ("json_path", "json_path_name")

    def _entry_anchor(self, e, idx):
        """(المسار، عنصر الفهرس) للسطر، أو يرفع إن تغيّر الملف منذ الفتح."""
        try:
            p0 = tuple(_path_tuple(e["path"]))
        except (KeyError, ValueError):
            return None, None
        s0 = idx.by_path.get(p0)
        if s0 is None or s0.kind != "str" or self._display(s0.value) != e.get("value", ""):
            raise ValueError("تعذّر تحديد موضع «{}» في الملف الأصلي (تغيّر الملف منذ الفتح؟)."
                             .format(e.get("key", "")))
        return p0, s0

    def _entry_target(self, e):
        """(`wpos`، هدف الروابط) من النمط إن وُجد."""
        ti = e.get("target")
        tgt = self._targets[ti] if isinstance(ti, int) and 0 <= ti < len(self._targets) else None
        return (tgt["wpos"] if tgt else None), tgt

    def _write_name_entry(self, e, idx, put, final: str, s0, wpos) -> None:
        """اسم متحدث: يُكتب في كل مواضعه (أو في خانة اللغة الهدف)."""
        for ps in e.get("occ") or [e["path"]]:
            pt = tuple(_path_tuple(ps))
            s = idx.by_path.get(pt)
            if s is None or s.kind != "str" or s.value != s0.value:
                continue
            if wpos:                            # اسم المتحدث في خانة لغة الكتابة
                wt = self._to_write(pt, wpos)
                ws = idx.by_path.get(wt)
                if ws is not None and ws.kind in ("str", "null"):
                    put(wt, final)
            else:
                put(pt, final)

    def _write_links(self, e, idx, put, tgt, wpos, base, final: str) -> None:
        """الحقول المرتبطة (طول/نسخة) تُحدَّث مع النص، بشرط أن تكون متسقة مع الأصل."""
        b = e.get("bind") or []
        for lsegs, kind, how in tgt["links"]:
            lp = substitute(self._to_write(lsegs, wpos), b)
            ls = idx.by_path.get(lp) if lp else None
            if ls is None:
                continue
            try:
                if kind == "length":
                    if ls.kind == "num" and isinstance(ls.value, int) and \
                            ls.value == apply_link(kind, how, base):
                        put(lp, apply_link(kind, how, final))
                elif ls.kind == "str" and ls.value == apply_link(kind, how, base):
                    put(lp, apply_link(kind, how, final))
            except Exception:
                _swallowed()
                continue

    def _write_value_entry(self, e, idx, put, final: str, s0, wpos, tgt) -> None:
        """سطر عادي: يُكتب في موضعه (أو خانة الكتابة) ثم تُحدَّث الحقول المرتبطة."""
        p0 = s0.path
        base = s0.value                     # ما تُقارن به الحقول المرتبطة
        if wpos:
            wt = self._to_write(p0, wpos)
            ws = idx.by_path.get(wt)
            if ws is None or ws.kind not in ("str", "null"):
                return
            put(wt, final)
            base = ws.value if ws.kind == "str" else None
        else:
            put(p0, final)
        if tgt is None or base is None:
            return
        self._write_links(e, idx, put, tgt, wpos, base, final)

    def _finalize_save(self, file_path, text: str, edits: list, want: dict, idx,
                       syn: str, encoding: str) -> bool:
        """الترميز + BOM + التحقق بعد البناء + الكتابة. أي شك ⇒ استثناء بلا كتابة."""
        enc = encoding or "utf-8"
        low = enc.lower().replace("_", "-")
        if self.has_bom and low in ("utf-8", "utf8"):
            enc = "utf-8-sig"
        if not edits:
            with open(file_path, "wb") as f:
                f.write(self.original_bytes)
            self._disk_digest = self._digest_of(file_path)
            return True
        body = text[1:] if text.startswith("\ufeff") else text
        shift = len(text) - len(body)
        result = apply_spans(body, [(s - shift, e_ - shift, v) for s, e_, v in edits])
        # تحقّق بعد البناء: الملف صالح وكل قيمة كما أُريدت
        label = TS.SYNTAX_LABELS.get(syn, "JSON")
        try:
            data = TS.data_any(result, syn, self.file_path)
        except Exception as exc:
            raise ValueError("الحفظ أنتج {} غير صالح — أُلغي: {}".format(label, exc)) from exc
        if syn == TS.CSV and len(data) != idx.containers.get((), ("list", 0))[1]:
            raise ValueError("الحفظ غيّر عدد صفوف CSV — أُلغي.")
        for pt, v in want.items():
            try:
                node = TS.lookup(data, pt)
            except (KeyError, IndexError, TypeError):
                raise ValueError("تحقّق الحفظ فشل عند {} — أُلغي.".format(_fmt(pt)))
            if not TS.values_equal(node, v, syn):
                raise ValueError("تحقّق الحفظ فشل عند {} — أُلغي.".format(_fmt(pt)))
        if enc == "utf-8-sig":
            result = "\ufeff" + result
            enc = "utf-8"
        self.last_save_note = ""
        try:
            result.encode(enc)
        except UnicodeEncodeError:
            # ترميز قديم (cp1252 / Shift-JIS…) لا يحمل العربية ⇒ UTF-8 بدل رفض الحفظ
            self.last_save_note = ("حُفظ بترميز UTF-8 لأن ترميز الملف الأصلي ({}) لا يحمل العربية — "
                                   "تأكد أن اللعبة تقرأ UTF-8".format(enc.upper()))
            enc = "utf-8"
        with open(file_path, "w", encoding=enc, errors="strict", newline="") as f:
            f.write(result)
        self._disk_digest = self._digest_of(file_path)
        return True

    def save(self, file_path, entries, encoding="utf-8"):
        if self.index is None:
            raise ValueError("حمّل الملف أولاً.")
        self._guard_external_change(file_path)
        idx, text = self.index, self.original_content
        syn = self.syntax
        delim = TS.sniff_delimiter(text, self.file_path) if syn == TS.CSV else ","
        edits: list = []
        want: dict = {}
        put = self._writer(idx, text, syn, delim, edits, want)

        for e in entries or []:
            if not self._entry_is_writable(e):
                continue
            p0, s0 = self._entry_anchor(e, idx)
            if p0 is None:
                continue
            final = self._to_raw(e.get("translated", ""), e.get("nl") or self._nl_style(s0.value))
            wpos, tgt = self._entry_target(e)
            if e.get("type") == "json_path_name":
                self._write_name_entry(e, idx, put, final, s0, wpos)
            else:
                self._write_value_entry(e, idx, put, final, s0, wpos, tgt)

        return self._finalize_save(file_path, text, edits, want, idx, syn, encoding)

    def get_file_info(self) -> dict:
        return {
            "format": "{} بالمثال — {}".format(
                {"yaml": "YAML", "csv": "CSV"}.get(self.syntax, "JSON"), self.detected_pattern),
            "encoding": getattr(self, "encoding", "utf-8"),
            "total_entries": len(self.entries),
            "hidden_fields": self.hidden_count,
            "linked_fields": self.linked_count,
            "file_size": os.path.getsize(self.file_path) if self.file_path else 0,
        }

    @staticmethod
    def get_supported_extensions():
        return [".json", ".yaml", ".yml", ".csv", ".tsv"]


def _path_tuple(s: str):
    segs = parse_path(s)
    if any(is_wild(x) for x in segs):
        raise ValueError("مسار عام في موضع مسار محدد")
    return segs
