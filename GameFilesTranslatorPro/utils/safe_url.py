#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
safe_url.py — فتح روابط الشبكة بمخططات مسموحة فقط (http/https).

`urllib.request.urlopen` يقبل بصمت مخططات مثل `file://` و`ftp://` و`data:`.
وإن وصل عنوان من مصدر غير موثوق (ملف إعدادات، فهرس حزمة نماذج، ردّ خادم) إلى
مسار تنزيل أو نداء مزوّد، صار بإمكانه قراءة ملفات محلية أو الكتابة فوقها.
هذا الغلاف:

  * يرفض أي مخطط غير http/https قبل فتح الاتصال (ValueError برسالة عربية).
  * يتحقّق من **كل تحويل (redirect)** بنفس القاعدة، فلا يُقاد الاتصال إلى `file:`.
  * يبقى بديلاً مباشراً: `safe_urlopen(req, timeout=...)` يعيد نفس كائن الردّ.

الاختبارات: tests/test_safe_url.py
"""

from __future__ import annotations

import urllib.request

ALLOWED_SCHEMES = ("http", "https")


def _require_http(url: str) -> None:
    """يرفع ValueError إن لم يكن المخطط http/https."""
    scheme = (urllib.parse.urlsplit(url or "").scheme or "").lower()
    if scheme not in ALLOWED_SCHEMES:
        raise ValueError(
            "عنوان غير مسموح ({}): يُسمح بـ http/https فقط — {}".format(scheme or "بلا مخطط", url)
        )


class _GuardedRedirectHandler(urllib.request.HTTPRedirectHandler):
    """نفس سلوك urllib، لكن كل تحويل يُفحص قبل اتباعه."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102
        _require_http(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_GuardedRedirectHandler)


def safe_urlopen(url_or_request, timeout: float = 30, **kwargs):
    """بديل آمن لـ`urlopen`: مخطط http/https فقط، وفحص التحويلات.

    يقبل كائن `urllib.request.Request` أو نصّ العنوان. باقي الوسائط تمرَّر كما هي.
    """
    url = getattr(url_or_request, "full_url", url_or_request)
    _require_http(url)
    return _OPENER.open(url_or_request, timeout=timeout, **kwargs)


def safe_request(url: str, **kwargs):
    """يبني `urllib.request.Request` بعد التحقق من المخطط.

    بناء الطلب نفسه نقطة خطر أيضاً (يمكن حفظ `file://` في الطلب ثم فتحه لاحقاً)،
    لذلك يُفحص هنا مرة واحدة، و`safe_urlopen` يفحص مرة أخرى قبل الفتح.
    """
    _require_http(url)
    return urllib.request.Request(url, **kwargs)     # noqa: S310 — المخطط مُتحقَّق منه أعلاه


def is_http_url(url: str) -> bool:
    """هل العنوان http/https؟ (للفحص بلا فتح اتصال)."""
    try:
        _require_http(url)
    except ValueError:
        return False
    return True
