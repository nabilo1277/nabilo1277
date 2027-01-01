#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""منطق مساعد للقاموس (بلا Qt): حساب الاستخدام، اقتراح المصطلحات، وتطبيق مصطلح منفرد."""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import re
from typing import Dict, List, Optional, Tuple

_AR_RE = re.compile(r"[\u0600-\u06FF]")
_WORD_SCAN_RE = re.compile(r"\w+")
_SIMPLE_WORD_TERM_RE = re.compile(r"^[A-Za-z0-9_]+$")
_ASCII_ALNUM_RE = re.compile(r"[A-Za-z0-9]")

_STOP = set("""
a an the and or but if then else of to in on at by for with from into onto over under about as is are was
were be been being am do does did done have has had having i you he she it we they me him her us them my
your his its our their this that these those there here what which who whom whose when where why how all
any both each few more most other some such no nor not only own same so than too very can will just should
now out up down off again further once also get got let lets yes ok okay please press use using click
new old first last
""".split())
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z'\-]*[A-Za-z]|[A-Za-z]")


_LATIN_ONLY_RE = re.compile(r"[A-Za-z]")
_AR_STRIP_RE = re.compile(r"[\u064B-\u065F\u0670\u0640\u200c-\u200f\u202a-\u202e\u2066-\u2069]")
_AR_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي", "ؤ": "و", "ئ": "ي"})
_ALT_SPLIT_RE = re.compile(r"\s*(?:/|\||،|,|؛|;|\bأو\b)\s*")
_PAREN_RE = re.compile(r"[()\[\]（）«»\"]")


def _fold_ar(text: str) -> str:
    """تطبيع للمقارنة فقط: بلا تشكيل/تطويل، وتوحيد الهمزات والتاء المربوطة والألف المقصورة."""
    return _AR_STRIP_RE.sub("", text or "").translate(_AR_FOLD).casefold()


def _target_needles(tgt: str) -> List[List[str]]:
    """بدائل المقابل العربي، كل بديل قائمة كلمات (بلا «ال» التعريف) يجب أن توجد كلها في الترجمة."""
    out = []
    for alt in _ALT_SPLIT_RE.split(_PAREN_RE.sub(" ", tgt or "")):
        words = []
        for w in _fold_ar(alt).split():
            if w.startswith("ال") and len(w) > 4:
                w = w[2:]
            if len(w) > 3 and w.endswith("ه"):
                w = w[:-1]              # «لعبة» تطابق «لعبتك» و«اللعبة»
            if w:
                words.append(w)
        if words:
            out.append(words)
    return out


_WEAK_RE = re.compile("[اوي]")


def _target_present(needles: List[List[str]], folded_translation: str) -> bool:
    """هل استُعمل مقابل القاموس؟ متساهل عمداً: الشكّ يُحسب «مطبّقاً» لا «مخالفاً»."""
    if not needles:
        return True
    if any(all(w in folded_translation for w in alt) for alt in needles):
        return True
    # تصريف يغيّر حروف العلّة: «هجوم» ↔ «هاجم»، «لاعب» ↔ «لعب» — قارن الهيكل الساكن داخل الكلمة
    skel_words = None
    for alt in needles:
        hit = True
        for w in alt:
            sk = _WEAK_RE.sub("", w)
            if len(sk) < 3:
                hit = False
                break
            if skel_words is None:
                skel_words = [_WEAK_RE.sub("", x) for x in folded_translation.split()]
            if not any(sk in x for x in skel_words):
                hit = False
                break
        if hit:
            return True
    return False


def _apply_would_skip(tr: str) -> bool:
    """نفس حاجز Glossary.apply: سطر لاتيني كامل بلا حرف عربي لا يُصحَّح (لم يُترجم فعلاً)."""
    return bool(_LATIN_ONLY_RE.search(tr)) and not _AR_RE.search(tr)


def _term_pattern(terms) -> Optional[re.Pattern]:
    keys = sorted((t for t in terms if t), key=len, reverse=True)
    if not keys:
        return None
    try:
        return re.compile(r"\b(" + "|".join(re.escape(k) for k in keys) + r")\b", re.IGNORECASE)
    except re.error:
        return None


def _glossary_cls():
    try:
        from translation_engine.glossary import Glossary
        return Glossary
    except ImportError:
        import importlib.util
        import os
        import sys
        mod = sys.modules.get("_glossary_standalone")
        if mod is None:
            path = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "translation_engine",
                "glossary.py",
            )
            spec = importlib.util.spec_from_file_location("_glossary_standalone", path)
            mod = importlib.util.module_from_spec(spec)
            sys.modules["_glossary_standalone"] = mod
            spec.loader.exec_module(mod)
        return mod.Glossary


def _mask_codes_fn():
    try:
        return _glossary_cls()._mask_codes
    except Exception:  # pragma: no cover
        _swallowed()
        return lambda s: (s, [])


