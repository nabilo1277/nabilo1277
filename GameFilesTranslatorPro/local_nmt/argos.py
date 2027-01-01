#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
حزم Argos Translate — نماذج ترجمة محلية صغيرة وسريعة (‎.argosmodel‎).

لماذا Argos إلى جانب NLLB؟
==========================
  • **أخف وأسرع بكثير**: 182 ميغا رام و63 سطر/ث في القياس، مقابل 1.2 غيغا و12 سطر/ث
    لـ NLLB-600M. على جهاز ضعيف أو مشروع 11 ألف سطر، هذا فرق ساعات.
  • **زوج لغوي واحد لكل حزمة** (en→ar · ar→en …): حجم صغير (88 ميغا) وجودة موجّهة.
  • العيب: جودة أقل في مصطلحات الألعاب، وقد تُسقط رموزاً مثل `[E]` (تعالجها طبقة
    الحماية عندنا لأنها تختبر `needs_protection`).
  • **بلا نموذج لغوي هدف** (خلافاً لـ NLLB): المُرمِّز SentencePiece مباشرة.

بنية الحزمة (‎.argosmodel‎ = ملف ZIP):
    <pair>/metadata.json          {"from_code": "en", "to_code": "ar", ...}
    <pair>/sentencepiece.model    المُرمِّز (نستخدمه بدل tokenizer.json)
    <pair>/shared_vocabulary.txt
    <pair>/model/model.bin        نموذج CTranslate2
    <pair>/stanza/…               أدوات تحليل لغوي لا نحتاجها ⇒ لا نستخرجها

هذا الملف بلا Qt وبلا شبكة (عدا دالة التنزيل)، وكل رسالة خطأ فيه عربية.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from .specs import ModelError, models_root
from utils.safe_url import safe_request, safe_urlopen   # http/https فقط + فحص التحويلات

CHUNK = 1 << 20
TIMEOUT = 30
UA = "GameFilesTranslatorPro/argos"

#: الملفات التي نحتاجها فعلاً من الحزمة (نترك stanza لتوفير المساحة).
NEEDED_SUFFIXES = ("metadata.json", "sentencepiece.model",
                   "shared_vocabulary.txt", "README.md")
NEEDED_PREFIX = "model/"

LICENSE_NOTE = ("الترخيص غير مذكور في metadata.json داخل الحزمة. المشروع (Argos Translate) "
                "مفتوح المصدر، والحزم تُنشر من argos-net.com، وتشمل نماذج Stanza "
                "(Apache-2.0). راجع argosopentech قبل أي استعمال تجاري.")


@dataclass(frozen=True)
class ArgosEntry:
    """حزمة معروفة في الفهرس (أو حزمة محلية ثبّتها المستخدم)."""
    key: str                  # "en_ar"
    from_code: str
    to_code: str
    url: str = ""
    size: int = 0
    sha256: str = ""
    version: str = "1.0"

    @property
    def pair_label(self) -> str:
        return "{} → {}".format(_name(self.from_code), _name(self.to_code))

    @property
    def size_mb(self) -> int:
        return int(round(self.size / 1_000_000))

    @property
    def package_name(self) -> str:
        return "translate-{}_{}-{}.argosmodel".format(self.from_code, self.to_code,
                                                      self.version.replace(".", "_"))


_NAMES = {"en": "إنجليزي", "ar": "عربي", "fr": "فرنسي", "es": "إسباني", "tr": "تركي",
          "de": "ألماني", "ru": "روسي", "fa": "فارسي", "ur": "أردي", "hi": "هندي"}


def _name(code: str) -> str:
    return _NAMES.get((code or "").lower(), (code or "?").upper())


#: الحزم المعروفة — الأحجام والبصمات مقيسة على الملفات المنزّلة فعلياً.
ARGOS_CATALOG: Dict[str, ArgosEntry] = {
    "en_ar": ArgosEntry(
        key="en_ar", from_code="en", to_code="ar",
        url="https://argos-net.com/v1/translate-en_ar-1_0.argosmodel",
        size=88502631,
        sha256="e2a6e84337f7ebbb55f9dc61dcba3a861c0d786ae5a46fa198fd8d6473f5c775"),
    "ar_en": ArgosEntry(
        key="ar_en", from_code="ar", to_code="en",
        url="https://argos-net.com/v1/translate-ar_en-1_0.argosmodel",
        size=81869670,
        sha256="bc98cd4e27ca1cebfae9b7086b2ebc635e4dbed45e7cb5f0891cb7d22feacfad"),
}

