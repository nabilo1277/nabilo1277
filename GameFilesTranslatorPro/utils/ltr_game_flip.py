#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
قلب النص العربي للألعاب التي ترسم الحروف من اليسار إلى اليمين (بلا دعم RTL/BiDi).

المحرك يرسم السلسلة حرفاً حرفاً من اليسار، لذلك نخزّن النص بترتيبه *البصري*:
  1) وصل الحروف (Presentation Forms) ثم قلب السطر.
  2) الوسوم والمتغيرات كتل ذرّية: تُقلب مواضعها بترتيب معكوس، ويبقى داخلها كما هو
     (لا يصير {0} ← }0{ ولا [TAG_1] ← ]1_GAT[).
  3) المقاطع الإنجليزية والأرقام (1,000 / 3.5 / 10%) تبقى مقروءة من اليسار لليمين.
  4) الأقواس تُعكس شكلاً: (نص) ← (نص) تظهر صحيحة بصرياً.
  5) الوسوم المزدوجة <b>..</b> و[b]..[/b] يُبدَّل نصّا فتحها وإغلاقها بعد القلب حتى يرى
     المحرك الفتح أولاً (وإلا ينكسر التنسيق).
  6) التشكيل يبقى ملتصقاً بحرفه، وكل سطر (\\n) يُقلب مستقلاً.

مثال:
  قبل: [VAR_1] يمتلك... [TAG_1] بافتراض... [TAG_2] [TAG_3] لقد... [TAG_4]
  بعد: [TAG_4] ...لقد [TAG_3] [TAG_2] ...بافتراض [TAG_1] ...يمتلك [VAR_1]
  (مع كتابة الحروف نفسها بأشكالها المتصلة ومقلوبة الترتيب كما تُرسم في اللعبة)
