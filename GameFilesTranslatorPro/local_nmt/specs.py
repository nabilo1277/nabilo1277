#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
تعريف نماذج الترجمة المحلية — بيانات صرفة، بلا شبكة وبلا Qt.

كل رقم هنا **مقيس أو مأخوذ من المستودع الرسمي**، لا تقدير:
  • `size` بايتات الملف الفعلية، و`sha256` بصمته (يتحقق منها بعد التحميل).
  • بصمة ‎model.bin‎ تطابق ما ينشره Hugging Face في بيانات الملف (LFS oid).
  • `ram_mb` و`lines_per_sec` مقيسان فعلياً على جهاز اختبار ضعيف (2 نواة · 2 غيغا):
    الجهاز العادي أسرع، والأرقام هنا **حدّ أدنى** لا وعداً.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import os
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

HF_HOST = "https://huggingface.co"

#: مجلد النماذج: بجانب البرنامج (models/) — يُنشأ عند أول تحميل.
_ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "models")


class ModelError(Exception):
    """خطأ في النموذج — رسالته بالعربية وجاهزة للعرض."""


@dataclass(frozen=True)
class FileSpec:
    name: str
    size: int
    sha256: str
    required: bool = True

    @property
    def sha256_ok(self) -> bool:
        return len(self.sha256) == 64 and all(c in "0123456789abcdef" for c in self.sha256)


@dataclass(frozen=True)
class ModelSpec:
    id: str
    label: str                     # الاسم في الواجهة
    repo: str                      # مستودع Hugging Face
    files: Tuple[FileSpec, ...]
    ram_mb: int                    # ذروة الذاكرة المقيسة عند التشغيل
    lines_per_sec: float           # على جهاز الاختبار الضعيف (2 نواة)
    license: str
    note: str = ""
    recommended: bool = False
    #: هل يحتاج توكن اللغة كبادئة هدف (NLLB: نعم · m2m100: نعم)
    needs_target_token: bool = True

    @property
    def size(self) -> int:
        return sum(f.size for f in self.files if f.required)

    @property
    def size_mb(self) -> int:
        return int(round(self.size / 1_000_000))

    def url(self, name: str) -> str:
        return "{}/{}/resolve/main/{}".format(HF_HOST, self.repo, name)

    @property
    def brief(self) -> str:
        """سطر عربي واحد يظهر في الواجهة."""
        return "{} · {} ميغا · يحتاج ~{:.1f} غيغا رام · {} · {}".format(
            self.label, self.size_mb, self.ram_mb / 1024.0,
            self.note or "NLLB-200", self.license)


# ── الملفات المشتركة (المُرمِّز نفسه في النموذجين) ────────────────────
_TOK_SHA = "e316b82de11d0f951f370943b3c438311629547285129b0b81dadabd01bca665"
_TOK_CFG_SHA = "d1aa8c3697d3e35674f97b5b7e9c99d22b010f528e80140257d97316be90d044"
_SPECIAL_SHA = "992bd4ed610d644d6823081937bcc91bb8878dd556cea4ae5327f2480361330e"

_FILES_600M = (
    FileSpec("model.bin", 622595991,
             "ed1beaf75134de7505315a5223162f56acff397eff6b50638a500d3936fe707b"),
    FileSpec("tokenizer.json", 17331176, _TOK_SHA),
    FileSpec("shared_vocabulary.txt", 2568098,
             "a132a83330f45514c2476eb81d1d69b3c41762264d16ce0a7ea982e5d6c728e5"),
    FileSpec("tokenizer_config.json", 564, _TOK_CFG_SHA),
    FileSpec("special_tokens_map.json", 3548, _SPECIAL_SHA),
    FileSpec("config.json", 159,
             "0c2f6fa2057c7264d052fb4a62ba3476eeae70487acddfa8e779a53a00cbf44c"),
)