def _compile_usage_index(terms: Dict[str, str]):
    """تحضير فهرس مطابقة سريع يحافظ على دقة أولوية العبارات الأطول (بلا مئات الفروع في regex)."""
    pat = _term_pattern(terms)
    if pat is None:
        return None
    lower_to_key: Dict[str, str] = {}
    lower_to_tgt: Dict[str, str] = {}
    simple_set = set()
    # تجميع متطلبات الكلمات للمصطلحات المركّبة (التي تحوي مسافات أو علامات)
    # خريطة كلمة-مرساة -> قائمة مجموعات كلمات المصطلح المركّب
    complex_by_anchor: Dict[str, List[frozenset]] = {}
    always_fallback = False
    all_ascii = True

    for k, v in terms.items():
        if not k:
            continue
        low = k.lower()
        if low in lower_to_key:
            continue
        lower_to_key[low] = k
        lower_to_tgt[low] = (v or "").strip().lower()
        if any(ord(ch) > 127 for ch in k):
            all_ascii = False
        if _SIMPLE_WORD_TERM_RE.fullmatch(k):
            simple_set.add(low)
        else:
            words = _WORD_SCAN_RE.findall(low)
            if not words:
                # مصطلح بلا أي حروف/أرقام — نرجع للمسار الدقيق
                always_fallback = True
            else:
                req = frozenset(words)
                # اختيار أطول كلمة كمرساة لتقليل الفحوصات المبدئية
                anchor = max(words, key=len)
                complex_by_anchor.setdefault(anchor, []).append(req)

    return (
        pat,
        lower_to_key,
        lower_to_tgt,
        simple_set,
        complex_by_anchor,
        always_fallback,
        all_ascii,
    )


def _match_terms_in_text(text: str, index) -> List[str]:
    """يعيد قائمة المصطلحات (بأحرف صغيرة) المطابقة داخل `text` بدقة مطابقة `pat.finditer`."""
    pat, _l2k, _l2t, simple_set, complex_by_anchor, always_fallback, all_ascii = index
    if all_ascii and not _ASCII_ALNUM_RE.search(text):
        return []
    if always_fallback:
        return list({m.group(1).lower() for m in pat.finditer(text)})

    tokens = set(_WORD_SCAN_RE.findall(text.lower()))
    if not tokens:
        return []

    if complex_by_anchor:
        for anchor in tokens.intersection(complex_by_anchor):
            for req in complex_by_anchor[anchor]:
                if req.issubset(tokens):
                    # يحتمل تطابق مصطلح مركّب — نستدعي regex الكامل لهذا السطر فقط لحفظ أولوية الأطول
                    return list({m.group(1).lower() for m in pat.finditer(text)})

    return list(tokens.intersection(simple_set))


def compute_usage_and_pending(
    terms: Dict[str, str],
    entries,
    cancel_check=None,
) -> Tuple[Dict[str, List[int]], int]:
    """حساب الاستخدام والأسطر المحتاجة لتطبيق القاموس في مرور واحد سريع.

    لكل مصطلح: [في الأصل، بقي بالإنجليزية في الترجمة، أسطر مترجمة يظهر فيها،
    أسطر مترجمة لم يُستعمل فيها مقابل القاموس (تُرجم بكلمة أخرى)].
    """
    usage = {k: [0, 0, 0, 0] for k in terms}
    needles_cache: Dict[str, List[List[str]]] = {}
    index = _compile_usage_index(terms)
    if index is None or not entries:
        return usage, 0

    _pat, lower_to_key, lower_to_tgt, _simple, _complex, _fb, all_ascii = index
    mask = _mask_codes_fn()
    pending_lines = 0

    for i, e in enumerate(entries):
        if cancel_check is not None and (i & 2047) == 0 and cancel_check():
            break
        src = str(e.get("value", "") or "")
        tr = str(e.get("translated", "") or "")
        # سطر «ترجمته» لاتينية كاملة لم يُترجم فعلاً: القاموس لا يصحّحه
        # (كان يُعدّ «لم يُطبَّق» فيبقى زر «تطبيق على الملف» يعرض رقماً لا يزول)
        skip_tr = bool(tr) and _apply_would_skip(tr)
        has_tr_text = (bool(tr.strip()) if tr else False) and not skip_tr

        src_keys = []
        if src:
            # الأصل يُحجب مثل الترجمة: مصطلح داخل {0} أو <tag> أو رابط ليس «ظهوراً» للمصطلح
            for low in _match_terms_in_text(mask(src)[0], index):
                k = lower_to_key.get(low)
                if k is not None:
                    row = usage[k]
                    row[0] += 1
                    if has_tr_text:
                        row[2] += 1
                        src_keys.append(k)

        left = set()
        if tr and not skip_tr and not (all_ascii and not _ASCII_ALNUM_RE.search(tr)):
            masked = mask(tr)[0]
            line_pending = False
            for low in _match_terms_in_text(masked, index):
                k = lower_to_key.get(low)
                if k is not None and lower_to_tgt.get(low, "") != low:
                    usage[k][1] += 1
                    left.add(k)
                    line_pending = True
            if line_pending:
                pending_lines += 1

        if src_keys:
            folded = None
            for k in src_keys:
                if k in left:
                    continue
                if str(terms.get(k, "") or "") in tr:
                    continue                    # المقابل موجود حرفياً — لا حاجة للتطبيع
                nd = needles_cache.get(k)
                if nd is None:
                    nd = needles_cache[k] = _target_needles(str(terms.get(k, "") or ""))
                if folded is None:
                    folded = _fold_ar(tr)
                if not _target_present(nd, folded):
                    usage[k][3] += 1

    return usage, pending_lines


