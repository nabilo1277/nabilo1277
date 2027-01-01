#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
تصدير الأسطر غير المترجمة واستيرادها — بربط ثابت يعيد كل ترجمة إلى سطرها الأصلي.

المشكلة القديمة: الاستيراد كان يعتمد على الترتيب فقط، فأي سطر يُترجم بين التصدير والاستيراد،
أو أي سطر يُسقطه المترجم/الذكاء الاصطناعي، يُزيح كل الترجمات التالية إلى أسطر خاطئة.

الحل:
  1) «خريطة تصدير» تُحفظ في مجلد بيانات البرنامج (لا بجانب الملف) لكل ملف لعبة:
     مفتاح كل سطر مصدَّر + رقمه + بصمة نصّه الأصلي. عند الاستيراد تُستعمل الخريطة،
     فلا تهمّ التعديلات التي حدثت بعد التصدير ولا اسم الملف المترجَم.
  2) صيغة «مرقّمة» اختيارية: «[12] النص» — كل سطر يُطابَق برقمه حتى لو أُسقطت أسطر.
  3) تنظيف موحّد: BOM/UTF-16، علامات الاتجاه، كسر السطر الحقيقي → \\n، مسافات الأطراف.
  4) فحص المتغيرات: السطر الذي فقد {x} أو %d أو وسماً يُعلَّم «تقريبي — للمراجعة».
  5) الأسطر «التقريبية» (مطابقة جزئية من الذاكرة) تُصدَّر مع غير المترجم.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import hashlib
import json
import os
import re
import time
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from utils.status import Status, get as _st

MANIFEST_VERSION = 1
KEEP_MANIFESTS = 8                     # آخر 8 تصديرات لكل ملف

_BIDI_RE = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069\u061c\ufeff]")
_NUM_RE = re.compile(r"^\s*[\[【(]\s*([0-9\u0660-\u0669\u06F0-\u06F9]+)\s*[\]】)]\s?(.*)$")
_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_PH_RE = re.compile(
    r"\{[^{}\n]{0,80}\}"                      # {0} {name}
    r"|%[-+#0 ]*\d*(?:\.\d+)?[sdifgexXuoc]"   # printf
    r"|%\d+\$[sd]"                            # %1$s
    r"|%[A-Za-z_]\w*%"                        # %name%
    r"|\$\{[^}\n]{0,80}\}"                    # ${var}
    r"|<[^<>\n]{1,120}>"                      # وسوم
    r"|\[[A-Za-z_/][^\]\n]{0,40}\]"           # [color] [/b]
)


# ══════════════════════════════════════════════════════════════════
#  الاختيار
# ══════════════════════════════════════════════════════════════════

def needs_translation(entry: dict) -> bool:
    """يحتاج ترجمة = بلا ترجمة (وليس متجاوَزاً)، أو فشلت ترجمته، أو ترجمته «تقريبية»
    من ذاكرة الترجمة (تُصدَّر لتُترجم من جديد، وتحلّ الترجمة المستوردة محلّها)."""
    st = _st(entry)
    if st == Status.SKIP:
        return False
    if st in (Status.ERROR, Status.FUZZY):
        return True
    return not str(entry.get("translated", "") or "").strip()


def select_untranslated(entries) -> List[int]:
    return [i for i, e in enumerate(entries) if needs_translation(e)]


def text_hash(text: str) -> str:
    return hashlib.sha1(str(text or "").encode("utf-8")).hexdigest()[:12]


# ══════════════════════════════════════════════════════════════════
#  الكتابة
# ══════════════════════════════════════════════════════════════════

def export_lines(entries, indices: Sequence[int], numbered: bool = False) -> List[str]:
    out = []
    for n, i in enumerate(indices, 1):
        v = str(entries[i].get("value", "") or "")
        v = v.replace("\r\n", "\\n").replace("\r", "\\n").replace("\n", "\\n")
        out.append("[{}] {}".format(n, v) if numbered else v)
    return out


def export_tsv_rows(entries, indices: Sequence[int]) -> List[List[str]]:
    """صفوف TSV ثنائية اللغة: [ID, Source_EN, Target_AR] — Target فارغ ليُملأ خارجاً."""
    rows = []
    for i in indices:
        k = str(entries[i].get("key", "") or "").strip()
        # fallback ID if no key: R<row>_C<col>
        if not k:
            k = str(entries[i].get("key", "") or f"R{int(entries[i].get('row',0))+1}")
        v = str(entries[i].get("value", "") or "")
        # Crowdin/Excel: keep real line breaks as \n literal for TSV safety
        v = v.replace("\r\n", "\\n").replace("\r", "\\n").replace("\n", "\\n")
        rows.append([k, v, ""])
    return rows


