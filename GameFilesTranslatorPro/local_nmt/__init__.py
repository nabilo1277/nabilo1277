#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ترجمة محلية بلا إنترنت — نماذج NLLB-200 بصيغة CTranslate2.

الحزمة مستقلّة تماماً عن Qt، وتتكوّن من أربعة أجزاء:

  specs.py         تعريف النماذج: الملفات وأحجامها وبصمات SHA-256 وأرقامها.
  download.py      تحميل قابل للاستكمال + تحقّق بصمة + تثبيت/حذف.
  worker.py        العملية الفرعية التي تُحمّل النموذج فعلياً وتترجم.
  client.py        الواجهة من البرنامج إلى العامل (JSON على أنابيب).

لماذا عملية فرعية؟
==================
نموذج 1.3B يستهلك ~3 غيغابايت رام. لو نُفّد داخل عملية الواجهة ونفدت الذاكرة،
يسقط البرنامج كلّه ويضيع عمل المستخدم. العامل المعزول يموت وحده، والواجهة تكتشف
الموت وتشرح السبب وتكمل — وهذا درس بناء 50 (لا شيء ثقيل داخل الواجهة).
"""

from .specs import (DEFAULT_MODEL_ID, MODEL_SPECS, ModelSpec, FileSpec,
                    get_spec, model_dir, models_root, installed_ids, is_installed,
                    missing_files, ModelError)
from .client import (LocalNMTClient, LocalNMTError, deps_status, deps_ready,
                     get_client, translate_batch, shutdown)

__all__ = [
    "DEFAULT_MODEL_ID", "MODEL_SPECS", "ModelSpec", "FileSpec", "get_spec",
    "model_dir", "models_root", "installed_ids", "is_installed", "missing_files",
    "ModelError", "LocalNMTClient", "LocalNMTError", "deps_status", "deps_ready",
    "get_client", "translate_batch", "shutdown",
]
