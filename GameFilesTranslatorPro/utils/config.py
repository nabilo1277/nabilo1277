#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
إدارة الإعدادات والتكوين
"""

import copy
import json
import os
import shutil
import time

try:
    from _version import __version__ as _APP_VERSION
except ImportError:
    _APP_VERSION = "3.8.28"


class ConfigManager:
    """مدير إعدادات التطبيق"""

    DEFAULT_CONFIG = {
        "theme": "dark",
        "source_lang": "English",
        "target_lang": "العربية",
        "provider": "Google Translate",
        "batch_size": 50,
        "speed": "balanced",
        "delay": 0.5,
        "cloud_concurrency": 4,
        "encoding": "",
        "engine_profile": "generic",
        "reserved_chars": "",
        "auto_save": True,
        "window_width": 1400,
        "window_height": 850,
        "recent_files": [],
        "max_recent": 10,
        "version": _APP_VERSION,
        "protection_enabled": True,
        "skip_prefixes": ["DEBUG", "//", "#", "[DEV]", "FIXME", "TODO", "debug_", "test_", "TEMP"],
        "skip_key_prefixes": ["DEBUG_", "TEST_", "TEMP_", "DEV_", "PROC"],
        "no_key_mode": False,
        "locked_tags": True,
        "tm_learn_edits": True,
        "auto_propagate": True,
        "tm_panel_visible": True,
        "tm_fuzzy": False,
        "tm_fuzzy_threshold": 85,
        "glossary_in_prompt": True,
        "provider_models": {},
        "provider_urls": {},
        "lm_studio_url": "http://localhost:1234",
        "lm_studio_model": "",
        "psb_key": "",
        "last_crash_seen": "",
    }

    def __init__(self, config_path: str = None):
        if config_path is None:
            config_path = os.environ.get("GTP_CONFIG_PATH") or None   # الاختبارات: نسخة مؤقتة
        if config_path is None:
            # مجلد بيانات المستخدم (لا بجانب البرنامج) — يُرحَّل من النسخة السابقة تلقائياً
            from utils.app_paths import user_file
            config_path = user_file("config.json", companions=(".bak",))
        self.config_path = config_path
        self.data: dict = {}
        self.last_save_error = None
        self.load()

    def load(self):
        """
        تحميل الإعدادات مع استشفاء ذاتي:
        ملف تالف ⇒ استعادة من أحدث نسخة احتياطية سليمة قبل التخلي للقيم
        الافتراضية، مع عزل الملف التالف لفحصه لاحقاً (لا ضياع صامت).
        """
        if not os.path.exists(self.config_path):
            # القوائم داخل الإعدادات الافتراضية قابلة للتعديل؛ النسخة السطحية
            # كانت تسمح لنسخة ConfigManager واحدة بتلويث بقية النسخ والافتراضيات.
            self.data = copy.deepcopy(self.DEFAULT_CONFIG)
            self.save()
            return
        from utils import errors
        try:
            with open(self.config_path, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("بنية غير متوقعة ({})".format(type(data).__name__))
            self.data = data
            return
        except (ValueError, OSError) as e:          # JSONDecodeError ⊂ ValueError
            reason = e
        restored = self._restore_from_backup()
        aside_base = "{}.corrupt-{}".format(self.config_path, int(time.time()))
        aside = aside_base
        suffix = 1
        while os.path.exists(aside):
            aside = "{}-{}".format(aside_base, suffix)
            suffix += 1
        moved = False
        try:
            os.replace(self.config_path, aside)
            moved = True
            kept = "الملف القديم محفوظ باسم {}".format(os.path.basename(aside))
        except OSError:
            kept = "تعذّر نقل الملف القديم"
        if restored:
            errors.problem("ملف الإعدادات تالف ({}) — استُعيدت آخر نسخة سليمة ({}). {}.".format(
                reason, restored, kept))
            if moved:
                # لا تترك الاستعادة في الذاكرة فقط؛ وإلا اختفت عند التشغيل
                # التالي إن لم يغيّر المستخدم إعداداً يستدعي save().
                self.save()
            return
        errors.problem("ملف الإعدادات تالف ({}) ولا نسخة سليمة — بدأ البرنامج بالإعدادات "
                       "الافتراضية. {}.".format(reason, kept))
        self.data = copy.deepcopy(self.DEFAULT_CONFIG)

    def _restore_from_backup(self):
        for i in (1, 2, 3):
            p = "{}.bak{}".format(self.config_path, i)
            if not os.path.exists(p):
                continue
            try:
                with open(p, "r", encoding="utf-8-sig") as f:
                    data = json.load(f)
                if not isinstance(data, dict):
                    continue
                self.data = data
                return os.path.basename(p)
            except (ValueError, OSError):
                continue
        return ""

    def save(self):
        """
        حفظ ذرّي: كتابة ملف مؤقت + fsync ثم os.replace.
        انقطاع الكهرباء أو امتلاء القرص لا يمكن أن يتركا ملف إعدادات
        نصف مكتوب؛ والأسوأ القديم (except IOError: pass) لم يعد يوجد —
        الفشل يُبلَّغ ويُسطَّر في last_save_error.
        """
        tmp = self.config_path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=4)
                f.flush()
                os.fsync(f.fileno())
            self._rotate_backup()
            os.replace(tmp, self.config_path)
            self.last_save_error = None
            return True
        except (OSError, TypeError, ValueError) as e:
            # TypeError/ValueError: قيمة لا تُكتب JSON (set…) — كانت تفلت فيبلعها المستدعي
            # بـ try/pass فتفشل كل الحفظات التالية بصمت.
            from utils import errors
            self.last_save_error = str(e)
            errors.save_failed("الإعدادات", self.config_path, e)
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass
            return False

    def _rotate_backup(self, keep=3):
        """تدوير .bak1←.bak2←.bak3 ثم نسخة جديدة من الحالي"""
        for i in range(keep, 1, -1):
            src = "{}.bak{}".format(self.config_path, i - 1)
            dst = "{}.bak{}".format(self.config_path, i)
            if os.path.exists(src):
                os.replace(src, dst)
        if os.path.exists(self.config_path):
            shutil.copy2(self.config_path, self.config_path + ".bak1")

    def get(self, key: str, default=None):
        """الحصول على قيمة إعداد"""
        return self.data.get(key, self.DEFAULT_CONFIG.get(key, default))

    def set(self, key: str, value):
        """تعيين قيمة إعداد"""
        self.data[key] = value

    def add_recent_file(self, file_path: str):
        """إضافة ملف للقائمة الحديثة"""
        recent = self.data.get("recent_files", [])
        if file_path in recent:
            recent.remove(file_path)
        recent.insert(0, file_path)
        self.data["recent_files"] = recent[:self.data.get("max_recent", 10)]
        self.save()
