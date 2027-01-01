#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
تحميل النماذج — قابل للاستكمال، مُتحقَّق بالبصمة، وبلا Qt.

المبدأ: إن انقطع الإنترنت في الميغابايت 700 لا نبدأ من الصفر. نكتب في ملف
‎‎<name>.part‎‎ ونطلب من الخادم تكملته (‎Range: bytes=N-‎). بعد اكتمال الحجم
نحسب SHA-256 ونقارنه بالبصمة المشحونة مع البرنامج، ثم نُعيد تسمية الملف
النهائي. ملف تالف أو ناقص ⇒ خطأ عربي واضح، لا نموذج يعمل نصف عمل.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, Dict, Optional

from .specs import (FileSpec, ModelError, ModelSpec, get_spec, model_dir,
                    missing_files)
from utils.safe_url import safe_request, safe_urlopen   # http/https فقط + فحص التحويلات

CHUNK = 1 << 20                 # ميغابايت لكل قراءة
TIMEOUT = 30                    # ثانية بلا بيانات = خطأ
UA = "GameFilesTranslatorPro/nllb-downloader"


@dataclass
class Progress:
    """حالة تحميل واحدة — تُمرَّر للواجهة."""
    model_id: str
    file: str = ""
    file_index: int = 0
    file_count: int = 1
    done: int = 0               # بايتات هذا الملف
    file_size: int = 0
    total_done: int = 0         # بايتات كل النموذج
    total: int = 0
    verifying: bool = False

    @property
    def percent(self) -> float:
        return (100.0 * self.total_done / self.total) if self.total else 0.0

    def line(self) -> str:
        """نص عربي جاهز للعرض في شريط الحالة."""
        if self.verifying:
            return "يتحقّق من البصمة: {}…".format(self.file)
        return "{:.0f}٪ — {} ({}/{} ميغا)".format(
            self.percent, self.file, self.total_done // 1_000_000, self.total // 1_000_000)


def free_space(path: str) -> int:
    """المساحة المتاحة على القرص الذي يحوي المسار (أقرب أب موجود)."""
    p = os.path.abspath(path)
    while p and not os.path.exists(p):
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    try:
        return shutil.disk_usage(p).free
    except OSError:
        return -1


def sha256_of(path: str, on_progress: Optional[Callable[[int], None]] = None) -> str:
    h = hashlib.sha256()
    done = 0
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(CHUNK), b""):
            h.update(chunk)
            done += len(chunk)
            if on_progress is not None:
                on_progress(done)
    return h.hexdigest()


class Cancelled(Exception):
    """أُلغي التحميل بطلب المستخدم — لا يُعدّ فشلاً."""


def _download_one(spec: ModelSpec, f: FileSpec, dest: str,
                  on_bytes: Optional[Callable[[int], None]] = None,
                  should_stop: Optional[Callable[[], bool]] = None) -> None:
    """ينزّل ملفاً واحداً باستكمال، ثم يتحقّق من بصمته ويُثبّته."""
    final = os.path.join(dest, f.name)
    part = final + ".part"

    # ملف موجود بالحجم الصحيح؟ لا نُعيد تحميله (لكن نتحقّق من البصمة عند الطلب).
    if os.path.exists(final) and os.path.getsize(final) == f.size:
        if on_bytes is not None:
            on_bytes(f.size)
        return

    have = os.path.getsize(part) if os.path.exists(part) else 0
    if have > f.size:              # ملف خرب أكبر من الأصل — ابدأ من الصفر
        os.remove(part)
        have = 0
    if have and on_bytes is not None:
        on_bytes(have)

    url = spec.url(f.name)
    req = safe_request(url, headers={"User-Agent": UA})
    if have:
        req.add_header("Range", "bytes={}-".format(have))

    mode = "ab" if have else "wb"
    try:
        with safe_urlopen(req, timeout=TIMEOUT) as resp:
            status = getattr(resp, "status", 200)
            if have and status == 200:
                # الخادم تجاهل الطلب ⇒ ابدأ من جديد بدل أن نُلصق بايتات في المكان الخطأ
                have = 0
                mode = "wb"
            with open(part, mode) as out:
                while True:
                    if should_stop is not None and should_stop():
                        raise Cancelled()
                    chunk = resp.read(CHUNK)
                    if not chunk:
                        break
                    out.write(chunk)
                    have += len(chunk)
                    if on_bytes is not None:
                        on_bytes(len(chunk))
    except urllib.error.HTTPError as exc:
        if exc.code == 416:        # لا شيء لإضافته: الملف مكتمل أصلاً
            pass
        else:
            raise ModelError("تعذّر تحميل {}: خطأ {} من الخادم.".format(f.name, exc.code)) from exc
    except (urllib.error.URLError, socket.timeout, ConnectionError) as exc:
        raise ModelError("تعذّر تحميل {}: انقطع الاتصال ({}). التحميل يُستكمل من "
                         "حيث توقّف إن أعدت المحاولة.".format(f.name, exc)) from exc
    except OSError as exc:
        raise ModelError("تعذّر الكتابة على القرص أثناء تحميل {}: {}".format(f.name, exc)) from exc

    size = os.path.getsize(part) if os.path.exists(part) else 0
    if size != f.size:
        raise ModelError("{} نزل بحجم {} بايت بدل {} — الملف ناقص ولم يُثبَّت.".format(
            f.name, size, f.size))

    digest = sha256_of(part)
    if digest.lower() != f.sha256.lower():
        os.remove(part)
        raise ModelError("بصمة {} لا تطابق المتوقّع — حُذف الملف التالف، أعد المحاولة.".format(
            f.name))
    os.replace(part, final)


