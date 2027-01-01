#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
نظام القاموس المخصص — Custom Glossary System
يضمن ترجمة ثابتة للمصطلحات المحددة بعد كل ترجمة.
"""

import re
import json
from typing import Dict, Optional

GLOSSARY_FILE = "glossary.json"

from translation_engine.glossary_defaults import (  # noqa: E402 — إعادة تصدير للتوافق
    _LEGACY_DEFAULT_REVISIONS, DEFAULT_TERMS,
)

#: يُستعمل في حاجز الخلط: القاموس إنجليزي→عربي، فلا يُطبَّق على ناتج بلا عربية.
_ARABIC_RE = re.compile(r"[\u0600-\u06FF]")
_LATIN_RE = re.compile(r"[A-Za-z]")

#: نسخة القاموس الافتراضي — تُرفع مع كل توسيع كي يُدمج عند المستخدمين.
DEFAULTS_VERSION = 4



class Glossary:
    """
    نظام القاموس: يحفظ مصطلحات مخصصة ويطبقها على النصوص المترجمة.
    يدعم المطابقة كلمة بكلمة مع مراعاة حدود الكلمات.
    """

    def __init__(self, glossary_path: str = ""):
        self.terms: Dict[str, str] = {}
        self.enabled: bool = True
        self.last_error: str = ""              # آخر فشل حفظ/استيراد/تصدير (للواجهة)
        if not glossary_path:
            # كان مساراً نسبياً (مجلد العمل = مجلد البرنامج) ⇒ الآن مجلد بيانات المستخدم
            from utils.app_paths import user_file
            glossary_path = user_file(GLOSSARY_FILE)
        self._path = glossary_path
        self._pattern: Optional[re.Pattern] = None
        self._lookup: Dict[str, str] = {}      # casefold ← الترجمة (سرعة)
        self._term_pairs: Dict[str, tuple] = {}  # casefold ← (الأصل, الترجمة)
        self._all_keys_have_latin: bool = True
        self.removed: set = set()              # مصطلحات افتراضية حذفها المستخدم
        self.defaults_version: int = 0
        self.load()

    # ── دمج مصطلحات الإصدار الجديد ─────────────────────────────────

    def merge_defaults(self, save: bool = True) -> int:
        """يضيف المصطلحات الافتراضية **الناقصة** ويرقّي القيم الافتراضية القديمة غير المعدّلة.

        لولاها: توسيع القاموس أو تصحيح أخطائه في إصدار جديد لا يصل لمن عنده `glossary.json`
        (تحميله يقرأ الملف فقط) — فيبقى المستخدم على القاموس القديم للأبد.
        والقواعد صريحة:
          • لا يُستبدل أي مصطلح عدّله المستخدم (تُحدَّث القيمة فقط إذا طابقت النسخة الافتراضية القديمة).
          • لا يُعاد مصطلح حذفه المستخدم صراحةً (`removed`).
        """
        if self.defaults_version >= DEFAULTS_VERSION:
            return 0
        changed = 0
        key_by_low = {k.casefold(): k for k in self.terms}
        skip = {str(x).casefold() for x in self.removed}
        for source, target in DEFAULT_TERMS.items():
            low = source.casefold()
            if low in skip:
                continue
            existing_key = key_by_low.get(low)
            if existing_key is None:
                self.terms[source] = target
                key_by_low[low] = source
                changed += 1
            else:
                legacy_vals = _LEGACY_DEFAULT_REVISIONS.get(low)
                if legacy_vals and self.terms.get(existing_key) in legacy_vals and self.terms.get(existing_key) != target:
                    self.terms[existing_key] = target
                    changed += 1
        if changed or self.defaults_version != DEFAULTS_VERSION:
            self.defaults_version = DEFAULTS_VERSION
            self._rebuild_pattern()
            if save:
                self.save()
        return changed

    # ── تحميل وحفظ ─────────────────────────────────────────────────

    @property
    def file_path(self) -> str:
        """المسار الفعلي لملف القاموس المستخدم على القرص."""
        return self._path

    def reload(self) -> int:
        """إعادة قراءة القاموس من القرص (بعد تعديل الملف خارجياً)."""
        self.last_error = ""
        self.load()
        return len(self.terms)

    def load(self):
        """تحميل القاموس من الملف، مع دمج مصطلحات الإصدار الأحدث الناقصة.

        ملف تالف لا يُعامَل كأنه غير موجود (كان: يُستبدل بالافتراضي بصمت فتضيع مصطلحات
        المستخدم): تُحفظ نسخة منه، وتُستعاد ‎.bak‎ إن سلمت، ويُبلَّغ المستخدم.
        """
        from utils import errors
        from utils.json_store import read_json
        data, problem, writable = read_json(self._path, dict, "القاموس")
        self._no_write = "" if writable else problem
        if problem:
            errors.problem(problem)
        if data is not None:
            try:
                self.terms   = {str(k): str(v) for k, v in dict(data.get("terms") or {}).items()}
                self.enabled = data.get("enabled", True)
                self.removed = {str(x) for x in (data.get("removed") or [])}
                self.defaults_version = int(data.get("defaults_version") or 0)
                self._rebuild_pattern()
                if not self.merge_defaults() and problem:
                    self.save()                # أعد كتابة الملف الأصلي من النسخة المستعادة
                return
            except Exception:                  # بنية غريبة داخل JSON سليم
                errors.swallowed("glossary fields")
        # أول تشغيل (أو ملف تالف بلا نسخة سليمة) → القاموس الافتراضي
        self.terms = dict(DEFAULT_TERMS)
        self.enabled = True
        self.removed = set()
        self.defaults_version = DEFAULTS_VERSION
        self._rebuild_pattern()
        if writable:
            self.save()

    def save(self) -> bool:
        """حفظ القاموس (ذرّي + ‎.bak‎). الفشل يُبلَّغ للمستخدم ويُرجع False."""
        from utils.json_store import write_json
        if getattr(self, "_no_write", ""):
            from utils import errors
            self.last_error = errors.save_failed(
                "القاموس", self._path, PermissionError("تعذّرت قراءة الملف عند التشغيل فلن يُكتب فوقه"))
            return False
        try:
            write_json(self._path,
                       {"enabled": self.enabled,
                        "defaults_version": self.defaults_version,
                        "removed": sorted(self.removed),
                        "terms": self.terms}, expect=dict)
            return True
        except Exception as exc:
            from utils import errors
            self.last_error = errors.save_failed("القاموس", self._path, exc)
            return False

    # ── بناء الـ pattern ────────────────────────────────────────────

    def _rebuild_pattern(self):
        """إعادة بناء الـ regex بعد كل تعديل على المصطلحات"""
        terms_snapshot = dict(self.terms)
        lookup = {k.casefold(): v for k, v in terms_snapshot.items()}
        pairs = {k.casefold(): (k, v) for k, v in terms_snapshot.items()}
        if not terms_snapshot:
            self._lookup = {}
            self._term_pairs = {}
            self._pattern = None
            self._all_keys_have_latin = True
            return
        self._all_keys_have_latin = all(bool(_LATIN_RE.search(k)) for k in terms_snapshot)
        # ترتيب تنازلي حسب الطول لأولوية المصطلحات الأطول
        sorted_terms = sorted(terms_snapshot.keys(), key=len, reverse=True)
        escaped      = [re.escape(t) for t in sorted_terms]
        # حدود كلمات بـ lookaround لا بـ \b: المصطلحات التي تنتهي بعلامة مثل
        # «Are you sure?» كانت لا تُطابق إطلاقاً لأن \b لا يتحقق بعد «؟»/«?».
        pattern      = r'(?<!\w)(' + '|'.join(escaped) + r')(?!\w)'
        try:
            pat = re.compile(pattern, re.IGNORECASE)
        except re.error:
            pat = None
        self._lookup, self._term_pairs, self._pattern = lookup, pairs, pat

    def matched_terms(self, texts, limit: int = 40, *, target_lang: str = "ar"):
        """يُعيد مصطلحات القاموس الموجودة خارج الأكواد في نص أو مجموعة نصوص، بلا تكرار."""
        if not self.enabled or limit <= 0:
            return []
        pattern = self._pattern
        if pattern is None:
            return []
        pairs = dict(self._term_pairs) if self._term_pairs else {
            k.casefold(): (k, v) for k, v in list(self.terms.items())
        }
        if not pairs:
            return []
        seq = [texts] if isinstance(texts, str) else (texts or ())
        lang = (target_lang or "").strip().lower()
        allow_arabic_targets = (not lang) or lang.startswith("ar")
        out = []
        seen = set()
        for text in seq:
            if not text or not isinstance(text, str):
                continue
            masked, _codes = self._mask_codes(text)
            for m in pattern.finditer(masked):
                k = m.group(1).casefold()
                if k in seen:
                    continue
                pair = pairs.get(k)
                if pair is None:
                    continue
                src, tgt = pair
                tgt_clean = str(tgt or "").strip()
                if not tgt_clean:
                    continue
                if not allow_arabic_targets and _ARABIC_RE.search(tgt_clean):
                    continue
                seen.add(k)
                out.append((src, tgt_clean))
                if len(out) >= limit:
                    return out
        return out

    # ── التطبيق على النصوص ─────────────────────────────────────────

    # أكواد اللعبة التي يجب ألّا يمسّها القاموس.
    # بدون هذا الحجب كان القاموس يبدّل المصطلحات داخل الوسوم والمتغيرات:
    #   <Save/> → <حفظ/>     [Map] → [الخريطة]     {Player} → {اللاعب}
    # وهو ما يتلف ملفات الألعاب.
    _CODE_RE = re.compile(
        r'<[^<>\n]{0,120}/?>'                       # HTML / Unity / UE tags
        r'|\{[^{}\n]{0,80}\}'                       # {0} {name} {value}
        r'|%[A-Za-z0-9_]+%'                         # %name%
        r'|%[-+]?\d*\.?\d*[sdifgex%]'               # printf %s %d %1$s
        r'|\$\{[^}\n]{0,80}\}'                      # ${var}
        r'|\$[A-Za-z_]\w{0,40}'                     # $var
        r'|\[[A-Za-z_]\w*(?:\s*=\s*[^\]]{0,40})?\]'  # [var] [key=value]
        r'|\[/[A-Za-z_]\w*\]'                       # [/var]
        r'|@[A-Za-z_]\w{0,40}'                      # @var
        r'|\\[ntrbfvae0\\\'"?]'                     # تسلسلات الهروب
        r'|\b0x[0-9a-fA-F]+\b'                      # أرقام سداسية
        # نصوص ليست لغة: استبدال مصطلح داخلها يُتلفها (save.dat ← حفظ.dat)
        r'|(?:https?|ftp)://[^\s<>"\'،؛]+'             # روابط
        r'|\bwww\.[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+[^\s<>"\'،؛]*'
        r'|[A-Za-z0-9._+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){1,4}'   # بريد
        r'|(?<![\w.])[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*\.[A-Za-z][A-Za-z0-9]{1,4}(?![\w.])'  # اسم ملف/نطاق
    )

    _CODE_HINT_CHARS = ("<", "{", "%", "$", "[", "@", "\\")
    #: تلميح سريع للروابط وأسماء الملفات (النقطة وحدها شائعة جداً فلا تكفي تلميحاً)
    _EXTRA_HINT_RE = re.compile(r'[A-Za-z0-9]\.[A-Za-z]|://')
    #: رمز الحجب: \x00 + محرف «استخدام خاص» + \x00. لا أرقام ولا حروف فيه، كي لا يطابقه
    #: مصطلح مثل «0» (كان الرمز \x000\x00 فيُستبدل الرقم ويضيع المتغيّر).
    _TOKEN_RE = re.compile('\x00([\ue000-\uf8ff\U000f0000-\U000ffffd])\x00')

    @staticmethod
    def _token(idx: int) -> str:
        cp = 0xE000 + idx if idx < 0x1900 else 0xF0000 + idx
        return "\x00" + chr(cp) + "\x00"

    @staticmethod
    def _token_index(ch: str) -> int:
        cp = ord(ch)
        return cp - 0xE000 if cp < 0xF0000 else cp - 0xF0000

    @classmethod
    def _mask_codes(cls, text):
        """يستبدل الأكواد برموز مؤقتة حتى لا يمسّها القاموس."""
        if not text or (
            not any(ch in text for ch in cls._CODE_HINT_CHARS)
            and "0x" not in text
            and not cls._EXTRA_HINT_RE.search(text)
        ):
            return text, []
        codes = []

        def repl(m):
            codes.append(m.group(0))
            return cls._token(len(codes) - 1)

        return cls._CODE_RE.sub(repl, text), codes

    @staticmethod
    def _unmask_codes(text, codes):
        """يعيد الأكواد إلى أماكنها."""
        if not codes:
            return text

        def repl(m):
            idx = Glossary._token_index(m.group(1))
            return codes[idx] if 0 <= idx < len(codes) else m.group(0)

        return Glossary._TOKEN_RE.sub(repl, text)

    def apply(self, translated: str, original: str = "") -> str:
        """
        طبّق القاموس على النص المترجم.
        يستبدل المصطلح الإنجليزي المتبقي في الترجمة بالمقابل العربي.

        يعمل على:
          - كلمات إنجليزية تركتها عملية الترجمة كما هي
          - مصطلحات ترجمها الـ AI بشكل مختلف عن القاموس

        لا يمسّ الأكواد البرمجية (وسوم/متغيرات/تسلسلات هروب) أبداً.
        """
        if not self.enabled or not translated or not self._pattern:
            return translated
        has_latin = bool(_LATIN_RE.search(translated))
        if getattr(self, "_all_keys_have_latin", False) and not has_latin:
            return translated
        # حاجز الخلط: لو كان الناتج إنجليزياً بالكامل (الترجمة لم تحدث فعلاً)،
        # فالاستبدال كلمة بكلمة يُنتج «محادثة to the التاجر» — أسوأ من تركه.
        # القاموس للأسطر المترجمة؛ والسطر الإنجليزي الكامل يعالجه «املأ من القاموس».
        if not _ARABIC_RE.search(translated) and has_latin:
            return translated

        def replace_match(m):
            original_term = m.group(1)
            # بحث مباشر في خريطة casefold — كان حلقة على كل المصطلحات لكل مطابقة
            # (363 مصطلحاً × كل مطابقة)، وهو مكلف في المشاريع الكبيرة.
            return self._lookup.get(original_term.casefold(), original_term)

        # حجب الأكواد البرمجية أثناء التطبيق ثم إعادتها
        masked, codes = self._mask_codes(translated)
        if codes and getattr(self, "_all_keys_have_latin", False) and not _LATIN_RE.search(masked):
            return translated
        result = self._pattern.sub(replace_match, masked)
        return self._unmask_codes(result, codes)

    # ── إدارة المصطلحات ─────────────────────────────────────────────

    def add(self, source: str, target: str) -> bool:
        """إضافة مصطلح جديد"""
        source = source.strip()
        target = target.strip()
        if not source or not target:
            return False
        self.terms[source] = target
        self.removed.discard(source)
        self._rebuild_pattern()
        self.save()
        return True

    def remove(self, source: str) -> bool:
        """حذف مصطلح"""
        if source in self.terms:
            del self.terms[source]
            # نتذكّر أن المستخدم حذفه كي لا يُعيده الدمج التلقائي في تحديث لاحق
            if source in DEFAULT_TERMS:
                self.removed.add(source)
            self._rebuild_pattern()
            self.save()
            return True
        return False

    def clear(self):
        """حذف كل المصطلحات"""
        self.terms.clear()
        self._lookup.clear()
        self._term_pairs.clear()
        self._pattern = None
        self.save()

    def reset_to_defaults(self):
        """إعادة تعيين إلى القاموس الافتراضي (يمسح سجل المحذوفات أيضاً)"""
        self.terms = dict(DEFAULT_TERMS)
        self.removed = set()
        self.defaults_version = DEFAULTS_VERSION
        self._rebuild_pattern()
        self.save()

    def import_from_json(self, path: str) -> int:
        """استيراد مصطلحات من ملف JSON"""
        self.last_error = ""
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
            terms = data.get("terms", data) if isinstance(data, dict) else {}
            count = 0
            for src, tgt in terms.items():
                if isinstance(src, str) and isinstance(tgt, str):
                    self.terms[src] = tgt
                    count += 1
            self._rebuild_pattern()
            self.save()
            return count
        except Exception as exc:
            self.last_error = "تعذّرت قراءة الملف — {}".format(exc)
            from utils import errors
            errors.swallowed("import_from_json")
            return 0

    def export_to_json(self, path: str) -> bool:
        """تصدير المصطلحات إلى ملف JSON. يُرجع False ويضع last_error عند الفشل."""
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"terms": self.terms}, f, ensure_ascii=False, indent=2)
            return True
        except Exception as exc:
            from utils import errors
            self.last_error = errors._reason(exc)
            errors.swallowed("export_to_json")
            return False

    def import_from_txt(self, path: str, separator: str = "=") -> int:
        """
        استيراد من ملف نصي بصيغة:
            English = عربي
        أو:
            English\tعربي
        """
        count = 0
        self.last_error = ""
        try:
            # ملفات Excel «نص يونيكود» UTF-16، وكثير من ملفات ويندوز cp1256 — لا utf-8 فقط
            from file_handlers.tree_syntax import decode_text
            with open(path, "rb") as f:
                text = decode_text(f.read(), "txt")[0]
            for line in text.splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                # جرب = أولاً، ثم tab
                if separator in line:
                    parts = line.split(separator, 1)
                elif "\t" in line:
                    parts = line.split("\t", 1)
                else:
                    continue
                if len(parts) == 2:
                    src = parts[0].strip()
                    tgt = parts[1].strip()
                    if src and tgt:
                        self.terms[src] = tgt
                        count += 1
            self._rebuild_pattern()
            self.save()
        except Exception as exc:
            self.last_error = "تعذّرت قراءة الملف — {}".format(exc)
            from utils import errors
            errors.swallowed("import_from_txt")
        return count

    def export_to_txt(self, path: str, separator: str = " = ") -> bool:
        """تصدير إلى ملف نصي. يُرجع False ويضع last_error عند الفشل."""
        try:
            with open(path, "w", encoding="utf-8") as f:
                for src, tgt in sorted(self.terms.items()):
                    f.write(f"{src}{separator}{tgt}\n")
            return True
        except Exception as exc:
            from utils import errors
            self.last_error = errors._reason(exc)
            errors.swallowed("export_to_txt")
            return False

    def get_all(self) -> Dict[str, str]:
        return dict(self.terms)

    def __len__(self):
        return len(self.terms)

    def __contains__(self, item):
        return item in self.terms


# ── نسخة مشتركة ────────────────────────────────────────────────────

_instance: Optional[Glossary] = None


def get_glossary(path: str = "") -> Glossary:
    """الحصول على نسخة مشتركة من القاموس"""
    global _instance
    if _instance is None:
        _instance = Glossary(path)
    return _instance