#: مرادفات أكواد اللغات كما تصل من الواجهة.
_ALIASES = {
    "en": "en", "eng": "en", "english": "en", "الإنجليزية": "en", "إنجليزي": "en",
    "ar": "ar", "ara": "ar", "arabic": "ar", "العربية": "ar", "عربي": "ar",
    "fr": "fr", "french": "fr", "de": "de", "german": "de", "es": "es",
    "spanish": "es", "tr": "tr", "turkish": "tr", "ru": "ru", "fa": "fa", "ur": "ur",
}


def norm_code(code: str) -> str:
    """«English» / «EN» / «ar-SA» ⇒ «en» / «ar» (وإلا يُرجَع الحرفان الأولان)."""
    c = str(code or "").strip().lower()
    if not c:
        return ""
    if c in _ALIASES:
        return _ALIASES[c]
    base = c.replace("_", "-").split("-")[0]
    return _ALIASES.get(base, base[:2])


def package_dir(key: str, root: Optional[str] = None) -> str:
    """مجلد الحزمة المثبّتة: models/argos-<key>/"""
    return os.path.join(models_root(root), "argos-" + key)


# ══════════════════════════════════════════════════════════════════
#  قراءة حزمة .argosmodel والتحقق منها
# ══════════════════════════════════════════════════════════════════

@dataclass
class PackageInfo:
    path: str
    from_code: str
    to_code: str
    version: str
    inner: str                       # اسم المجلد داخل الحزمة
    size: int
    has_model: bool
    has_spm: bool
    members: Tuple[str, ...] = ()

    @property
    def key(self) -> str:
        return "{}_{}".format(self.from_code, self.to_code)


def inspect_package(path: str) -> PackageInfo:
    """يفحص ملف ‎.argosmodel‎ ويُرجع بياناته، أو يرفع ModelError عربية."""
    if not os.path.isfile(path):
        raise ModelError("الملف غير موجود: {}".format(path))
    if not zipfile.is_zipfile(path):
        raise ModelError("هذا ليس ملف ‎.argosmodel‎ صالحاً (ليس أرشيف ZIP).")
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            meta_name = next((n for n in names if n.endswith("/metadata.json")
                              or n == "metadata.json"), "")
            if not meta_name:
                raise ModelError("الحزمة لا تحوي metadata.json — ملف Argos غير مكتمل؟")
            try:
                meta = json.loads(z.read(meta_name).decode("utf-8", "replace"))
            except ValueError as exc:
                raise ModelError("metadata.json تالف داخل الحزمة: {}".format(exc)) from exc
            inner = meta_name.rsplit("/", 1)[0] if "/" in meta_name else ""
            prefix = (inner + "/") if inner else ""
            has_model = any(n == prefix + "model/model.bin" for n in names)
            has_spm = any(n == prefix + "sentencepiece.model" for n in names)
            if not has_model:
                raise ModelError("الحزمة لا تحوي model/model.bin — نموذجها ناقص.")
            if not has_spm:
                raise ModelError("الحزمة لا تحوي sentencepiece.model — المُرمِّز ناقص.")
            fr = norm_code(meta.get("from_code", ""))
            to = norm_code(meta.get("to_code", ""))
            if not fr or not to:
                raise ModelError("metadata.json لا يحدّد اللغتين (from_code/to_code).")
            return PackageInfo(path=path, from_code=fr, to_code=to,
                               version=str(meta.get("package_version", "1.0")),
                               inner=inner, size=os.path.getsize(path),
                               has_model=True, has_spm=True,
                               members=tuple(names))
    except zipfile.BadZipFile as exc:
        raise ModelError("أرشيف الحزمة تالف: {}".format(exc)) from exc


