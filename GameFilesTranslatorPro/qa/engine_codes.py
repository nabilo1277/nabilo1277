#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""رموز المحركات (Engine codes) — ما لا يجوز أن يتغيّر في الترجمة.

لماذا ملف مستقل؟ لأن «الوسوم» في برنامجك كانت عامة ({0} <b> %s). لكن كل محرك له
مفرداته: GameMaker يستعمل ``^5`` (وقفة) و``&`` (سطر جديد) و``#`` (لافتة)، وRPG Maker
يستعمل ``\\C[2]`` و``\\N[1]`` و``\\V[3]``، وSCUMM يكتب بايتات ``\\xFF`` صريحة. ترجمة
سطر فيها ``^5`` بلا ``^5`` تُعلّق صندوق الحوار في اللعبة، أو تُلغي تلوين المتحدث.

الرموز مجموعة من خبرة التعريب العملية: كل محرك له أوامره التي تُنفَّذ ولا تُعرض،
وحذفها أو تكرارها يُفسد الرسالة في اللعبة.

بلا PySide6 وبلا اعتماد على أي مكتبة.
"""
from __future__ import annotations

import re
from functools import lru_cache
from collections import Counter
from typing import Dict, List, Optional

# ══════════════════════════════════════════════════════════════════
#  ملفات الرموز — الترتيب مهم: الأطول/الأخص أولاً حتى لا يُقتطع
# ══════════════════════════════════════════════════════════════════

PROFILES: Dict[str, List[str]] = {
    # عام: ما يظهر في معظم الصيغ (JSON/XML/RESX/CSV…)
    "generic": [
        r"\{[^{}\n]*\}",                                   # {0} {name} {{x}}
        r"<[^<>\n]+>",                                     # <b> </b> <br> <color=#fff>
        r"%(?:\d+\$)?[-+ 0#]*\d*(?:\.\d+)?[sdifxXcuoeg]",   # %s %d %1$s %.2f
        r"%%",
    ],
    # RPG Maker XP/VX/VX Ace/MV/MZ
    "rpgmaker": [
        r"\\[A-Za-z]+\[[^\]\n]*\]",      # \C[2] \N[1] \V[3] \I[12] \FS[20]
        r"\\[A-Za-z]+<[^>\n]*>",         # \C<2> (بعض الإضافات)
        r"\\[A-Za-z]+",                  # \n \g \| \\
        r"\\[.|!<>^{}$]",               # \. \| \! \< \> \^ \{ \} \$
        r"%[A-Za-z0-9_]+%",              # %name%
    ],
    # GameMaker (DELTARUNE/Undertale-style): ^N وقفة · & سطر · # لافتة · ~N
    "gamemaker": [
        r"\^[0-9A-Za-z]",                # ^5 ^1 وقفة/أوامر
        r"~[0-9]",                       # ~1 موجة/اهتزاز
        r"%%?",                          # % و %%
        r"/",                            # / ينهي الرسالة (حسب المشروع)
        r"[&#]",                         # & سطر · # لافتة خيار
    ],
    # SCUMM / ScummVM (بايتات تحكّم صريحة)
    "scumm": [
        r"\xFF[\x01-\xFF]",              # \xFF\x03 ...
        r"\^",                           # ^ فاصل
    ],
    # Telltale Tool
    "telltale": [
        r"\{[^{}\n]*\}",                 # {x}
        r"\[[^\[\]\n]*\]",               # [x]
        r"<[^<>\n]+>",                   # <x>
        r"\*[^*\n]+\*",                  # *x* (إيماءة/أداء)
    ],
    # Ren'Py: {i}..{/i} {color=#fff} [var!t] [[ {{ %%
    "renpy": [
        r"\[\[",
        r"\{\{",
        r"\[[^\[\]\n]+\]",
        r"\{/?[a-zA-Z_][a-zA-Z0-9_=#:.,\-\s]*\}",
        r"%%",
    ],
    # Unreal RichText: <span id="..."> ... </> {0}|plural(...)
    "unreal_richtext": [
        r"\{[^{}\n]+\}\|[A-Za-z_][A-Za-z0-9_]*\([^)\n]*\)",
        r"\{[^{}\n]+\|[^}\n]+\}",
        r"<[A-Za-z][A-Za-z0-9_.\-]*(?:\s+[^<>\n]*)?/?>",
        r"</[A-Za-z][A-Za-z0-9_.\-]*>",
        r"</>",
    ],
    # Unity / TextMeshPro: <color=...> <sprite=...> <size=...> {0}
    "unity_tmp": [
        r"</?(?:color|size|alpha|mark|font|material|sprite|link|style|align|cspace|indent|"
        r"line-height|line-indent|margin|mspace|nobr|noparse|page|pos|space|voffset|width|"
        r"b|i|u|s|sup|sub|uppercase|lowercase|smallcaps|allcaps)(?:[\s=][^<>\n]*)?>",
        r"\{[0-9]+(?::[^}\n]*)?\}",
    ],
    # Bethesda (Skyrim / Fallout / Starfield): <Alias=...> <Global=...> [...]
    "bethesda": [
        r"<[A-Za-z][A-Za-z0-9_.]*(?:=[^<>\n]*)?>",
        r"\[[A-Za-z0-9_.:]+\]",
    ],
    # Minecraft (Java & Bedrock): §a..§f §l §r %1$s
    "minecraft": [
        r"§[0-9a-fklmnorA-FKLMNOR]",
        r"%(?:\d+\$)?[-+ 0#]*\d*(?:\.\d+)?[sdifxXcuoeg]",
        r"%%",
    ],
}

# أسماء العرض في الواجهة (ترتيب: الأكثر استعمالاً أولاً)
ENGINE_LABELS = (
    ("generic", "عام — JSON / XML / RESX / CSV وأكثر الصيغ"),
    ("rpgmaker", "RPG Maker — XP / VX / VX Ace / MV / MZ"),
    ("renpy", "Ren'Py — {i} · {color=...} · [var!t] · [["),
    ("unreal_richtext", "Unreal RichText — <span id=...> · </> · {0}|plural(...)"),
    ("unity_tmp", "Unity / TextMeshPro — <color=...> · <sprite=...> · <size=...>"),
    ("bethesda", "Bethesda — <Alias=...> · <Global=...> · [...]"),
    ("minecraft", "Minecraft — §a · §l · §r · %1$s"),
    ("gamemaker", "GameMaker — Undertale / DELTARUNE ومثيلاتها"),
    ("scumm", "SCUMM / ScummVM — Monkey Island وألعاب LucasArts"),
    ("telltale", "Telltale Tool — Walking Dead وما شابهها"),
)


# الرموز التي تحجزها بنوك الخطوط القديمة/المحركات أحادية البايت عادةً.
# القاعدة عند الفحص: تُرفض فقط إن **أضافها** المترجم ولم تكن في النص الأصلي.
DEFAULT_RESERVED = "|~#=`^\u00a0"

# أرقام عربية-هندية وفارسية → ASCII قبل المقارنة
_EAST = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
NUM_RE = re.compile(r"[0-9\u0660-\u0669\u06F0-\u06F9]+(?:[.,٬\u066B\u066C][0-9\u0660-\u0669\u06F0-\u06F9]+)*")


def patterns(profile: Optional[str]) -> List[str]:
    """أنماط الرموز لملف محرك — مع «generic» دائماً كأساس."""
    key = (profile or "generic").strip().lower()
    base = list(PROFILES["generic"])
    if key in PROFILES and key != "generic":
        base = list(PROFILES[key]) + base
    return base


def _rx(profile: Optional[str]) -> "re.Pattern":
    return re.compile("|".join("(?:%s)" % p for p in patterns(profile)))


def codes(text: str, profile: Optional[str] = None) -> List[str]:
    """كل الرموز في النص بترتيب ظهورها (كما هي حرفياً)."""
    return _rx(profile).findall(text or "")


def code_counter(text: str, profile: Optional[str] = None) -> Counter:
    return Counter(codes(text, profile))


def strip_codes(text: str, profile: Optional[str] = None) -> str:
    """النص بلا رموز — للأرقام والمقارنات النصية."""
    return _rx(profile).sub(" ", text or "")


_ALL_RX = re.compile("|".join("(?:%s)" % p for pats in PROFILES.values() for p in pats))


def numbers(text: str, profile: Optional[str] = None) -> List[int]:
    return list(_numbers(text or ""))


@lru_cache(maxsize=16384)
def _numbers(text: str) -> tuple:
    """الأرقام الحقيقية في النص (بلا أرقام داخل الرموز مثل ^1 أو {v2})، مرتّبة.

    «60» مقابل «06»: تُقارن كأعداد لا كنصوص، فترتيب الأرقام المقلوب يُكتشف.
    تُطرح رموز **كل** الملفات لا ملف واحد: ``^5`` ليس رقماً في أي محرك، وتركه
    يُنتج «رقم زائد 5» كاذباً حين لا يكون ملف المحرك مضبوطاً.
    """
    clean = _ALL_RX.sub(" ", text).translate(_EAST)
    out = []
    for m in NUM_RE.finditer(clean):
        raw = m.group().replace("٬", "").replace("\u066B", ".").replace("\u066C", ",")
        raw = raw.replace(",", "")
        try:
            out.append(int(float(raw)))
        except ValueError:
            out.append(raw)          # احتياط: أبقِ النص كما هو
    try:
        return tuple(sorted(out))
    except TypeError:                # أعداد ونصوص معاً
        return tuple(sorted(out, key=str))


def reserved_hits(text: str, reserved: str = DEFAULT_RESERVED) -> List[str]:
    """المحارف المحجوزة الموجودة في النص (مرتّبة، بلا تكرار)."""
    if not reserved:
        return []
    return sorted({ch for ch in (text or "") if ch in reserved})
