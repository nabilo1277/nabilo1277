#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
حارس ناتج المزوّدين.

دوال صافية (بلا شبكة وبلا Qt) تُنظّف ردّ النموذج وتكشف ما ليس ترجمة:
  • clean_ai_reply      — يحذف التفكير الظاهر <think>، سياج الكود، ومقدمة «Here is the translation:».
  • is_refusal          — اعتذار النموذج بدل الترجمة.
  • strip_wrapping_quotes — اقتباس أضافه النموذج حول الترجمة.
  • fix_placeholders    — عناصر نائبة كتبها النموذج بأرقام عربية ‎__١__‎.
  • looks_untranslated  — المزوّد أعاد الجملة كما هي.
  • scrub_secrets       — يحجب المفاتيح من رسائل الخطأ.
"""
from __future__ import annotations

import re

__all__ = ["clean_ai_reply", "is_refusal", "strip_wrapping_quotes", "fix_placeholders",
           "looks_untranslated", "scrub_secrets", "is_permanent_quota", "retry_hint_seconds"]

_THINK_BLOCK_RE = re.compile(r"<(think|thinking|reasoning)\b[^>]*>.*?</\1>\s*", re.S | re.I)
_THINK_TAIL_RE = re.compile(r"^.*?</(?:think|thinking|reasoning)>\s*", re.S | re.I)
_THINK_OPEN_RE = re.compile(r"<(?:think|thinking|reasoning)\b[^>]*>", re.I)
_FENCE_RE = re.compile(r"^\s*```[A-Za-z0-9_-]*[ \t]*\r?\n(.*?)\r?\n?[ \t]*```\s*$", re.S)
_PREAMBLE_RE = re.compile(
    r"^\s*(?:(?:sure|certainly|of course|okay|ok)[,!.]?\s*)?"
    r"(?:here(?:'s| is| are)\b[^\n:]{0,80}|(?:the\s+)?(?:arabic\s+)?translat(?:ion|ed text)s?(?:\s+(?:is|are))?"
    r"|translated(?:\s+text)?|output|result|الترجمة(?:\s+هي)?|إليك\s+الترجمة|النص\s+المترجم)"
    r"\s*[:：]\s*(?:\r?\n)+", re.I)
_REFUSAL_RE = re.compile(
    r"^\s*(?:i['’]?m\s+sorry|i\s+am\s+sorry|sorry,?\s+(?:but\s+)?i\b|i\s+apologi[sz]e|i\s+can(?:not|['’]?t)\s+"
    r"(?:help|assist|translate|comply|provide|fulfil+|do\s+that)|i['’]?m\s+(?:unable|not\s+able)\s+to|"
    r"i\s+am\s+(?:unable|not\s+able)\s+to|as\s+an\s+ai\b|i\s+won['’]?t\s+be\s+able|"
    r"عذر[اً]+[،,]?\s*لا\s+(?:أستطيع|يمكنني)|آسف[،,]?\s*(?:لكن\s+)?لا\s+(?:أستطيع|يمكنني)|لا\s+(?:أستطيع|يمكنني)\s+(?:المساعدة|ترجمة))",
    re.I)
_QUOTE_PAIRS = (('"', '"'), ("“", "”"), ("«", "»"), ("'", "'"), ("‘", "’"), ("„", "“"), ("「", "」"))
_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_PH_LOOSE_RE = re.compile(
    r"(?:_{1,3}\s*([0-9٠-٩۰-۹]{1,4})\s*_{1,3}"
    r"|\[\s*([0-9٠-٩۰-۹]{1,4})\s*\]"
    r"|\(\s*([0-9٠-٩۰-۹]{1,4})\s*\)"
    r"|[\u300c\u300e]\s*([0-9٠-٩۰-۹]{1,4})\s*[\u300d\u300f])"
)
_PH_RE = re.compile(r"__(\d+)__")
_KEY_RE = re.compile(
    r"\b((?:sk-ant-|sk-or-|sk-proj-|sk-|gsk_|xai-|AIza|pplx-|csk-)[A-Za-z0-9_\-]{3})[A-Za-z0-9_\-]{6,}")
_BEARER_RE = re.compile(r"(?i)\b(bearer|deepl-auth-key|x-api-key[:=]?|api[_-]?key[:=])\s+[A-Za-z0-9_\-:.]{8,}")
_WORD_RE = re.compile(r"[^\W\d_]{2,}")
_LATIN_RE = re.compile(r"[A-Za-z]")
_NON_LATIN_TARGETS = ("ar", "fa", "ur", "he", "ru", "uk", "bg", "el", "ja", "ko", "zh", "th", "hi", "bn", "ka", "hy")
_PERM_QUOTA_RE = re.compile(
    r"exceeded your current quota|insufficient[_ ](?:quota|balance|credit|funds)|billing|"
    r"credit balance|out of credits|payment required|quota exceeded|daily limit|per day|"
    r"character limit|monthly limit|free translations for today", re.I)
_RETRY_IN_RE = re.compile(r"(?:try again|retry)\s+(?:in|after)\s+([0-9]+(?:\.[0-9]+)?)\s*(ms|s|sec|seconds|m|min)?", re.I)


def clean_ai_reply(text: str) -> str:
    """يحذف ما يضيفه النموذج حول الترجمة: تفكير ظاهر، سياج كود، مقدمة."""
    if not text:
        return text
    out = text
    low = out.lower()
    if "<think" in low or "</think" in low or "<reasoning" in low or "</reasoning" in low:
        out = _THINK_BLOCK_RE.sub("", out)
        if re.search(r"</(?:think|thinking|reasoning)>", out, re.I):
            out = _THINK_TAIL_RE.sub("", out, count=1)      # إغلاق بلا فتح: كل ما قبله تفكير
        m = _THINK_OPEN_RE.search(out)
        if m:                                                # فتح بلا إغلاق: الرد مبتور داخل التفكير
            out = out[:m.start()]
        out = out.strip()
    for _ in range(2):
        m = _FENCE_RE.match(out)
        if m:
            out = m.group(1)
        new = _PREAMBLE_RE.sub("", out, count=1)
        if new == out:
            break
        if new.strip():
            out = new
    return out.strip() if out.strip() != text.strip() else text


def is_refusal(out: str, src: str = "") -> bool:
    """هل الرد اعتذار/رفض من النموذج وليس ترجمة؟ (لا يُتَّهم نص مصدره هو نفسه اعتذار.)"""
    if not out or not _REFUSAL_RE.match(out):
        return False
    if src and _REFUSAL_RE.match(src):
        return False
    return True


def strip_wrapping_quotes(src: str, out: str) -> str:
    """يحذف اقتباساً يحيط بالترجمة كلها إن لم يكن الأصل محاطاً باقتباس."""
    if not out or not src:
        return out
    o = out.strip()
    s = src.strip()
    if len(o) < 3:
        return out
    for a, b in _QUOTE_PAIRS:
        if o.startswith(a) and o.endswith(b):
            if any(s.startswith(x) for x, _ in _QUOTE_PAIRS) and any(s.endswith(y) for _, y in _QUOTE_PAIRS):
                return out
            inner = o[len(a):len(o) - len(b)]
            if a in inner or b in inner:
                return out                      # اقتباسات داخلية: ليست غلافاً واحداً
            lead = out[:len(out) - len(out.lstrip())]
            trail = out[len(out.rstrip()):]
            return lead + inner.strip() + trail
    return out


def fix_placeholders(src: str, out: str) -> str:
    """‎__١__ / _1_ / __ 1 __‎ ⇒ ‎__1__‎ — فقط لأرقام موجودة فعلاً في النص المرسل."""
    if not out or not src or "__" not in src:
        return out
    wanted = set(_PH_RE.findall(src))
    if not wanted:
        return out
    have = set(_PH_RE.findall(out))
    if wanted <= have:
        return out

    def _fix(m):
        raw_num = m.group(1) or m.group(2) or m.group(3) or m.group(4) or ""
        num = raw_num.translate(_AR_DIGITS).lstrip("0") or "0"
        if num in wanted and num not in have:
            return "__{}__".format(num)
        return m.group(0)
    return _PH_LOOSE_RE.sub(_fix, out)


def looks_untranslated(src: str, out: str, target_lang: str) -> bool:
    """جملة لاتينية عادت كما هي والهدف لغة بخط آخر ⇒ لم تُترجم.

    كلمة أو كلمتان (OK · اسم علم · اسم لعبة) تبقى مقبولة: كثيراً ما تُترك عمداً.
    """
    if not src or not out:
        return False
    if (target_lang or "").split("-")[0].lower() not in _NON_LATIN_TARGETS:
        return False
    s, o = src.strip(), out.strip()
    if s != o:
        return False
    plain = re.sub(r"__\d+__|<[^<>]*>|\{[^{}]*\}|\[[^\[\]]*\]|%\w+%?|\\\w", " ", s)
    words = [w for w in _WORD_RE.findall(plain) if _LATIN_RE.search(w)]
    if len(words) < 3:
        return False
    return any(w.islower() for w in words)


def scrub_secrets(message: str, key: str = "") -> str:
    """يحجب أي مفتاح API من نص سيُعرض أو يُسجَّل."""
    msg = str(message or "")
    key = (key or "").strip()
    if len(key) >= 6 and key in msg:
        msg = msg.replace(key, key[:4] + "•••")
    msg = _KEY_RE.sub(lambda m: m.group(1) + "•••", msg)
    msg = _BEARER_RE.sub(lambda m: m.group(1) + " •••", msg)
    return msg


def is_permanent_quota(message: str) -> bool:
    """رصيد/حصة منتهية (لا تزول بالانتظار ثوانيَ) — لا «rate limit» العابر."""
    return bool(_PERM_QUOTA_RE.search(str(message or "")))


def retry_hint_seconds(message: str, default: float) -> float:
    m = _RETRY_IN_RE.search(str(message or ""))
    if not m:
        return default
    try:
        val = float(m.group(1))
    except ValueError:
        return default
    unit = (m.group(2) or "s").lower()
    if unit == "ms":
        val /= 1000.0
    elif unit in ("m", "min"):
        val *= 60.0
    return max(0.5, min(val + 0.5, 12.0))