def install_from_file(path: str, root: Optional[str] = None,
                      on_progress: Optional[Callable[[int, int], None]] = None) -> PackageInfo:
    """يثبّت حزمة من ملف محلي: يستخرج ما نحتاجه فقط ويضعها في models/argos-<pair>/."""
    info = inspect_package(path)
    dest = package_dir(info.key, root)
    os.makedirs(dest, exist_ok=True)
    prefix = (info.inner + "/") if info.inner else ""
    try:
        with zipfile.ZipFile(path) as z:
            members = [n for n in z.namelist()
                       if not n.endswith("/") and n.startswith(prefix)
                       and (n[len(prefix):] in NEEDED_SUFFIXES
                            or n[len(prefix):].startswith(NEEDED_PREFIX))]
            total = sum(z.getinfo(n).file_size for n in members) or 1
            done = 0
            for n in members:
                rel = n[len(prefix):]
                target = os.path.join(dest, rel.replace("/", os.sep))
                # Zip-Slip: اسم عضو فيه ../ أو مسار مطلق يخرج من مجلد الحزمة ⇒ رفض الحزمة كلها
                if os.path.commonpath([os.path.abspath(dest), os.path.abspath(target)]) != os.path.abspath(dest):
                    raise ModelError("الحزمة تحوي مساراً مشبوهاً خارج مجلدها ({}) — رُفضت.".format(n))
                os.makedirs(os.path.dirname(target), exist_ok=True)
                tmp = target + ".part"
                with z.open(n) as src, open(tmp, "wb") as out:
                    while True:
                        chunk = src.read(CHUNK)
                        if not chunk:
                            break
                        out.write(chunk)
                        done += len(chunk)
                        if on_progress is not None:
                            on_progress(done, total)
                os.replace(tmp, target)
    except (OSError, zipfile.BadZipFile) as exc:
        raise ModelError("تعذّر استخراج الحزمة: {}".format(exc)) from exc

    # توثيق المصدر (مفيد للمستخدم ولملف الترخيص)
    try:
        with open(os.path.join(dest, "SOURCE.json"), "w", encoding="utf-8") as fh:
            json.dump({"installed_from": os.path.abspath(path),
                       "package": os.path.basename(path),
                       "from_code": info.from_code, "to_code": info.to_code,
                       "version": info.version, "license_note": LICENSE_NOTE},
                      fh, ensure_ascii=False, indent=1)
    except OSError:
        pass
    return info


def verify_installed(key: str, root: Optional[str] = None) -> Tuple[bool, str]:
    """هل الحزمة المثبّتة مكتملة على القرص؟"""
    d = package_dir(key, root)
    need = (os.path.join(d, "metadata.json"),
            os.path.join(d, "sentencepiece.model"),
            os.path.join(d, "model", "model.bin"))
    missing = [os.path.basename(p) for p in need if not os.path.isfile(p)]
    if missing:
        return False, "ملفات ناقصة: " + " · ".join(missing)
    return True, ""


def installed_keys(root: Optional[str] = None) -> Tuple[str, ...]:
    base = models_root(root)
    out = []
    try:
        for name in sorted(os.listdir(base)):
            if name.startswith("argos-"):
                key = name[len("argos-"):]
                if verify_installed(key, root)[0]:
                    out.append(key)
    except OSError:
        pass
    return tuple(out)


def installed_size(key: str, root: Optional[str] = None) -> int:
    d = package_dir(key, root)
    total = 0
    for cur, _dirs, files in os.walk(d):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(cur, f))
            except OSError:
                pass
    return total


def remove(key: str, root: Optional[str] = None) -> int:
    """يحذف حزمة مثبّتة ويُرجع البايتات المحرّرة."""
    d = package_dir(key, root)
    if not os.path.isdir(d):
        return 0
    freed = installed_size(key, root)
    shutil.rmtree(d, ignore_errors=True)
    return freed


def find_pair(src: str, tgt: str, root: Optional[str] = None) -> Optional[str]:
    """مفتاح الحزمة المثبّتة لهذا الاتجاه، أو None."""
    key = "{}_{}".format(norm_code(src), norm_code(tgt))
    if not key.startswith("_"):
        ok, _why = verify_installed(key, root)
        if ok:
            return key
    return None


def available_pairs(root: Optional[str] = None) -> List[str]:
    return ["{}→{}".format(k.split("_")[0], k.split("_")[1])
            for k in installed_keys(root)]


