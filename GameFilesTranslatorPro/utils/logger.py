#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
نظام تسجيل الأحداث
"""

import logging
import os
from datetime import datetime


class AppLogger:
    """مسجل أحداث التطبيق"""

    def __init__(self, log_dir: str = None):
        if log_dir is None:
            log_dir = os.environ.get("GTP_LOG_DIR") or None      # الاختبارات: مجلد مؤقت
        if log_dir is None:
            from utils.app_paths import user_dir
            log_dir = user_dir("logs", local=True)
        self.log_dir = log_dir
        os.makedirs(log_dir, exist_ok=True)

        log_file = os.path.join(
            log_dir,
            f"translator_{datetime.now().strftime('%Y%m%d')}.log"
        )

        self.logger = logging.getLogger("GameTranslator")
        self.logger.setLevel(logging.DEBUG)

        if not self.logger.handlers:
            # ملف السجل
            fh = logging.FileHandler(log_file, encoding="utf-8")
            fh.setLevel(logging.DEBUG)

            # وحدة التحكم
            ch = logging.StreamHandler()
            ch.setLevel(logging.INFO)

            fmt = logging.Formatter(
                "%(asctime)s | %(levelname)-8s | %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S"
            )
            fh.setFormatter(fmt)
            ch.setFormatter(fmt)

            self.logger.addHandler(fh)
            self.logger.addHandler(ch)

    def info(self, msg: str):
        self.logger.info(msg)

    def error(self, msg: str):
        self.logger.error(msg)

    def warning(self, msg: str):
        self.logger.warning(msg)

    def debug(self, msg: str):
        self.logger.debug(msg)