def detect_delimiter(text: str) -> str:
    """فاصل TSV/CSV: من **سطر الترويسة** أولاً (Tab أو ; أو ,)، وإلا من العيّنة.

    العدّ على 2000 حرف كان يخطئ: نص إنجليزي كثير الفواصل داخل CSV بفاصلة منقوطة (إعداد Excel
    العربي/الأوروبي) يرجّح «,» فيُقرأ الملف عموداً واحداً."""
    if text.startswith("\ufeff"):
        text = text[1:]
    head = text.lstrip("\r\n").split("\n", 1)[0]
    counts = {d: head.count(d) for d in ("\t", ";", ",")}
    best = max(counts, key=lambda d: counts[d])
    if counts[best] > 0:
        return best
    sample = text[:2000]
    if "\t" in sample and sample.count("\t") >= sample.count(","):
        return "\t"
    return ";" if sample.count(";") > sample.count(",") else ","


def export_table_rows(entries, indices: Sequence[int], with_context: bool = False):
    """(الترويسة، الصفوف). مع السياق: ID / Source_EN / Context / Target_AR — الهدف آخر عمود دائماً
    (الاستيراد بالترتيب يقرأ العمود الأخير). السياق ملاحظة المطوّر (#+ في .sui) وتتجاهله عملية الاستيراد."""
    rows = export_tsv_rows(entries, indices)
    if not with_context:
        return ["ID", "Source_EN", "Target_AR"], rows
    out = []
    for i, (k, v, t) in zip(indices, rows):
        ctx = str(entries[i].get("context", "") or "")
        out.append([k, v, ctx.replace("\r\n", " ").replace("\n", " ").strip(), t])
    return ["ID", "Source_EN", "Context", "Target_AR"], out


def parse_tsv_text(text: str):
    """يقرأ TSV/CSV ثنائي اللغة ويعيد {key: translation} أو None.
    يقبل: ID/Source_EN/Target_AR أو key/original/translation أو أي ترويسة فيها
    عمود للمفتاح وآخر للترجمة. الفاصل Tab أو فاصلة، مع BOM."""
    import csv, io
    # strip BOM
    if text.startswith("\ufeff"):
        text = text[1:]
    delim = detect_delimiter(text)
    try:
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delim))
    except Exception:
        return None
    if not rows or len(rows) < 2:
        return None
    # normalize header
    hdr = [h.strip().lower() for h in rows[0]]
    # map columns: id/key -> 0, source/original -> 1, target/translation -> 2
    id_keys = {"id", "key", "keys", "string_id", "identifier", "tag"}
    src_keys = {"source_en", "source", "original", "en", "english", "value", "text", "src"}
    tgt_keys = {"target_ar", "target", "translation", "translated", "ar", "arabic", "tgt"}
    def find(keys):
        for k in keys:
            if k in hdr:
                return hdr.index(k)
        return -1
    id_col = find(id_keys)
    src_col = find(src_keys)
    tgt_col = find(tgt_keys)
    # fallback by position: 0,1,2
    if tgt_col == -1:
        # last column as target
        tgt_col = len(hdr) - 1
    if id_col == -1:
        id_col = 0
    out = {}
    for r in rows[1:]:
        if not r or all(not c.strip() for c in r):
            continue
        # pad
        while len(r) <= max(id_col, tgt_col):
            r.append("")
        k = r[id_col].strip() if id_col < len(r) else ""
        t = r[tgt_col].strip() if tgt_col < len(r) else ""
        if k and t:
            out[k] = t
        elif not k and t:
            # no key: try to map by order later — store with empty key skip
            continue
    return out if out else None


def parse_tsv_ordered(text: str):
    """يعيد قائمة الترجمات بالترتيب (العمود الأخير) — للملفات بلا عمود ID."""
    import csv, io
    if text.startswith("\ufeff"):
        text = text[1:]
    delim = detect_delimiter(text)
    try:
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delim))
    except Exception:
        return None
    if not rows or len(rows) < 2:
        return None
    # header detection: if first row looks like header, skip it
    hdr = [h.strip().lower() for h in rows[0]]
    has_header = any(h in {"id","key","source_en","source","target_ar","target","translation","original"} for h in hdr)
    start = 1 if has_header else 0
    out = []
    for r in rows[start:]:
        if not r:
            continue
        # last column is translation
        t = r[-1].strip() if r else ""
        # if all columns empty skip, but keep empty string as placeholder to preserve count
        if any(c.strip() for c in r):
            out.append(t)
    return out


