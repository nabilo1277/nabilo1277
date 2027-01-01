#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
سطر أوامر للتحميل — تستدعيه نافذة «مدير النماذج» في عملية فرعية.

لماذا عملية فرعية؟ لأن التحميل طويل، والواجهة يجب أن تبقى حيّة، وإلغاؤه يجب أن
يكون فورياً (إنهاء العملية). ولأن العامل **لا يلمس Qt أبداً** فلا خطر من الخيوط.

    python -m local_nmt.download_cli --list
    python -m local_nmt.download_cli --model nllb-600m --dest <dir>
    python -m local_nmt.download_cli --verify nllb-600m --dest <dir>
    python -m local_nmt.download_cli --remove nllb-600m --dest <dir>

المخرجات على stdout أسطر آلة-قراءة:
    INFO     <نص عربي>
    PROGRESS <بالمئة> <المنجَز> <الكل> <اسم الملف>
    OK       <نص>
    ERROR    <نص>
كل ما ليس من هذه الأسطر ذهب إلى stderr.
"""

from __future__ import annotations

import argparse
import sys
from typing import List, Optional

from . import download as D
from .specs import (DEFAULT_MODEL_ID, MODEL_SPECS, ModelError, get_spec,
                    is_installed)


def _force_utf8() -> None:
    """على ويندوز يكون ترميز الأنبوب cp1252/cp437 فيفشل طباعة العربية.

    نُجبر UTF-8 على مخرجي العملية قبل أي كتابة — هذا هو الإصلاح الجذري لخطأ
    `UnicodeEncodeError: 'charmap' codec can't encode characters`.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:                            # noqa: BLE001, S110 — أفضل مجهود: ترميز المخرج
            pass


def _emit(kind: str, *parts) -> None:
    sys.stdout.write("{} {}\n".format(kind, " ".join(str(p) for p in parts)))
    sys.stdout.flush()


def main(argv: Optional[List[str]] = None) -> int:
    _force_utf8()
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--list", action="store_true", help="اعرض النماذج وحالتها")
    ap.add_argument("--model", default=DEFAULT_MODEL_ID)
    ap.add_argument("--dest", default="")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--remove", action="store_true")
    ap.add_argument("--argos", default="", help="نزّل حزمة Argos بالمفتاح (مثل en_ar)")
    ap.add_argument("--argos-file", dest="argos_file", default="",
                    help="ثبّت حزمة .argosmodel من ملف محلي")
    ap.add_argument("--argos-list", dest="argos_list", action="store_true")
    a = ap.parse_args(argv)
    root = a.dest or None

    try:
        if getattr(a, "argos_list", False):
            from . import argos as A
            for entry, installed, state in A.catalog_entries(root):
                _emit("INFO", entry.key, entry.pair_label, entry.size_mb, "MB",
                      "installed" if installed else "missing", "|", state)
            return 0

        if getattr(a, "argos", ""):
            from . import argos as A
            _emit("INFO", "يبدأ تنزيل حزمة Argos", a.argos)

            def _prog(phase, done, total):
                _emit("PROGRESS", "%.0f" % (100.0 * done / total if total else 0),
                      done, total, phase)
            info = A.download_and_install(a.argos, root, on_progress=_prog)
            _emit("OK", "ثُبّتت حزمة", info.key, "في", A.package_dir(info.key, root))
            return 0

        if getattr(a, "argos_file", ""):
            from . import argos as A
            _emit("INFO", "يثبّت حزمة من ملف…")

            def _prog2(done, total):
                _emit("PROGRESS", "%.0f" % (100.0 * done / total if total else 0),
                      done, total, "install")
            info = A.install_from_file(a.argos_file, root, on_progress=_prog2)
            _emit("OK", "ثُبّتت حزمة", info.key, "في", A.package_dir(info.key, root))
            return 0

        if a.list:
            for mid, spec in MODEL_SPECS.items():
                _emit("INFO", mid, spec.size_mb, "MB", "installed" if is_installed(mid, root)
                      else "missing", "|", spec.label)
            return 0

        get_spec(a.model)                     # فحص الاسم مبكراً

        if a.remove:
            freed = D.remove_model(a.model, root)
            _emit("OK", "حُذف النموذج وتحرّر", freed // 1_000_000, "ميغابايت")
            return 0

        if a.verify:
            _emit("INFO", "يتحقّق من البصمة…")
            res = D.verify_model(a.model, root,
                                 on_progress=lambda p: _emit("PROGRESS", "%.0f" % p.percent,
                                                             p.total_done, p.total,
                                                             p.file or "-"))
            bad = {k: v for k, v in res.items() if v != "ok"}
            if bad:
                _emit("ERROR", "ملفات لا تطابق:", "; ".join("{}={}".format(k, v) for k, v in bad.items()))
                return 3
            _emit("OK", "كل الملفات سليمة ({} ملف)".format(len(res)))
            return 0

        _emit("INFO", "يبدأ تحميل", a.model)
        path = D.download_model(
            a.model, root,
            on_progress=lambda p: _emit("PROGRESS", "%.0f" % p.percent,
                                        p.total_done, p.total,
                                        ("verify:" + p.file) if p.verifying else (p.file or "-")))
        _emit("OK", "اكتمل التحميل في", path)
        return 0

    except D.Cancelled:
        _emit("ERROR", "أُلغي التحميل")
        return 4
    except ModelError as exc:
        _emit("ERROR", str(exc))
        return 2
    except KeyboardInterrupt:
        _emit("ERROR", "أُلغي من لوحة المفاتيح")
        return 4
    except Exception as exc:                              # noqa: BLE001
        _emit("ERROR", "خطأ غير متوقع: {}".format(exc))
        return 1


if __name__ == "__main__":                                # pragma: no cover
    raise SystemExit(main())