def compute_usage(terms: Dict[str, str], entries) -> Dict[str, List[int]]:
    """لكل مصطلح: [أسطر يظهر فيها في الأصل، أسطر بقي فيها بالإنجليزية في الترجمة، أسطر مترجمة يظهر فيها].

    الرقم الثاني = ما سيصحّحه «تطبيق على الملف» (نفس منطق Glossary.apply)."""
    usage, _ = compute_usage_and_pending(terms, entries)
    return usage


def pending_lines_count(terms: Dict[str, str], entries) -> int:
    """عدد الأسطر التي سيغيّرها «تطبيق على الملف» فعلاً."""
    index = _compile_usage_index(terms)
    if index is None or not entries:
        return 0
    _pat, _l2k, lower_to_tgt, _simple, _complex, _fb, all_ascii = index
    mask = _mask_codes_fn()
    n = 0
    for e in entries:
        tr = str(e.get("translated", "") or "")
        if not tr or _apply_would_skip(tr):
            continue
        if all_ascii and not _ASCII_ALNUM_RE.search(tr):
            continue
        masked = mask(tr)[0]
        for low in _match_terms_in_text(masked, index):
            if lower_to_tgt.get(low, low) != low:
                n += 1
                break
    return n


def _clean_text(text: str) -> str:
    masked = _mask_codes_fn()(text or "")[0]
    try:
        return _glossary_cls()._TOKEN_RE.sub(" ", masked)
    except Exception:  # pragma: no cover
        _swallowed()
        return re.sub(r"\x00[^\x00]\x00", " ", masked)


def _strip_punct(text: str) -> str:
    return re.sub(r"^[\s\W_]+|[\s\W_]+$", "", text or "", flags=re.UNICODE)


def suggest_terms(texts, existing=(), limit=6) -> List[str]:
    """مصطلحات مرشّحة من نصوص الأسطر المحددة: العبارة القصيرة كاملة، ثم الكلمات/العبارات
    التي تبدأ بحرف كبير، ثم الكلمات المهمّة الأخرى — بلا تكرار وبلا ما هو موجود في القاموس."""
    have = {e.lower() for e in existing}
    out, seen = [], set()

    def push(t):
        t = t.strip(" -'")
        low = t.lower()
        if len(t) < 2 or low in seen or low in have or low in _STOP:
            return
        seen.add(low)
        out.append(t)

    cleaned = [_clean_text(t) for t in texts if t]
    for c in cleaned:                                   # 1) سطر قصير = مصطلح كامل
        whole = _strip_punct(c)
        words = _WORD_RE.findall(whole)
        is_title = all(w[0].isupper() for w in words)
        if whole and 1 <= len(words) <= 3 and len(whole) <= 32 and (is_title or len(words) <= 2) and \
                re.fullmatch(r"[A-Za-z][A-Za-z'\- ]*", whole):
            push(whole)
    for c in cleaned:                                   # 2) عبارات بحروف كبيرة
        for m in re.finditer(r"\b[A-Z][a-zA-Z'\-]+(?:\s+[A-Z][a-zA-Z'\-]+){1,2}\b", c):
            push(m.group(0))
    for c in cleaned:                                   # 3) كلمات بحرف كبير
        for w in _WORD_RE.findall(c):
            if w[0].isupper() and len(w) >= 3:
                push(w)
    for c in cleaned:                                   # 4) كلمات مهمّة أخرى
        for w in _WORD_RE.findall(c):
            if len(w) >= 4:
                push(w)
    return out[:limit]


def apply_term(entries, src: str, tgt: str, indices=None) -> List[int]:
    """يستبدل مصطلحاً واحداً بقي بالإنجليزية في الترجمات (بلا مساس بالوسوم). يُرجع أرقام الأسطر المتغيّرة."""
    Glossary = _glossary_cls()
    if not src or not tgt:
        return []
    src_low = src.lower()
    pat = re.compile(r"\b" + re.escape(src) + r"\b", re.IGNORECASE)
    changed = []
    rng = indices if indices is not None else range(len(entries))
    for i in rng:
        t = entries[i].get("translated", "") or ""
        if not t or src_low not in t.lower():
            continue
        masked, codes = Glossary._mask_codes(t)
        new = pat.sub(lambda _m: tgt, masked)
        if new != masked:
            entries[i]["translated"] = Glossary._unmask_codes(new, codes)
            changed.append(i)
    return changed


def leftover_count(entries, src: str) -> int:
    """عدد الأسطر المترجمة التي بقي فيها المصطلح بالإنجليزية."""
    if not src:
        return 0
    src_low = src.lower()
    pat = re.compile(r"\b" + re.escape(src) + r"\b", re.IGNORECASE)
    n = 0
    for e in entries or []:
        t = e.get("translated", "") or ""
        if t and src_low in t.lower() and pat.search(_clean_text(t)):
            n += 1
    return n