def build_manifest(entries, indices: Sequence[int], source_file: str, export_path: str,
                   numbered: bool) -> dict:
    return {
        "version": MANIFEST_VERSION,
        "created": time.time(),
        "source_file": os.path.abspath(source_file) if source_file else "",
        "export_file": os.path.basename(export_path or ""),
        "numbered": bool(numbered),
        "count": len(indices),
        "items": [{"i": i, "k": str(entries[i].get("key", "") or ""),
                   "h": text_hash(entries[i].get("value", ""))} for i in indices],
    }


class ManifestStore:
    """خرائط التصدير لكل ملف لعبة في مجلد بيانات البرنامج."""

    def __init__(self, root: Optional[os.PathLike] = None):
        if root is None:
            try:
                from utils.progress_store import ProgressStore
                root = ProgressStore.default_root().parent / "exports"
            except Exception:  # pragma: no cover
                _swallowed()
                root = Path.home() / ".game_translator_exports"
        self.root = Path(root)

    def _file_for(self, source_file: str) -> Path:
        try:
            from utils.progress_store import ProgressStore
            canon = ProgressStore.canonical_path(source_file)
        except Exception:  # pragma: no cover
            _swallowed()
            canon = os.path.abspath(source_file)
        name = re.sub(r"[^\w.-]+", "_", os.path.basename(canon))[:40] or "source"
        return self.root / "{}_{}.exports.json".format(name, hashlib.sha1(canon.encode("utf-8")).hexdigest()[:12])

    def load_all(self, source_file: str) -> List[dict]:
        p = self._file_for(source_file)
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return [m for m in data.get("exports", []) if m.get("version") == MANIFEST_VERSION]
        except Exception:
            _swallowed()
            return []

    def add(self, source_file: str, manifest: dict) -> Path:
        p = self._file_for(source_file)
        p.parent.mkdir(parents=True, exist_ok=True)
        items = [manifest] + self.load_all(source_file)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"exports": items[:KEEP_MANIFESTS]}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
        return p


# ══════════════════════════════════════════════════════════════════
#  القراءة والتحليل
# ══════════════════════════════════════════════════════════════════

def read_text(path: str) -> str:
    """يقرأ UTF-8 (مع BOM أو بدونه) وUTF-16، وإلا Windows-1256 للعربية القديمة."""
    raw = Path(path).read_bytes()
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        try:
            return raw.decode("cp1256")
        except UnicodeDecodeError:
            return raw.decode("utf-8", errors="replace")


def clean_line(text: str) -> str:
    return _BIDI_RE.sub("", text or "").strip()


def parse_numbered(text: str) -> Optional[Dict[int, str]]:
    """«[n] نص» ⇒ {n: نص}. الأسطر بلا رقم تُلحق بالسابق (ترجمة قُسمت على سطرين).
    يُرجع None إن لم يكن الملف مرقّماً."""
    lines = [_BIDI_RE.sub("", l) for l in text.splitlines()]
    nonblank = [l for l in lines if l.strip()]
    if not nonblank:
        return None
    hits = sum(1 for l in nonblank if _NUM_RE.match(l))
    if hits == 0 or hits * 10 < len(nonblank) * 6:      # أقل من 60% مرقّم ⇒ ليس ملفاً مرقّماً
        return None
    out: Dict[int, str] = {}
    last = None
    for l in lines:
        m = _NUM_RE.match(l)
        if m:
            n = int(m.group(1).translate(_AR_DIGITS))
            out[n] = m.group(2).strip()
            last = n
        elif l.strip() and last is not None:
            out[last] = (out[last] + "\\n" + l.strip()) if out[last] else l.strip()
    return out


def parse_plain(text: str, expected: int) -> Tuple[Optional[List[str]], str]:
    """سطر لكل نص. إن لم يطابق العدد ⇒ جرّب كتلاً تفصلها أسطر فارغة (ChatGPT)."""
    lines = [_BIDI_RE.sub("", l).rstrip("\r") for l in text.splitlines()]
    while lines and not lines[-1].strip():
        lines.pop()
    while lines and not lines[0].strip():
        lines.pop(0)
    if len(lines) == expected:
        return [l.strip() for l in lines], "lines"
    blocks, cur = [], []
    for l in lines:
        if l.strip():
            cur.append(l.strip())
        elif cur:
            blocks.append("\\n".join(cur))
            cur = []
    if cur:
        blocks.append("\\n".join(cur))
    if len(blocks) == expected and any(not l.strip() for l in lines):
        return blocks, "blocks"
    return None, "lines={} blocks={}".format(len(lines), len(blocks))