def download_model(model_id: str, root: Optional[str] = None,
                   on_progress: Optional[Callable[[Progress], None]] = None,
                   should_stop: Optional[Callable[[], bool]] = None) -> str:
    """ينزّل النموذج كاملاً ويُرجع مجلده. يرفع `ModelError` أو `Cancelled`."""
    spec = get_spec(model_id)
    dest = model_dir(spec.id, root)
    os.makedirs(dest, exist_ok=True)

    total = spec.size
    need = total - sum((os.path.getsize(os.path.join(dest, f.name))
                        for f in spec.files if os.path.exists(os.path.join(dest, f.name))), 0)
    free = free_space(dest)
    if free >= 0 and free < need * 1.1 + (64 << 20):
        raise ModelError("المساحة لا تكفي: تحتاج ~{:.0f} ميغا والمتاح {:.0f} ميغا.".format(
            need / 1e6, free / 1e6))

    prog = Progress(model_id=spec.id, total=total)
    files = [f for f in spec.files if f.required]
    prog.file_count = len(files)
    base_done = 0
    for i, f in enumerate(files):
        prog.file = f.name
        prog.file_index = i
        prog.file_size = f.size
        prog.done = 0
        prog.total_done = base_done
        prog.verifying = False
        if on_progress:
            on_progress(prog)

        def on_bytes(n: int, _f=f, _base=base_done) -> None:
            prog.done += n
            prog.total_done = _base + min(prog.done, _f.size)
            if on_progress:
                on_progress(prog)

        _download_one(spec, f, dest, on_bytes=on_bytes, should_stop=should_stop)
        prog.verifying = True
        prog.total_done = base_done + f.size
        if on_progress:
            on_progress(prog)
        base_done += f.size

    left = missing_files(spec.id, root)
    if left:
        raise ModelError("اكتمل التحميل لكن هذه الملفات ناقصة: " + " · ".join(left))
    prog.file = ""
    prog.verifying = False
    prog.total_done = total
    if on_progress:
        on_progress(prog)
    return dest


def verify_model(model_id: str, root: Optional[str] = None,
                 on_progress: Optional[Callable[[Progress], None]] = None,
                 should_stop: Optional[Callable[[], bool]] = None) -> Dict[str, str]:
    """يتحقّق من بصمة كل ملف. يُرجع {اسم الملف: "ok" | سبب الفشل}."""
    spec = get_spec(model_id)
    dest = model_dir(spec.id, root)
    out: Dict[str, str] = {}
    total = spec.size
    done = 0
    prog = Progress(model_id=spec.id, total=total, verifying=True,
                    file_count=len(spec.files))
    for f in spec.files:
        if not f.required:
            continue
        p = os.path.join(dest, f.name)
        prog.file = f.name
        if not os.path.exists(p):
            out[f.name] = "مفقود"
            done += f.size
            continue
        if os.path.getsize(p) != f.size:
            out[f.name] = "حجم خاطئ"
            done += f.size
            continue
        if on_progress:
            on_progress(prog)
        if should_stop is not None and should_stop():
            raise Cancelled()
        digest = sha256_of(p)
        out[f.name] = "ok" if digest.lower() == f.sha256.lower() else "بصمة مختلفة"
        done += f.size
        prog.total_done = done
    if on_progress:
        on_progress(prog)
    return out


def remove_model(model_id: str, root: Optional[str] = None) -> int:
    """يحذف ملفات النموذج ويُرجع عدد البايتات المحرَّرة."""
    spec = get_spec(model_id)
    dest = model_dir(spec.id, root)
    freed = 0
    if not os.path.isdir(dest):
        return 0
    for f in spec.files:
        p = os.path.join(dest, f.name)
        for path in (p, p + ".part"):
            try:
                freed += os.path.getsize(path)
                os.remove(path)
            except OSError:
                pass
    try:
        os.rmdir(dest)             # ينجح فقط إن كان فارغاً — لا نحذف مجلد المستخدم
    except OSError:
        pass
    return freed


def installed_size(model_id: str, root: Optional[str] = None) -> int:
    dest = model_dir(model_id, root)
    total = 0
    for f in get_spec(model_id).files:
        try:
            total += os.path.getsize(os.path.join(dest, f.name))
        except OSError:
            pass
    return total