_FILES_1_3B = (
    FileSpec("model.bin", 1377755738,
             "89dc4b9eb7f4dcd3ff36023c9b1c55fcecb47ddc0df97ab31b068ef9cf194940"),
    FileSpec("tokenizer.json", 17331176, _TOK_SHA),
    FileSpec("shared_vocabulary.json", 5921176,
             "af53bfd0e6f726209e7325e45b87ab3b14e5856f7d42d7b9be91de3287c45267"),
    FileSpec("tokenizer_config.json", 564, _TOK_CFG_SHA),
    FileSpec("special_tokens_map.json", 3548, _SPECIAL_SHA),
    FileSpec("config.json", 1071,
             "bb11352c2579e31d4251500cd3d813beb6ab083c8a60268db52e9698c1c9cda2"),
    FileSpec("generation_config.json", 189,
             "0bb604cdb8392649176935a447ce994128f170a6908c135a17d0e3dfb8113cb2"),
)

MODEL_SPECS: Dict[str, ModelSpec] = {
    "nllb-600m": ModelSpec(
        id="nllb-600m",
        label="NLLB-200 ‏600M (مُوصى به)",
        repo="JustFrederik/nllb-200-distilled-600M-ct2-int8",
        files=_FILES_600M,
        ram_mb=1253,
        lines_per_sec=11.8,
        license="CC-BY-NC-4.0 (غير تجاري)",
        note="NLLB-200 distilled 600M · int8",
        recommended=True,
    ),
    "nllb-1.3b": ModelSpec(
        id="nllb-1.3b",
        label="NLLB-200 ‏1.3B (أعلى جودة)",
        repo="OpenNMT/nllb-200-distilled-1.3B-ct2-int8",
        files=_FILES_1_3B,
        ram_mb=3072,
        lines_per_sec=4.5,
        license="CC-BY-NC-4.0 (غير تجاري)",
        note="NLLB-200 distilled 1.3B · int8",
    ),
}

DEFAULT_MODEL_ID = "nllb-600m"


def get_spec(model_id: str) -> ModelSpec:
    """يرجع تعريف النموذج أو يرفع خطأً عربياً واضحاً."""
    mid = (model_id or "").strip().lower()
    spec = MODEL_SPECS.get(mid)
    if spec is None:
        raise ModelError("نموذج غير معروف: «{}». المتاح: {}".format(
            model_id, " · ".join(MODEL_SPECS)))
    return spec


def models_root(path: Optional[str] = None) -> str:
    """مجلد النماذج (يمكن تجاوزه في الاختبارات)."""
    if path or os.environ.get("GFTP_MODELS_DIR"):
        return path or os.environ.get("GFTP_MODELS_DIR")
    # مجلد البيانات المحلي (جيجابايتات: لا تتنقّل مع الحساب)؛ مجلد models قديم غير فارغ
    # بجانب البرنامج يبقى مستعملاً بدل نسخ النماذج
    try:
        from utils.app_paths import user_dir
        return user_dir("models", local=True, keep_legacy=True)
    except Exception:                    # noqa: BLE001
        _swallowed()
        return _ROOT


def model_dir(model_id: str, root: Optional[str] = None) -> str:
    return os.path.join(models_root(root), get_spec(model_id).id)


def missing_files(model_id: str, root: Optional[str] = None) -> Tuple[str, ...]:
    """أسماء الملفات الناقصة أو ذات الحجم الخاطئ (لا يتحقق من البصمة — مكلف)."""
    d = model_dir(model_id, root)
    out = []
    for f in get_spec(model_id).files:
        if not f.required:
            continue
        p = os.path.join(d, f.name)
        try:
            if os.path.getsize(p) != f.size:
                out.append(f.name)
        except OSError:
            out.append(f.name)
    return tuple(out)


def is_installed(model_id: str, root: Optional[str] = None) -> bool:
    return not missing_files(model_id, root)


def installed_ids(root: Optional[str] = None) -> Tuple[str, ...]:
    return tuple(mid for mid in MODEL_SPECS if is_installed(mid, root))