def catalog_entries(root: Optional[str] = None) -> List[Tuple[ArgosEntry, bool, str]]:
    """[(حزمة, مثبّتة؟, نص الحالة)] — للعرض في الواجهة."""
    rows = []
    for key, entry in ARGOS_CATALOG.items():
        ok, why = verify_installed(key, root)
        if ok:
            state = "✔ مثبّتة ({:.0f} ميغا)".format(installed_size(key, root) / 1e6)
        elif os.path.isdir(package_dir(key, root)):
            state = "ناقصة — " + why
        else:
            state = "غير مثبّتة"
        rows.append((entry, ok, state))
    # حزم ثبّتها المستخدم من ملفات ليست في الفهرس
    for key in installed_keys(root):
        if key not in ARGOS_CATALOG:
            fr, _, to = key.partition("_")
            rows.append((ArgosEntry(key=key, from_code=fr, to_code=to),
                         True, "✔ مثبّتة (محلية)"))
    return rows


# ══════════════════════════════════════════════════════════════════
#  التنزيل (قابل للاستكمال + تحقّق بصمة)
# ══════════════════════════════════════════════════════════════════

class Cancelled(Exception):
    """ألغى المستخدم التنزيل."""


def download_package(key: str, dest_dir: str,
                     on_progress: Optional[Callable[[int, int], None]] = None,
                     should_stop: Optional[Callable[[], bool]] = None) -> str:
    """ينزّل الحزمة إلى `dest_dir` ويُرجع مسار الملف (يُستكمل إن وُجد .part)."""
    entry = ARGOS_CATALOG.get(key)
    if entry is None or not entry.url:
        raise ModelError("حزمة غير معروفة: {}".format(key))
    os.makedirs(dest_dir, exist_ok=True)
    final = os.path.join(dest_dir, entry.package_name)
    part = final + ".part"

    if os.path.isfile(final) and os.path.getsize(final) == entry.size:
        if on_progress:
            on_progress(entry.size, entry.size)
        return final

    have = os.path.getsize(part) if os.path.exists(part) else 0
    if have > entry.size:
        os.remove(part)
        have = 0
    req = safe_request(entry.url, headers={"User-Agent": UA})
    if have:
        req.add_header("Range", "bytes={}-".format(have))
    mode = "ab" if have else "wb"
    try:
        with safe_urlopen(req, timeout=TIMEOUT) as resp:
            if have and getattr(resp, "status", 200) == 200:
                have, mode = 0, "wb"
            with open(part, mode) as out:
                while True:
                    if should_stop is not None and should_stop():
                        raise Cancelled()
                    chunk = resp.read(CHUNK)
                    if not chunk:
                        break
                    out.write(chunk)
                    have += len(chunk)
                    if on_progress:
                        on_progress(min(have, entry.size), entry.size)
    except urllib.error.HTTPError as exc:
        if exc.code != 416:
            raise ModelError("تعذّر تنزيل الحزمة: خطأ {} من الخادم.".format(exc.code)) from exc
    except (urllib.error.URLError, socket.timeout, ConnectionError) as exc:
        raise ModelError("تعذّر تنزيل الحزمة: انقطع الاتصال ({}). يُستكمل إن أعدت "
                         "المحاولة.".format(exc)) from exc
    except OSError as exc:
        raise ModelError("تعذّر الكتابة على القرص: {}".format(exc)) from exc

    size = os.path.getsize(part) if os.path.exists(part) else 0
    if size != entry.size:
        raise ModelError("الحزمة نزلت بحجم {} بايت بدل {} — ناقصة.".format(size, entry.size))
    if entry.sha256:
        h = hashlib.sha256()
        with open(part, "rb") as fh:
            for c in iter(lambda: fh.read(CHUNK), b""):
                h.update(c)
        if h.hexdigest().lower() != entry.sha256.lower():
            os.remove(part)
            raise ModelError("بصمة الحزمة لا تطابق المتوقّع — حُذف الملف التالف.")
    os.replace(part, final)
    return final


def download_and_install(key: str, root: Optional[str] = None,
                         on_progress: Optional[Callable[[str, int, int], None]] = None,
                         should_stop: Optional[Callable[[], bool]] = None) -> PackageInfo:
    """تنزيل ثم تثبيت. `on_progress(phase, done, total)` — phase: "download"|"install"."""
    tmp_dir = os.path.join(models_root(root), "_downloads")
    dl = download_package(key, tmp_dir,
                          on_progress=(lambda d, t: on_progress("download", d, t))
                          if on_progress else None,
                          should_stop=should_stop)
    info = install_from_file(
        dl, root,
        on_progress=(lambda d, t: on_progress("install", d, t)) if on_progress else None)
    try:
        os.remove(dl)
    except OSError:
        pass
    return info