"""

import re
import unicodedata

from .arabic_support import reshape

# ── الوسوم/المتغيرات التي تبقى كتلاً ذرّية ───────────────────────────────
PROTECT_RE = re.compile(
    r"\[\[[^\]\n]+\]\]"              # [[x]]
    r"|<<[^>\n]+>>"                  # <<x>>
    # Arabic prose inside angle brackets (e.g. <خانة فارغة>) is not a tag.
    # Preserve markup with Arabic attributes, but do not mask an Arabic tag-like name.
    r"|<(?!/?[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFC])[^<>\n]+>"
    r"|\{\{[^{}\n]+\}\}"             # {{x}}
    r"|\{[^{}\n]+\}"                 # {0} {Name@SOURCE} {Item[Item.X]}
    r"|\$\{[^{}\n]+\}"               # ${x}
    r"|\[/?[A-Za-z_][^\[\]\n]*\]"    # [TAG_1] [/b] [color=red]
    r"|%(?:\d+\$)?[-+0 #]*\d*(?:\.\d+)?[sdifxXcu]"   # %s %d %1$s
    r"|%[A-Za-z0-9_]+%"              # %name%
    r"|\\[nrt]"                      # \n \r \t حرفية داخل النص
)
_SENTINEL = "\uE000"                 # بديل حرف واحد للكتلة أثناء التشكيل
# FDF0–FDFF ليغاتورات كلمات (ﷲ ﷺ) لا أشكال عرض؛ وFEFF هو BOM.
_PRESENTATION = re.compile(r"[\uFB50-\uFDEF\uFE70-\uFEFC]")
_ARABIC_LETTER = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")
_TASHKEEL = frozenset("\u064B\u064C\u064D\u064E\u064F\u0650\u0651\u0652\u0653\u0654\u0655\u0670")
_MIRROR = {"(": ")", ")": "(", "[": "]", "]": "[", "{": "}", "}": "{",
           "<": ">", ">": "<", "«": "»", "»": "«", "‹": "›", "›": "‹"}
_CS = frozenset(",.:/")              # فواصل تبقى داخل الرقم إن أحاط بها رقمان
_ET = frozenset("%$+-#€£")           # بادئات/لواحق الأرقام
_OPEN = re.compile(r"^<([A-Za-z][\w:.\-]*)(?=[\s=>/])[^>]*[^/]>$|^<([A-Za-z][\w:.\-]*)>$")
_CLOSE = re.compile(r"^</([A-Za-z][\w:.\-]*)\s*>$")
_B_OPEN = re.compile(r"^\[([A-Za-z_][\w]*)(?:[= ][^\]]*)?\]$")
_B_CLOSE = re.compile(r"^\[/([A-Za-z_][\w]*)\]$")


def is_already_flipped(text: str) -> bool:
    """النص يحوي أشكال عرض عربية (FExx/FBxx) ⇒ سبق وصله/قلبه."""
    return bool(_PRESENTATION.search(text or ""))


def has_arabic(text: str) -> bool:
    return bool(_ARABIC_LETTER.search(text or ""))


# ── تصنيف الاتجاه ─────────────────────────────────────────────────────────
def _kind(ch: str) -> str:
    """R: يميني قوي | L: يساري قوي/رقم | N: محايد."""
    if ch == _SENTINEL:
        return "N"
    c = unicodedata.bidirectional(ch)
    if c in ("R", "AL"):
        return "R"
    if c in ("L", "EN", "AN"):
        return "L"
    return "N"


def _find_tag_pairs(atoms: list) -> dict:
    """يرصد أزواج الوسوم المفتوحة/المغلقة (open_idx -> close_idx) بالترتيب المنطقي."""
    pairs = {}
    stack = []                         # (name, idx, style)
    for i, a in enumerate(atoms):
        m = _CLOSE.match(a)
        style = "<"
        if not m:
            m = _B_CLOSE.match(a)
            style = "["
        if m:
            name = m.group(1).lower()
            for j in range(len(stack) - 1, -1, -1):
                if stack[j][0] == name and stack[j][2] == style:
                    _, oi, _ = stack.pop(j)
                    pairs[oi] = i
                    break
            continue
        mo = _OPEN.match(a)
        if mo:
            stack.append(((mo.group(1) or mo.group(2)).lower(), i, "<"))
            continue
        mb = _B_OPEN.match(a)
        if mb:
            stack.append((mb.group(1).lower(), i, "["))
    return pairs


def _flip_line(line: str, keep=frozenset()) -> str:
    if not line.strip():
        return line
    # 1) استخرج الكتل الذرّية واستبدلها بحرف بديل واحد
    atoms = []

    def grab(m):
        atoms.append(m.group(0))
        return _SENTINEL

    logical = PROTECT_RE.sub(grab, line.replace(_SENTINEL, ""))
    if not has_arabic(logical):
        return line
    # 2) الوصل (الكتلة البديلة لا تتصل بما حولها)
    shaped = reshape(logical, keep)
    open_to_close = _find_tag_pairs(atoms)

    # 3) عناصر: (نص، نوع)؛ التشكيل يلتصق بحرفه كوحدة واحدة
    items = []
    atom_item_idx = {}
    ai = 0
    for ch in shaped:
        if ch == _SENTINEL:
            atom_item_idx[ai] = len(items)
            items.append([("atom", ai), "N"]); ai += 1
        elif ch in _TASHKEEL and items and items[-1][0][0] == "ch":
            items[-1][0] = ("ch", items[-1][0][1] + ch)
        else:
            items.append([("ch", ch), _kind(ch)])
    n = len(items)

    # 4) أرقام: فاصل بين رقمين وبادئة/لاحقة ملاصقة لرقم تُعامل كجزء من الرقم (L)
    def is_digit(i):
        t = items[i][0]
        return t[0] == "ch" and t[1][0].isdigit()

    for i in range(n):
        t = items[i][0]
        if t[0] != "ch" or items[i][1] != "N":
            continue
        c = t[1]
        if c in _CS and 0 < i < n - 1 and is_digit(i - 1) and is_digit(i + 1):
            items[i][1] = "L"
        elif c in _ET and ((i + 1 < n and is_digit(i + 1)) or (i > 0 and is_digit(i - 1))):
            items[i][1] = "L"

    # 4ب) الوسوم المزدوجة ترث اتجاه محتواها الداخلي إن كان موحّداً (L أو R) حتى لا تنفصل عن الكلمة
    for oi, ci in open_to_close.items():
        i_open, i_close = atom_item_idx[oi], atom_item_idx[ci]
        inner_strong = {items[x][1] for x in range(i_open + 1, i_close) if items[x][1] in ("L", "R")}
        if len(inner_strong) == 1:
            d_inner = next(iter(inner_strong))
            items[i_open][1] = d_inner
            items[i_close][1] = d_inner

    # 5) حسم المحايدات: بين قويّين متماثلين ⇒ يتبعهما، وإلا الاتجاه الأساسي (يميني)
    kinds = [k for _, k in items]
    res = list(kinds)
    i = 0
    while i < n:
        if kinds[i] != "N":
            i += 1
            continue
        j = i
        while j < n and kinds[j] == "N":
            j += 1
        left = kinds[i - 1] if i > 0 else "R"
        right = kinds[j] if j < n else "R"
        d = left if left == right else "R"
        for k in range(i, j):
            res[k] = d
        i = j

    # 6) إعادة الترتيب: اقلب كل شيء ثم أعد مقاطع L لترتيبها الداخلي الأصلي
    order = list(range(n))[::-1]
    out_idx = []
    k = 0
    while k < n:
        if res[order[k]] == "L":
            m = k
            while m < n and res[order[m]] == "L":
                m += 1
            out_idx.extend(order[k:m][::-1])
            k = m
        else:
            out_idx.append(order[k])
            k = k + 1

    # 7) الوسوم المزدوجة: بدّل نصّي الفتح/الإغلاق فقط إن انعكس ترتيبهما فعلياً في الخرج البصري
    out_rank = {item_i: pos_i for pos_i, item_i in enumerate(out_idx)}
    swap = {}
    for oi, ci in open_to_close.items():
        if out_rank[atom_item_idx[oi]] > out_rank[atom_item_idx[ci]]:
            swap[oi], swap[ci] = atoms[ci], atoms[oi]

    # 8) بناء الناتج مع عكس الأقواس في المقاطع اليمينية
    parts = []
    for idx in out_idx:
        (typ, val), _ = items[idx]
        if typ == "atom":
            parts.append(swap.get(val, atoms[val]))
        elif res[idx] == "R" and val in _MIRROR:
            parts.append(_MIRROR[val])
        else:
            parts.append(val)
    return "".join(parts)


_LINE_SPLIT_RE = re.compile(r"(\r\n|\n|\\r\\n|\\n)")


def flip_for_ltr_game(text: str) -> str:
    """يقلب النص (متعدد الأسطر) ليُعرض صحيحاً في محرك يرسم من اليسار لليمين."""
    if not text or not has_arabic(text):
        return text
    parts = _LINE_SPLIT_RE.split(text)
    return "".join(p if i % 2 else _flip_line(p) for i, p in enumerate(parts))
