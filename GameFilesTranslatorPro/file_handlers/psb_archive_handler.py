#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج أرشيف السيناريو (M2 / Kirikiri Z):  <name>_info.psb.m  +  <name>_body.bin

  • info.psb.m : فهرس PSB (مغلّف بـ MDF مشفّر) فيه file_info = {اسم: [إزاحة, حجم]}
  • body.bin   : كتل MDF متتالية، كل كتلة ملف سيناريو (PSB) مشفّر ببذرة مستقلة

بذرة التشفير = المفتاح + اسم الملف (+ لاحقة expire_suffix_list للملفات الداخلية، مثل ".scn.m").
نصوص الحوار في scenes[*].texts[*][1][لغة] = [اسم_العرض|null, النص, العرض]
ونصوص الاختيارات في scenes[*].selects[*].language[لغة].

عند الحفظ يُعاد بناء الكتل المعدّلة فقط (بقية الكتل تُنسخ بايتاً ببايت) ثم يُكتب body جديد
وفهرس info محدَّث بالإزاحات الجديدة.
"""

from utils.errors import swallowed as _swallowed
import os
from collections import Counter

from .base_handler import FileHandler
from .psb_format import (Psb, PsbError, PStr, mdf_decode, mdf_encode, is_mdf,
                         DEFAULT_KEY_LENGTH)

__all__ = ["PsbArchiveHandler", "PsbKeyError"]

_UNTRANSLATED = "{UNTRANSLATED}"


class PsbKeyError(ValueError):
    """المفتاح غير مُدخَل أو غير صحيح."""


def _vis_len(s: str) -> int:
    return len(s.replace("\\n", ""))


class PsbArchiveHandler(FileHandler):
    SUPPORTED_EXTENSIONS = [".m", ".bin"]

    def __init__(self):
        super().__init__()
        self.encoding = "utf-8"
        self.has_bom = False
        self.assets: list = []
        self.type_counts = Counter()
        self.generic_mono = False
        self.key: str = ""
        self.lang_index: int | None = None
        self.langs: list = []                  # تسميات خانات اللغة (للواجهة)
        self.info_path = self.body_path = ""
        self._files: dict = {}                 # asset id → {name, psb, root, blob, kl, order}
        self._info_psb = None
        self._info_kl_raw = DEFAULT_KEY_LENGTH
        self._suffix = ""
        self._pending: dict = {}

    # ── الكشف ────────────────────────────────────────────────
    @staticmethod
    def locate_pair(path: str):
        d, n = os.path.split(path)
        low = n.lower()
        if low.endswith("_info.psb.m"):
            info, body = path, os.path.join(d, n[:-len("_info.psb.m")] + "_body.bin")
        elif low.endswith("_body.bin"):
            body, info = path, os.path.join(d, n[:-len("_body.bin")] + "_info.psb.m")
        else:
            return None
        return (info, body) if os.path.isfile(info) and os.path.isfile(body) else None

    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        return cls.locate_pair(file_path) is not None

    def set_key(self, text):
        self.key = (text or "").strip()

    def set_language(self, index: int):
        self.lang_index = int(index)

    # ── القراءة ──────────────────────────────────────────────
    def load(self, file_path: str) -> list:
        pair = self.locate_pair(file_path)
        if not pair:
            raise ValueError("لم أجد زوج الملفات: *_info.psb.m و *_body.bin في نفس المجلد.")
        self.info_path, self.body_path = pair
        self.file_path = file_path
        self.original_bytes = b""
        self.original_content = ""
        self.entries, self.assets, self._files, self.type_counts = [], [], {}, Counter()

        with open(self.info_path, "rb") as info_fh:
            info_blob = info_fh.read()
        if not is_mdf(info_blob):
            raise ValueError("ملف info ليس بصيغة MDF.")
        info_name = os.path.basename(self.info_path)
        try:
            raw, kl = mdf_decode(info_blob, self.key + info_name)
        except PsbError as exc:
            raise PsbKeyError("مفتاح التشفير مطلوب أو غير صحيح." if self.key else
                              "الملف مشفّر — أدخل مفتاح التشفير.") from exc
        self._info_kl_raw = kl          # 131 / None (تدفق كامل) / 0 (غير مشفّر)
        try:
            self._info_psb = Psb(raw)
            root = self._info_psb.root
            finfo = root["file_info"]
        except Exception as exc:
            raise PsbKeyError(f"فهرس الأرشيف غير مقروء (مفتاح خاطئ؟): {exc}") from exc
        suf = root.get("expire_suffix_list") or [""]
        self._suffix = suf[0] if suf else ""

        with open(self.body_path, "rb") as body_fh:
            body = body_fh.read()
        names = list(finfo.keys())
        scn_ids = []
        for n in names:
            off, size = finfo[n]
            blob = body[off:off + size]
            if len(blob) != size:
                raise ValueError(f"ملف body أقصر من المتوقع (الملف {n}).")
            rec = {"name": n, "blob": blob, "psb": None, "root": None, "kl": kl, "order": off,
                   "seed": self.key + n + self._suffix, "kind": "other"}
            try:
                if is_mdf(blob):
                    data = None
                    for seed in dict.fromkeys((self.key + n + self._suffix, self.key + n)):
                        try:
                            data, fkl = mdf_decode(blob, seed)
                            rec["kl"], rec["seed"] = fkl, seed
                            break
                        except PsbError:
                            continue
                    if data is None:
                        raise PsbError("seed")
                else:
                    data = blob
                    rec["kl"] = None
                    rec["plain"] = True
                if data[:4] == b"PSB\0":
                    ps = Psb(data)
                    rec["kind"], rec["root"] = self._classify(n, ps)
                    if rec["root"] is not None:
                        rec["psb"] = ps
            except Exception:
                _swallowed()
                rec["kind"], rec["root"] = "other", None
            self._files[n] = rec
            if rec["root"] is not None:
                scn_ids.append(n)
        if not scn_ids:
            raise PsbKeyError("لم يُعثر على ملفات نصوص قابلة للترجمة — تأكّد من المفتاح.")

        self._select_and_build(scn_ids)
        self.type_counts = Counter({"ملفات أخرى (psb)": sum(1 for r in self._files.values() if r["kind"] != "scn")})
        if not self.type_counts["ملفات أخرى (psb)"]:
            self.type_counts = Counter()
        return self.entries

    def _select_and_build(self, scn_ids):
        """يحدد خانة اللغة ويبني الجدول. الخانة الافتراضية الفارغة لا تمنع الفتح."""
        self._detect_languages(scn_ids)
        self._build_entries(scn_ids)
        if not self._has_texts():
            # الخانة الافتراضية (en أو الثانية) فارغة في هذه اللعبة: لا نمنع الفتح — ننتقل لأول خانة فيها نصوص
            counts = self.slot_counts(scn_ids)
            order = [self.lang_index] + [i for i in range(1, len(counts)) if i != self.lang_index] + [0]
            best = next((i for i in order if i is not None and 0 <= i < len(counts) and counts[i]), None)
            if best is None:
                raise ValueError("الأرشيف فُتح بنجاح لكن لا توجد نصوص في أي خانة لغة "
                                 f"({len(counts)} خانة، {len(scn_ids)} ملف نصوص).")
            self.lang_index = best
            self.entries, self.assets = [], []
            self._build_entries(scn_ids)

    @classmethod
    def _classify(cls, name, ps):
        """(kind, view): scn | table (قاموس مفتاح→[نص لكل لغة]) | subtitle | other."""
        view = cls._scn_view(ps)
        if view is not None:
            return "scn", view
        root = ps.root
        if isinstance(root, list) and root and isinstance(root[0], list) and \
                [str(x) for x in root[0]] == ["simple", ""] and len(root) > 1:
            return "subtitle", root
        if isinstance(root, dict) and len(root) >= 3:
            good = sum(1 for v in root.values() if isinstance(v, list) and len(v) >= 2
                       and all(x is None or isinstance(x, str) for x in v))
            if good >= 0.8 * len(root):
                return "table", root
        return "other", None

    @staticmethod
    def _scn_view(ps):
        """عرض خفيف لملف سيناريو: {scenes:[{texts:[[speaker, langs]], selects:[...]}], llmap}.
        يتجاوز فروع lines/nexts… الثقيلة ولا يحلّلها."""
        try:
            top = ps.walk_dict(ps.root_pos)
            if "scenes" not in top:
                return None
            view = {"scenes": [], "llmap": None}
            if "llmap" in top:
                view["llmap"] = ps.value_at(top["llmap"])
            for sp in ps.walk_list(top["scenes"]):
                sc = ps.walk_dict(sp)
                texts, selects = [], []
                if "texts" in sc and ps.type_at(sc["texts"]) == 0x20:
                    for tp in ps.walk_list(sc["texts"]):
                        items = ps.walk_list(tp)
                        sp_ = ps.value_at(items[0]) if items else None
                        langs = ps.value_at(items[1]) if len(items) > 1 else None
                        texts.append([sp_, langs])
                if "selects" in sc and ps.type_at(sc["selects"]) == 0x20:
                    selects = ps.value_at(sc["selects"])
                view["scenes"].append({"texts": texts, "selects": selects})
            return view
        except (PsbError, IndexError, KeyError, ValueError):
            return None

    def _detect_languages(self, scn_ids):
        labels = ["ja (الأصل)"]
        lf = self._files.get("language")
        if lf is not None:
            try:
                r = Psb(mdf_decode(lf["blob"], lf["seed"])[0]).root
                pf = [str(x.get("prefix", "")) for x in r if isinstance(x, dict)]
                if len(pf) > 1:
                    labels = [("ja (الأصل)" if pf[0] in ("jp", "ja") else pf[0])] + pf[1:]
            except Exception:
                _swallowed()
        k = self._slot_total(scn_ids)                 # العدد الفعلي لخانات اللغة في النصوص
        for n in ([] if len(labels) > 1 else [x for x in scn_ids if self._files[x]["kind"] == "scn"]):
            lm = self._files[n]["root"].get("llmap") or []
            if lm:
                found = []
                for m in lm:
                    nm = m.get("name", "") if isinstance(m, dict) else ""
                    base = nm.rsplit(".", 1)[0]
                    found.append(base.rsplit("_", 1)[-1] if "_" in base else base)
                # llmap قد يذكر الأصل أيضاً: إن ساوى عدد الخانات فخانته 0 هي الأصل نفسه،
                # وإلا انزاحت كل التسميات بخانة (en تشير لخانة zh مثلاً فتُكتب الترجمة في لغة أخرى)
                if k and len(found) == k:
                    labels = [("ja (الأصل)" if found[0] in ("jp", "ja") else f"{found[0]} (الأصل)")] + found[1:]
                else:
                    labels += found
                break
        if len(labels) == 1 and k:                # بلا llmap: خمّن من أكبر عدد خانات
            labels = ["ja (الأصل)"] + [f"lang{i}" for i in range(1, k)]
        if k > len(labels):                       # خانات بلا تسمية لا تُخفى
            labels += [f"lang{i}" for i in range(len(labels), k)]
        self.langs = labels
        if self.lang_index is None or not (0 <= self.lang_index < len(labels)):
            self.lang_index = labels.index("en") if "en" in labels else (1 if len(labels) > 1 else 0)

    def _slot_total(self, scn_ids) -> int:
        """أكبر عدد خانات لغة في نصوص السيناريو (0 إن لم توجد)."""
        k = 0
        for n in [x for x in scn_ids if self._files[x]["kind"] == "scn"]:
            for s in self._files[n]["root"]["scenes"]:
                for t in s.get("texts", []):
                    if isinstance(t, list) and len(t) > 1 and isinstance(t[1], list):
                        k = max(k, len(t[1]))
        return k

    @staticmethod
    def _slot(t, li):
        langs = t[1] if len(t) > 1 and isinstance(t[1], list) else None
        if not langs or li >= len(langs):
            return None
        sl = langs[li]
        return sl if isinstance(sl, list) and len(sl) >= 2 and isinstance(sl[1], str) else None

    def _build_entries(self, scn_ids):
        li = self.lang_index
        names_seen = {}
        for n in scn_ids:
            rec = self._files[n]
            kind = rec["kind"]
            a = {"id": len(self.assets), "name": n, "type": {"scn": "scn", "table": "نصوص الواجهة", "subtitle": "ترجمات فيديو"}[kind],
                 "path_id": len(self.assets), "file": n, "kind": kind, "fmt": f"{self.langs[li]}",
                 "count": 0, "status": ""}
            self.assets.append(a)
            rec["asset"] = a["id"]
            k = 0
            if kind == "table":
                for key, v in rec["root"].items():
                    if isinstance(v, list) and li < len(v) and isinstance(v[li], str) and v[li].strip():
                        k += 1
                        self.entries.append({"key": f"{n}:{key}", "value": str(v[li]), "path": f"{a['id']}:k:{key}",
                                             "type": "psb_table", "asset": a["id"], "unity_kind": "table",
                                             "context": "", "loc": ["k", key, 0]})
            elif kind == "subtitle":
                col = 5 + li
                for ri, row in enumerate(rec["root"][1:], 1):
                    if isinstance(row, list) and col < len(row) and isinstance(row[col], str) and row[col].strip():
                        k += 1
                        self.entries.append({"key": f"{n}#{k}", "value": str(row[col]), "path": f"{a['id']}:r:{ri}",
                                             "type": "psb_subtitle", "asset": a["id"], "unity_kind": "subtitle",
                                             "context": str(row[5]) if len(row) > 5 and li else "", "loc": ["r", ri, 0]})
            for si, sc in enumerate(rec["root"]["scenes"] if kind == "scn" else []):
                for ti, t in enumerate(sc.get("texts") or []):
                    sl = self._slot(t, li)
                    if sl is None or not sl[1].strip():
                        continue
                    k += 1
                    self.entries.append({
                        "key": f"{n}#{k}", "value": str(sl[1]), "path": f"{a['id']}:t:{si}/{ti}",
                        "type": "psb_text", "asset": a["id"], "unity_kind": "scn",
                        "context": str(t[0]) if isinstance(t[0], str) else "",
                        "loc": ["t", si, ti]})
                    if li >= 1 and isinstance(sl[0], str) and sl[0].strip():
                        names_seen.setdefault(str(sl[0]), 0)
                        names_seen[str(sl[0])] += 1
                for ki, sel in enumerate(sc.get("selects") or []):
                    lang = sel.get("language") if isinstance(sel, dict) else None
                    if not isinstance(lang, list) or li >= len(lang) or not isinstance(lang[li], dict):
                        continue
                    tx = lang[li].get("text")
                    if not isinstance(tx, str) or not tx.strip() or tx.startswith(_UNTRANSLATED):
                        continue
                    k += 1
                    self.entries.append({
                        "key": f"{n}#{k} (اختيار)", "value": str(tx), "path": f"{a['id']}:s:{si}/{ki}",
                        "type": "psb_select", "asset": a["id"], "unity_kind": "scn",
                        "context": "", "loc": ["s", si, ki]})
            a["count"] = k
            if not k:
                a["status"] = "لا نصوص"
        if names_seen:
            a = {"id": len(self.assets), "name": "أسماء المتحدثين", "type": "names",
                 "path_id": len(self.assets), "file": "", "kind": "names", "fmt": self.langs[li],
                 "count": len(names_seen), "status": ""}
            self.assets.append(a)
            for nm in sorted(names_seen):
                self.entries.append({"key": f"name:{nm}", "value": nm, "path": f"{a['id']}:n:{nm}",
                                     "type": "psb_name", "asset": a["id"], "unity_kind": "names",
                                     "context": f"×{names_seen[nm]}", "loc": ["n", nm]})

    def _text_ids(self) -> list:
        """كل ملفات النصوص (سيناريو + جداول الواجهة + ترجمات الفيديو) بترتيب الأرشيف."""
        return [n for n, r in self._files.items() if r.get("root") is not None]

    def _has_texts(self) -> bool:
        return any(e.get("type") != "psb_name" for e in self.entries)

    def slot_counts(self, ids=None) -> list:
        """عدد النصوص في كل خانة لغة (للواجهة وللاختيار التلقائي). لا يغيّر الحالة الحالية."""
        ids = self._text_ids() if ids is None else ids
        keep = (self.lang_index, self.entries, self.assets, {n: r.get("asset") for n, r in self._files.items()})
        counts = []
        try:
            for li in range(len(self.langs)):
                self.lang_index, self.entries, self.assets = li, [], []
                self._build_entries(ids)
                counts.append(sum(1 for e in self.entries if e.get("type") != "psb_name"))
        finally:
            self.lang_index, self.entries, self.assets, assets_of = keep
            for n, a in assets_of.items():
                if a is not None:
                    self._files[n]["asset"] = a
        return counts

    def apply_language(self, index: int) -> list:
        """يعيد بناء الجدول لخانة لغة أخرى دون إعادة فك الأرشيف."""
        self.lang_index = int(index)
        self.entries, self.assets = [], []
        # كان يعيد ملفات السيناريو فقط فتختفي جداول الواجهة وترجمات الفيديو عند تغيير اللغة
        self._build_entries(self._text_ids())
        return self.entries

    # ── الحفظ ────────────────────────────────────────────────
    @staticmethod
    def _changed(e):
        tr = e.get("translated", "")
        return bool(tr) and tr != e.get("value", "")

    def _collect(self, entries):
        by_loc, names = {}, {}
        for e in entries or []:
            if not self._changed(e):
                continue
            loc = e.get("loc")
            if not loc:
                continue
            if loc[0] == "n":
                names[loc[1]] = e["translated"]
            else:
                by_loc[(e.get("asset"), loc[0], loc[1], loc[2])] = e["translated"]
        return by_loc, names

    def _edit_file(self, rec, by_loc, names):
        """يرجع bytes PSB الجديد للملف أو None إن لم يتغيّر شيء."""
        aid, li = rec["asset"], self.lang_index
        sedits, iedits = [], {}

        def put_str(ref, new):
            if isinstance(ref, PStr) and str(ref) != new:
                sedits.append((ref, new))

        def put_int(ref, old_text, new_text, vis):
            if ref is not None and hasattr(ref, "pos") and getattr(ref, "nbytes", 0):
                same = (int(ref) == (_vis_len(old_text) if vis else len(old_text)))
                if same:
                    iedits[ref] = _vis_len(new_text) if vis else len(new_text)

        if rec["kind"] == "table":
            for key, v in rec["root"].items():
                tr = by_loc.get((aid, "k", key, 0))
                if tr is not None and isinstance(v, list) and li < len(v):
                    put_str(v[li], tr)
        elif rec["kind"] == "subtitle":
            for ri, row in enumerate(rec["root"]):
                tr = by_loc.get((aid, "r", ri, 0))
                if tr is not None and 5 + li < len(row):
                    put_str(row[5 + li], tr)
        for si, sc in enumerate(rec["root"]["scenes"] if rec["kind"] == "scn" else []):
            for ti, t in enumerate(sc.get("texts") or []):
                sl = self._slot(t, li)
                if sl is None:
                    continue
                tr = by_loc.get((aid, "t", si, ti))
                if tr is not None:
                    old = str(sl[1])
                    put_str(sl[1], tr)
                    if len(sl) > 2:
                        put_int(sl[2], old, tr, True)
                if li >= 1 and isinstance(sl[0], str) and str(sl[0]) in names:
                    put_str(sl[0], names[str(sl[0])])
            for ki, sel in enumerate(sc.get("selects") or []):
                tr = by_loc.get((aid, "s", si, ki))
                if tr is None:
                    continue
                d = sel["language"][li]
                old = str(d.get("text", ""))
                for fld in ("text", "searchtext", "speechtext"):
                    if isinstance(d.get(fld), str) and str(d[fld]) == old:
                        put_str(d[fld], tr)
                put_int(d.get("textlength"), old, tr, False)
        if not sedits and not iedits:
            return None
        return rec["psb"].rebuild(sedits, iedits)

    def build_pair(self, entries):
        """يرجع (info_bytes, body_bytes)."""
        by_loc, names = self._collect(entries)
        order = sorted(self._files.values(), key=lambda r: r["order"])
        body = bytearray()
        root = self._info_psb.root
        finfo = root["file_info"]
        for rec in order:
            blob = rec["blob"]
            if rec["kind"] != "other" and (by_loc or names):
                raw = self._edit_file(rec, by_loc, names)
                if raw is not None:
                    blob = raw if rec.get("plain") else mdf_encode(
                        raw, rec["seed"], rec["kl"])
            finfo[rec["name"]][0] = len(body)
            finfo[rec["name"]][1] = len(blob)
            body += blob
        info_raw = self._info_psb.rebuild_entries(root)
        info_blob = mdf_encode(info_raw, self.key + os.path.basename(self.info_path),
                               self._info_kl_raw)
        return info_blob, bytes(body)

    def save(self, file_path: str, entries: list, encoding: str = "utf-8"):
        info, body = self.build_pair(entries)
        with open(file_path, "wb") as f:
            f.write(info)
        self._pending = {os.path.basename(self.body_path): body}
        return True

    # ربط مع الواجهة: اسم المخرجات + الملفات المرافقة
    def output_path(self, source: str, lang: str) -> str:
        d = os.path.join(os.path.dirname(self.info_path or source), f"translated_{lang}")
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, os.path.basename(self.info_path))

    def write_companions(self, out_path: str):
        d = os.path.dirname(out_path)
        for name, data in self._pending.items():
            tmp = os.path.join(d, f".{name}.tmp")
            with open(tmp, "wb") as f:
                f.write(data)
                f.flush(); os.fsync(f.fileno())
            os.replace(tmp, os.path.join(d, name))
        self._pending = {}

    # ── معلومات ──────────────────────────────────────────────
    def get_file_info(self) -> dict:
        return {
            "format": "M2 Scenario Archive (PSB/MDF)",
            "encoding": self.encoding,
            "total_entries": len(self.entries),
            "assets": len(self.assets),
            "language": self.langs[self.lang_index] if self.langs and self.lang_index is not None else "",
            "file_size": os.path.getsize(self.body_path) if self.body_path else 0,
        }

    @staticmethod
    def get_supported_extensions() -> list:
        return list(PsbArchiveHandler.SUPPORTED_EXTENSIONS)