def count_plain(text: str) -> Tuple[int, int]:
    lines = [l for l in text.splitlines()]
    while lines and not lines[-1].strip():
        lines.pop()
    blocks = len([b for b in re.split(r"\n\s*\n", "\n".join(lines)) if b.strip()])
    return len(lines), blocks


# ══════════════════════════════════════════════════════════════════
#  الربط
# ══════════════════════════════════════════════════════════════════

def resolve_items(entries, manifest: dict) -> List[Optional[int]]:
    """رقم السطر الحالي لكل عنصر في الخريطة (أو None إن لم يعد موجوداً)."""
    by_kh: Dict[Tuple[str, str], List[int]] = {}
    by_h: Dict[str, List[int]] = {}
    for i, e in enumerate(entries):
        h = text_hash(e.get("value", ""))
        by_kh.setdefault((str(e.get("key", "") or ""), h), []).append(i)
        by_h.setdefault(h, []).append(i)
    used = set()
    out: List[Optional[int]] = []
    for it in manifest.get("items", []):
        i, k, h = it.get("i", -1), it.get("k", ""), it.get("h", "")
        cand = None
        if 0 <= i < len(entries) and i not in used and str(entries[i].get("key", "") or "") == k \
                and text_hash(entries[i].get("value", "")) == h:
            cand = i
        else:
            for j in by_kh.get((k, h), []):
                if j not in used:
                    cand = j
                    break
            if cand is None and len(by_h.get(h, [])) == 1 and by_h[h][0] not in used:
                cand = by_h[h][0]
        if cand is not None:
            used.add(cand)
        out.append(cand)
    return out


def pick_manifest(manifests: List[dict], numbered: Optional[Dict[int, str]], text: str) -> Optional[dict]:
    """أحدث خريطة تناسب الملف المستورد."""
    if numbered is not None:
        top = max(numbered) if numbered else 0
        for m in manifests:
            if m.get("numbered") and m.get("count", 0) >= top:
                return m
        for m in manifests:
            if m.get("count", 0) >= top:
                return m
        return None
    n_lines, n_blocks = count_plain(text)
    for m in manifests:
        if not m.get("numbered") and m.get("count") in (n_lines, n_blocks):
            return m
    for m in manifests:
        if m.get("count") in (n_lines, n_blocks):
            return m
    return None


# ══════════════════════════════════════════════════════════════════
#  تجهيز الترجمة وفحصها
# ══════════════════════════════════════════════════════════════════

def placeholders(text: str) -> Counter:
    return Counter(_PH_RE.findall(text or ""))


def missing_placeholders(original: str, translated: str) -> List[str]:
    miss = placeholders(original) - placeholders(translated)
    return sorted(miss.elements())


def keep_edges(original: str, text: str) -> str:
    """يحافظ على مسافات بداية/نهاية الأصل (مثل «تطبيق» في المحرر)."""
    lead = len(original) - len(original.lstrip(" \t"))
    trail = len(original) - len(original.rstrip(" \t"))
    return original[:lead] + text.strip(" \t") + (original[len(original) - trail:] if trail else "")


def build_plan(entries, targets: List[Tuple[Optional[int], str]]):
    """يحوّل [(رقم السطر، النص المستورد)] إلى خطة: ما يُطبَّق، والتعارضات، والمتجاوَز، والفارغ…"""
    plan = {"apply": [], "conflict": [], "skipped": [], "empty": 0, "missing": 0, "same": 0}
    seen = set()
    for idx, text in targets:
        if idx is None:
            plan["missing"] += 1
            continue
        if idx in seen:
            continue
        seen.add(idx)
        t = clean_line(text)
        if not t:
            plan["empty"] += 1
            continue
        e = entries[idx]
        if _st(e) == Status.SKIP:
            plan["skipped"].append(idx)
            continue
        cur = str(e.get("translated", "") or "")
        if cur.strip() and not needs_translation(e):
            if cur.strip() == t:
                plan["same"] += 1
                continue
            plan["conflict"].append((idx, t))
            continue
        plan["apply"].append((idx, t))
    return plan
