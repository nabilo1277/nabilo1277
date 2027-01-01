#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
نظام حماية النصوص المتقدم - حماية شاملة للأكواد والمتغيرات والمسافات
"""

import re
import os
import threading


class TextProtector:
    """
    نظام حماية متقدم يحمي:
    - متغيرات الألعاب {0}, {player}, %name%, $var
    - أكواد HTML/Rich Text <color=red>, <b>, </b>
    - أوامر برمجية \\n, \\t, \\uXXXX
    - ثوابت برمجية CONSTANT_NAME
    - أكواد Unity/Unreal/RPGMaker
    - URLs ومسارات الملفات
    - المسافات البادئة والتابعة
    - علامات الترقيم الحساسة
    - كلمات مخصصة من المستخدم
    """

    CUSTOM_FILE = "custom_protection.json"

    def __init__(self):
        self._placeholders = {}
        self._placeholder_positions = {}   # placeholder → موضعه في النص المحمي النهائي
        self._repair_count = 0             # عدد الرموز التي أُعيد زرعها بعد أن حذفها النموذج
        self._counter = 0
        self._prefix = "__"
        self._suffix = "__"

        self.custom_words    = []
        self.custom_patterns = []
        self.last_error      = ""          # آخر فشل استيراد/تصدير (للواجهة)
        self._load_custom()
        self.protection_patterns = self._build_patterns()

        self.skip_patterns = [
            r'^\s*(?:if|else|elif|for|while|def|class|return|import|from|try|except|switch|case)\b',
            r'^\s*[\{\}\[\]\s]*$',
            r'^\s*(?://|/\*|\*|#!|--|;)',
            r'^\s*$',
        ]

    # ============================================================
    #  بناء الأنماط
    # ============================================================

    def _build_patterns(self):
        patterns = []

        # {{template}} أولاً، قبل أنماط المستخدم: نمط {name} المخصّص كان يحمي
        # الداخل فقط فيبقى قوس خارجي مكشوف للمترجم.
        patterns.append((r'\{\{[^{}\n]{0,60}\}\}', 'TEMPLATE_VAR', 0))

        # --- كلمات المستخدم ---
        for word in self.custom_words:
            if word.strip():
                patterns.append((re.escape(word.strip()), "CUSTOM_WORD", 0))

        # --- أنماط المستخدم ---
        for pat_info in self.custom_patterns:
            pat   = pat_info.get("pattern", "")
            label = pat_info.get("label", "CUSTOM")
            if pat.strip():
                patterns.append((pat.strip(), label, 0))

        builtin = [

            # ====================================================
            # 0. علامات الترقيم + مسافة + Tag (وحدة واحدة)
            #    مثال: "; <br>" أو ". <br>" لا تُكسر
            # ====================================================
            # علامة ترقيم + مسافة(ات) + HTML tag
            # الوسم لا يبدأ بمسافة/رقم/= ولا ينتهي بمسافة: «HP < 50 and MP > 10» مقارنة لا وسم
            (r'[;,\.!\?]\s+<(?:\d[\w./\-]{0,20}|(?![\s\d=])[^<>]{0,29}(?<!\s))>', 'PUNCT_SPACE_TAG', 0),
            # مسافة + HTML tag (بدون علامة ترقيم)
            (r'\s+<br\s*/?>',                       'SPACE_BR',           re.IGNORECASE),
            (r'\s+<hr\s*/?>',                       'SPACE_HR',           re.IGNORECASE),
            (r'\s+<p\s*/?>',                        'SPACE_P',            re.IGNORECASE),
            # علامة ترقيم + مسافة + متغير لعبة
            (r'[;,.!?]\s+\{[^\n]{0,60}\}',        'PUNCT_SPACE_VAR',    0),
            (r'[;,.!?]\s+%[A-Za-z0-9_]+%',           'PUNCT_SPACE_PVAR',   0),

            # ====================================================
            # 1. أكواد البرمجة - Code Blocks
            # ====================================================
            (r'```[\s\S]*?```',                     'CODE_BLOCK',         0),
            (r'`[^`\n]+`',                          'INLINE_CODE',        0),

            # ====================================================
            # 2. HTML / Rich Text Tags
            # ====================================================
            (r'<(script|style|code|pre)[^>]*>[\s\S]*?</\1>', 'HTML_BLOCK', re.IGNORECASE),
            # Unity Rich Text
            (r'<color\s*=\s*[^>]+>',               'UNITY_COLOR_OPEN',   re.IGNORECASE),
            (r'<size\s*=\s*[^>]+>',                'UNITY_SIZE_OPEN',    re.IGNORECASE),
            (r'<material\s*=\s*[^>]+>',            'UNITY_MAT_OPEN',     re.IGNORECASE),
            (r'<quad\s*[^>]*>',                    'UNITY_QUAD',         re.IGNORECASE),
            (r'</?(?:b|i|u|s|sup|sub|color|size|material|sprite|alpha|mark|mspace|width|pos|voffset|indent|line-height|line-indent|link|lowercase|uppercase|smallcaps|cspace|font|noparse|nobr)(?:\s*=\s*[^>]*)?>',
                                                   'UNITY_RICH',         re.IGNORECASE),
            # Unreal Engine tags
            (r'<[A-Za-z][A-Za-z0-9_\.]*(?:\s+[^>]*)?>',   'UE_TAG_OPEN',  0),
            (r'</[A-Za-z][A-Za-z0-9_\.]*>',               'UE_TAG_CLOSE', 0),
            # وسم إغلاق مختصر: </> في Unreal RichText، و <> في No Man's Sky (<IMG>SLASH<>)
            (r'</?>',                                       'SHORT_CLOSE_TAG', 0),
            # HTML عام
            (r'<(?:\d[\w./\-]{0,20}|(?![\s\d=])[^<>]{0,99}(?<!\s))>', 'HTML_TAG', 0),

            # ====================================================
            # 3. متغيرات الألعاب - Game Variables
            # ====================================================
            # {{template}} — قبل {var}: وإلا حُمي الداخل فقط وبقي قوس خارجي مكشوف
            (r'\{\{[^{}\n]{0,60}\}\}',             'TEMPLATE_VAR',       0),
            # {0}, {1:0}, {player_name}, {VALUE}
            (r'\{[^{}\n]{0,60}\}',                 'GAME_VAR_BRACE',     0),
            # %name%, %0%
            (r'%[A-Za-z0-9_]+%',                   'GAME_VAR_PERCENT',   0),
            # %s %d %f etc
            (r'%(?:\d+\$)?[-+0#]*\d*(?:\.\d+)?[sdifxXoOeEgGaAcCpPnNqQ%]',
                                                   'PRINTF_FMT',         0),
            # %1 %2 (Qt / Source) — رقم بعد % بلا حرف صيغة
            (r'(?<![\w%])%\d{1,2}(?![\w%])',        'ARG_NUM',            0),
            # ~n~ ~r~ ~INPUT_CONTEXT~ (RAGE / GTA)
            (r'~[A-Za-z_][A-Za-z0-9_]{0,30}~',      'TILDE_CODE',         0),
            # $var, ${var}, $(var)
            (r'\$\{[^}\n]{0,60}\}',                'VAR_DOLLAR_BRACE',   0),
            (r'\$\([^)\n]{0,60}\)',                'VAR_DOLLAR_PAREN',   0),
            (r'\$[A-Za-z_]\w*',                    'VAR_DOLLAR',         0),
            # #var, #{var} (Ruby/ERB)
            (r'#\{[^}\n]{0,60}\}',                 'RUBY_VAR',           0),
            # [var], [/var], [var=value]
            (r'\[/[A-Za-z_]\w*(?:\s*=\s*[^\]]{0,40})?\]',  'BRACKET_CLOSE', 0),
            (r'\[[A-Za-z_]\w*(?:\s*=\s*[^\]]{0,40})?\]',   'BRACKET_VAR',  0),
            # @variable
            (r'@[A-Za-z_]\w*',                     'AT_VAR',             0),

            # ====================================================
            # 4. أوامر الهروب - Escape Sequences
            # ====================================================
            (r'\\u[0-9a-fA-F]{4}',                 'UNICODE_ESC',        0),
            (r'\\U[0-9a-fA-F]{8}',                 'UNICODE_ESC_LONG',   0),
            (r'\\x[0-9a-fA-F]{2}',                 'HEX_ESC',            0),
            (r'\\[nrtbfvae0\\\'\"?]',              'ESCAPE_CHAR',        0),
            (r'\\[0-7]{1,3}',                      'OCTAL_ESC',          0),

            # ====================================================
            # 5. محركات الألعاب - Game Engines
            # ====================================================
            # RPG Maker: \V[n], \N[n], \C[n], \I[n], \S[n]
            (r'\\[VNCISEGvnciseg]\[\d+\]',         'RPG_MAKER_VAR',      0),
            # RPG Maker special: \! \. \| \> \< \^
            (r'\\[!.|><\^]',                       'RPG_MAKER_CMD',      0),
            # Unreal %VARIABLE%
            (r'%[A-Z][A-Z0-9_]+%',                 'UE_VAR',             0),
            # Ren'Py [variable]
            (r'\[(?![\d\s])[^\]\n]{1,40}\]',       'RENPY_VAR',          0),
            # Ink/Twine {-> knot}, {variable}
            (r'\{->\s*\w+\}',                      'INK_DIVERT',         0),
            # Minecraft formatting codes (§a, §l, §r...)
            (r'§[0-9a-fklmnorA-FKLMNOR]',          'MINECRAFT_FMT',      0),

            # ====================================================
            # 6. الثوابت البرمجية - Constants
            # ====================================================
            # UPPER_SNAKE_CASE
            (r'\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+){1,}\b', 'CONSTANT',       0),
            # camelCase وPascalCase (كلمات تقنية)
            (r'\b[a-z][a-zA-Z0-9]{2,}(?:[A-Z][a-zA-Z0-9]+){1,}\b', 'CAMEL_CASE', 0),
            (r'\b[A-Z][a-z]+(?:[A-Z][a-z0-9]+){2,}\b', 'PASCAL_CASE',   0),

            # ====================================================
            # 7. الأرقام والوحدات - Numbers & Units
            # ====================================================
            (r'\b0x[0-9a-fA-F]+\b',                'HEX_NUM',            0),
            (r'\b0b[01]+\b',                       'BIN_NUM',            0),
            (r'\b0o[0-7]+\b',                      'OCT_NUM',            0),
            (r'\b\d+\.\d+[fFdD]?\b',               'FLOAT_NUM',          0),
            (r'\b\d+(?:\.\d+)?(?:px|pt|em|rem|vw|vh|dp|sp|cm|mm|in|fps|ms|kb|mb|gb|tb|hz|khz|mhz|hp|mp|atk|def|exp|lv|lvl|xp)\b',
                                                   'NUM_UNIT',           re.IGNORECASE),

            # ====================================================
            # 8. الألوان - Colors
            # ====================================================
            (r'#[0-9a-fA-F]{8}\b',                 'COLOR_HEX_ALPHA',    0),
            (r'#[0-9a-fA-F]{6}\b',                 'COLOR_HEX',          0),
            (r'#[0-9a-fA-F]{3}\b',                 'COLOR_HEX_SHORT',    0),
            (r'\brgba?\s*\([^)]{3,40}\)',           'COLOR_RGB',          re.IGNORECASE),

            # ====================================================
            # 9. URLs والمسارات - URLs & Paths
            # ====================================================
            (r'https?://[^\s<>"\']{5,}',           'URL',                0),
            (r'ftp://[^\s<>"\']{5,}',              'URL_FTP',            0),
            (r'(?:[A-Za-z]:)?(?:[/\\][\w\-. ]+)+\.(?:json|xml|txt|csv|png|jpg|mp3|ogg|wav|pak|uasset|umap|lua|py|js|cs)\b',
                                                   'FILE_PATH',          re.IGNORECASE),

            # ====================================================
            # 10. المسافات والتنسيق - Spacing & Formatting
            # ====================================================
            # مسافات بادئة (4+ مسافات أو tab)
            (r'(?m)^(\t+)',                        'LEADING_TAB',        re.MULTILINE),
            (r'(?m)^([ ]{2,})',                    'LEADING_SPACES',     re.MULTILINE),
            # مسافات متعددة في المنتصف (للمحاذاة)
            (r'(?<!\s)([ ]{3,})(?!\s)',            'INLINE_SPACES',      0),
            # سطور جديدة متعددة
            (r'\n{2,}',                            'MULTI_NEWLINE',      0),
        ]

        patterns.extend(builtin)
        return patterns

    # ============================================================
    #  إدارة الكلمات المخصصة
    # ============================================================

    def add_custom_word(self, word):
        word = word.strip()
        if word and word not in self.custom_words:
            self.custom_words.append(word)
            self.protection_patterns = self._build_patterns()
            self._save_custom()
            return True
        return False

    def remove_custom_word(self, word):
        word = word.strip()
        if word in self.custom_words:
            self.custom_words.remove(word)
            self.protection_patterns = self._build_patterns()
            self._save_custom()
            return True
        return False

    def add_custom_pattern(self, pattern, label="CUSTOM"):
        pattern = pattern.strip()
        if not pattern:
            return False
        try:
            re.compile(pattern)
        except re.error:
            return False
        existing = [p["pattern"] for p in self.custom_patterns]
        if pattern not in existing:
            self.custom_patterns.append({"pattern": pattern, "label": label})
            self.protection_patterns = self._build_patterns()
            self._save_custom()
            return True
        return False

    def remove_custom_pattern(self, pattern):
        pattern = pattern.strip()
        self.custom_patterns = [p for p in self.custom_patterns if p["pattern"] != pattern]
        self.protection_patterns = self._build_patterns()
        self._save_custom()

    def get_custom_words(self):
        return list(self.custom_words)

    def get_custom_patterns(self):
        return list(self.custom_patterns)

    def clear_custom(self):
        self.custom_words.clear()
        self.custom_patterns.clear()
        self.protection_patterns = self._build_patterns()
        self._save_custom()

    def import_words_from_file(self, file_path):
        """كلمة في كل سطر. أي ترميز شائع (UTF-8/16، cp1256…). حفظ واحد في النهاية."""
        count = 0
        self.last_error = ""
        try:
            from file_handlers.tree_syntax import decode_text
            with open(file_path, "rb") as f:
                text = decode_text(f.read(), "txt")[0]
        except Exception as exc:
            from utils import errors
            self.last_error = errors._reason(exc)
            errors.swallowed("import_words_from_file")
            return 0
        for line in text.splitlines():
            word = line.strip()
            if word and not word.startswith("#") and word not in self.custom_words:
                self.custom_words.append(word)
                count += 1
        if count:
            self.protection_patterns = self._build_patterns()
            self._save_custom()
        return count

    def export_words_to_file(self, file_path):
        try:
            with open(file_path, "w", encoding="utf-8") as f:
                f.write("# Protected Words\n# Add one word per line\n\n")
                for word in self.custom_words:
                    f.write(word + "\n")
                f.write("\n# Protected Patterns (regex)\n")
                for pat in self.custom_patterns:
                    f.write("# REGEX: {} ({})\n".format(pat["pattern"], pat["label"]))
            return True
        except Exception as exc:
            from utils import errors
            self.last_error = errors._reason(exc)
            errors.swallowed("export_words_to_file")
            return False

    # ============================================================
    #  حفظ / تحميل
    # ============================================================

    def _get_custom_path(self):
        """مكان «ما لا يُترجم» (custom_protection.json).

        نسخة exe (onefile): بجانب البرنامج — مجلد البرنامج المؤقت يُحذف عند الإغلاق فكانت
        الكلمات المضافة تضيع. للاختبارات: متغير البيئة GTP_PROTECTION_FILE.
        """
        env = os.environ.get("GTP_PROTECTION_FILE")
        if env:
            return env
        # مجلد بيانات المستخدم؛ أول مرة يُنسخ إليه ملف النسخة السابقة أو الافتراضي المرفق
        from utils.app_paths import user_file
        return user_file(self.CUSTOM_FILE)

    def _bundled_path(self):
        """النسخة المرفقة داخل exe (القواعد الافتراضية) — تُقرأ عند أول تشغيل فقط."""
        import sys
        base = getattr(sys, "_MEIPASS", None)
        return os.path.join(base, self.CUSTOM_FILE) if base else ""

    def _save_custom(self) -> bool:
        """حفظ ذرّي + ‎.bak‎. الفشل يُبلَّغ للمستخدم (كان: يُبلع بصمت)."""
        from utils.json_store import write_json
        data = {"words": self.custom_words, "patterns": self.custom_patterns}
        path = ""
        if getattr(self, "_no_write", ""):
            from utils import errors
            errors.save_failed("«ما لا يُترجم»", "", PermissionError("تعذّرت قراءة الملف عند التشغيل فلن يُكتب فوقه"))
            return False
        try:
            path = self._get_custom_path()
            write_json(path, data, expect=dict)
            return True
        except Exception as exc:
            from utils import errors
            errors.save_failed("«ما لا يُترجم»", path, exc)
            return False

    def _load_custom(self):
        """ملف تالف ⇒ نسخة منه + استعادة ‎.bak‎ + إشعار (كان: قائمة فارغة يكتب فوقها أول حفظ)."""
        from utils import errors
        from utils.json_store import read_json
        self.custom_words, self.custom_patterns = [], []
        try:
            path = self._get_custom_path()
            if not os.path.exists(path) and not os.environ.get("GTP_PROTECTION_FILE"):
                bundled = self._bundled_path()
                if bundled and os.path.exists(bundled):
                    path = bundled
        except Exception:
            errors.swallowed("protection path")
            return
        data, problem, writable = read_json(path, dict, "«ما لا يُترجم»")
        self._no_write = "" if writable else problem
        if problem:
            errors.problem(problem)
        if data is None:
            if problem and writable:
                self._save_custom()         # تالف بلا نسخة سليمة: ابدأ نظيفاً (التالف محفوظ جانباً)
            return
        words = data.get("words", [])
        pats = data.get("patterns", [])
        self.custom_words = [w for w in words if isinstance(w, str)] if isinstance(words, list) else []
        self.custom_patterns = ([p for p in pats if isinstance(p, dict) and p.get("pattern")]
                                if isinstance(pats, list) else [])
        if problem:
            self._save_custom()             # أعد كتابة الملف الأصلي من النسخة المستعادة

    # ============================================================
    #  الحماية الأساسية
    # ============================================================

    def protect(self, text):
        """حماية كل العناصر البرمجية"""
        if not text or not text.strip():
            return text

        self._placeholders.clear()
        self._placeholder_positions.clear()
        self._counter  = 0
        protected      = text

        for pattern, label, flags in self.protection_patterns:
            try:
                compiled = re.compile(pattern, flags) if flags else re.compile(pattern)
                matches  = list(compiled.finditer(protected))
                for match in reversed(matches):
                    original = match.group(0)
                    if not original:
                        continue
                    # لا نحمي ما تم تحويله مسبقاً
                    if "__" in original and re.search(r'__\d+__', original):
                        continue
                    placeholder = self._make_placeholder(label)
                    self._placeholders[placeholder] = original
                    s, e = match.start(), match.end()
                    protected = protected[:s] + placeholder + protected[e:]
            except re.error:
                continue

        # تسجيل المواضع النهائية لكل رمز — تُستخدم لاحقاً لإعادة زرع
        # أي رمز يحذفه النموذج كلياً. تُحسب بعد اكتمال الاستبدال لأن
        # المواضع أثناء الحلقة تصبح قديمة مع كل تعديل على النص.
        for ph in self._placeholders:
            i = protected.find(ph)
            if i >= 0:
                self._placeholder_positions[ph] = i

        return protected

    def unprotect(self, text, *, state=None, positions=None, source=None):
        """
        استعادة العناصر المحمية - يتعامل مع تشوهات Google Translate.

        المعاملات الاختيارية تجعل الدالة آمنة ضد التداخل (re-entrant):
          state     — لقطة من ‎_placeholders‎ لحظة الحماية. بدونه تُقرأ الحالة
                      المشتركة على الكائن، فيتلف النص إذا تُرجم مقطعان معاً.
          positions — مواضع الرموز داخل النص المحمي (من ‎_placeholder_positions‎).
          source    — النص المحمي نفسه، ويُستخدم مرجعاً لطول النص.

        إذا وفّر المستدعي ‎positions‎ و ‎source‎ فإن أي رمز حذفه النموذج
        كلياً يُعاد زرعه في موضعه النسبي بدل أن يضيع بصمت. هذه هي الحالة
        التي كانت تُنتج «ناقص ['\\\\n']» في فحص الحفظ الآمن.
        """
        ph_map = self._placeholders if state is None else state
        if not text or not ph_map:
            return text

        restored  = text
        recovered = set()

        for placeholder, original in reversed(list(ph_map.items())):
            # الـ placeholder الحالي: __N__
            inner = placeholder.strip("_")  # "__5__" → "5"

            if placeholder in restored:
                restored = restored.replace(placeholder, original)
                recovered.add(placeholder)
                continue

            # Google Translate يشوّه الـ placeholder بأشكال مختلفة
            found = False
            variants = [
                # مع مسافات
                " {} ".format(placeholder),
                " {}".format(placeholder),
                "{} ".format(placeholder),
                # بأقواس مختلفة
                "[{}]".format(inner),
                "[ {} ]".format(inner),
                "({})" .format(inner),
                "( {} )".format(inner),
                # مسافات حول __
                "__ {} __".format(inner),
                "__{} __".format(inner),
                "__ {}__".format(inner),
                # الأقواس اليابانية القديمة
                "\u300c{}\u300d".format(inner),
                "\u300e{}\u300f".format(inner),
                # مع . أو , قبل أو بعد
                "{}.".format(placeholder),
                ",{}".format(placeholder),
            ]
            for v in variants:
                if v in restored:
                    restored = restored.replace(v, original)
                    found = True
                    break

            if found:
                recovered.add(placeholder)
                continue

            # regex مرن: أي فاصل حول الرقم
            import re as _re
            pat = r'(?:_+|[\[\(\u300c\u300e])\s*' + _re.escape(inner) + r'\s*(?:_+|[\]\)\u300d\u300f])'
            new_r = _re.sub(pat, lambda _m, _o=original: _o, restored)
            if new_r != restored:
                restored = new_r
                recovered.add(placeholder)

        # ── إعادة زرع الرموز التي حذفها النموذج كلياً ──────────────────
        lost = [ph for ph in ph_map if ph not in recovered]
        if lost and positions and source:
            src_len = max(1, len(source))
            out_len = len(restored)
            # ترتيب تنازلي حسب الموضع حتى لا تُزيح الإدراجاتُ المواضعَ التالية
            for ph in sorted(lost, key=lambda k: positions.get(k, 0), reverse=True):
                pos = positions.get(ph)
                if pos is None:
                    continue
                idx = min(len(restored), int(round((pos / src_len) * out_len)))
                restored = self._reinsert_at_word_gap(restored, idx, ph_map[ph], source, pos, len(ph))
                self._repair_count += 1

        return restored

    @staticmethod
    def _reinsert_at_word_gap(restored, idx, original, source, pos, ph_len):
        """يزرع رمزاً أسقطه النموذج عند أقرب فاصل بين كلمتين لا وسط كلمة.

        كان الزرع بالموضع النسبي الخام فيقع داخل الكلمة العربية: «لديك ع{0}ملات».
        الرمز الذي كان أول النص أو آخره يعود إلى الطرف نفسه، والمسافات حوله
        تتبع ما كان في الأصل.
        """
        before = source[pos - 1] if pos > 0 else ""
        after = source[pos + ph_len] if pos + ph_len < len(source) else ""
        at_start = not source[:pos].strip()
        at_end = not source[pos + ph_len:].strip()
        left_sp = bool(before) and before.isspace()
        right_sp = bool(after) and after.isspace()
        # «Hello {name}, welcome»: الفاصلة قد لا تبقى في الترجمة ⇒ لا تلصقه بالكلمة التالية
        if left_sp and after and not after.isspace() and not after.isalnum():
            right_sp = True
        if not restored.strip():
            return restored + original
        if at_start:
            body = restored.lstrip()
            lead = restored[: len(restored) - len(body)]
            return lead + original + (" " if right_sp else "") + body
        if at_end:
            body = restored.rstrip()
            return body + (" " if left_sp else "") + original + restored[len(body):]
        # أقرب فاصل (مسافة) إلى الموضع المقترح
        gaps = [i for i, ch in enumerate(restored) if ch.isspace() and 0 < i < len(restored) - 1]
        if not gaps:
            body = restored.rstrip()            # كلمة واحدة: ألحِقه بآخرها ولا تشقّها
            return body + (" " if left_sp else "") + original + restored[len(body):]
        g = min(gaps, key=lambda i: abs(i - idx))
        head, tail = restored[:g].rstrip(), restored[g:].lstrip()
        if not left_sp and not right_sp:
            left_sp, right_sp = False, True     # ملتصق في الأصل: ألصقه بالكلمة السابقة فقط
        return head + (" " if left_sp else "") + original + (" " if right_sp else "") + tail

    def fix_tag_punctuation(self, text, original=None):
        """
        إصلاح شامل للترقيم والمسافات المختلطة مع الـ tags:
        1. tag ثم علامة → علامة + مسافة + tag     "كلمة<br>," → "كلمة, <br>"
        2. علامة + tag بلا مسافة → أضف مسافة      "كلمة,<br>" → "كلمة, <br>"
        3. مسافة قبل علامة ترقيم → احذفها         "تلة ;" → "تلة;"
        4. مسافة زائدة بعد tag → احذفها           "<br> نص" → "<br>نص"
        """
        if not text:
            return text
        import re as _re

        result = text

        # الخطوة 1: tag ثم علامة مباشرة → علامة + مسافة + tag
        result = _re.sub(
            r'(</?[A-Za-z][^>]{0,30}>)([,،;؛])',
            lambda m: m.group(2) + ' ' + m.group(1),
            result
        )

        # الخطوة 2: علامة + tag بلا مسافة → أضف مسافة
        result = _re.sub(
            r'([,،;؛])(</?[A-Za-z][^>]{0,30}>)',
            lambda m: m.group(1) + ' ' + m.group(2),
            result
        )

        # الخطوة 3: مسافة قبل علامة ترقيم (خطأ شائع من المترجم)
        # "تلة ;" → "تلة;"   "نص ," → "نص,"
        result = _re.sub(r' +([;,،؛،])', r'\1', result)

        # الخطوة 4: مسافة زائدة بعد tag مباشرة
        # "<br> إنها" → "<br>إنها"
        # (نتجاوزها إذا كان الأصل نفسه يترك مسافة بعد الوسوم)
        if not (original and _re.search(r'>[ ]+\S', original)):
            result = _re.sub(r'(</?[A-Za-z][^>]{0,30}>) +', r'\1', result)

        # الخطوة 5: تنظيف مسافتين متتاليتين
        result = _re.sub(r'  +', ' ', result)

        return result

    def protect_spacing(self, original, translated):
        """
        حماية متقدمة للمسافات والتنسيق:
        - المسافات البادئة والتابعة
        - الـ tabs
        - السطور الجديدة في البداية والنهاية
        - علامات الترقيم في النهاية (! ? . ,)
        - حالة الحرف الأول
        """
        if not original or not translated:
            return translated

        result = translated

        # --- المسافات البادئة ---
        leading = re.match(r'^(\s+)', original)
        if leading:
            result = leading.group(1) + result.lstrip()
        elif result and result[0] == ' ' and (not original or original[0] != ' '):
            result = result.lstrip()

        # --- المسافات التابعة ---
        trailing = re.search(r'(\s+)$', original)
        if trailing:
            result = result.rstrip() + trailing.group(1)
        elif result and result[-1] == ' ' and (not original or original[-1] != ' '):
            result = result.rstrip()

        # --- الـ Tabs البادئة ---
        tab_match = re.match(r'^(\t+)', original)
        if tab_match:
            result = tab_match.group(1) + result.lstrip('\t')

        # --- السطر الجديد في البداية ---
        if original.startswith('\n') and not result.startswith('\n'):
            result = '\n' + result
        elif not original.startswith('\n') and result.startswith('\n'):
            result = result.lstrip('\n')

        # --- السطر الجديد في النهاية ---
        if original.endswith('\n') and not result.endswith('\n'):
            result = result + '\n'
        elif not original.endswith('\n') and result.endswith('\n'):
            result = result.rstrip('\n')

        # --- علامات الترقيم في النهاية ---
        # إذا الأصلي ينتهي بـ ! أو ؟ أو . نحافظ عليه
        orig_stripped = original.rstrip()
        res_stripped  = result.rstrip()
        if orig_stripped and res_stripped:
            orig_end = orig_stripped[-1]
            res_end  = res_stripped[-1]
            # إذا الأصلي ينتهي بعلامة والترجمة لا
            if orig_end in '!?.' and res_end not in '!?!.؟':
                trailing_ws = result[len(res_stripped):]
                result = res_stripped + orig_end + trailing_ws
            # إذا الترجمة أضافت علامة ترقيم عربية غير موجودة في الأصلي نحذفها
            if res_end in '؟،؛' and orig_end not in '?;,':
                trailing_ws = result[len(res_stripped):]
                result = res_stripped[:-1] + trailing_ws

        # --- حماية المسافات المتعددة في المنتصف ---
        # إذا الأصلي فيه مسافات متعددة للمحاذاة نحاول الحفاظ عليها
        orig_spaces = re.findall(r'  +', original)
        res_spaces  = re.findall(r'  +', result)
        if orig_spaces and not res_spaces:
            # المترجم حذف المسافات المتعددة، لا نتدخل
            pass

        return result

    def should_skip(self, text):
        """هل يجب تخطي هذا النص"""
        if not text or not text.strip():
            return True
        stripped = text.strip()
        for pattern in self.skip_patterns:
            if re.match(pattern, stripped):
                return True
        # نص تقني بحت (أقل من 30% أحرف)
        alpha = sum(1 for c in stripped if c.isalpha())
        if len(stripped) > 5 and alpha / len(stripped) < 0.25:
            return True
        return False

    # محارف تدل على وجود أكواد برمجية — تُستخدم كفحص سريع قبل مسح كل الأنماط
    _CODE_HINT_RE = re.compile(r'[<>{}\[\]%$@\\~]')

    def needs_protection(self, text) -> bool:
        """
        هل يحتوي النص على أكواد برمجية تستدعي الحماية قبل إرساله للمترجم؟

        فحص سريع بالمحارف أولاً، ثم مسح كل أنماط الحماية.

        ملاحظة: كان هذا الفحص يقتصر على أول 8 أنماط فقط، وهي الأنماط
        المخصصة (PLACEHOLDER_*). فكانت الوسوم مثل ‎<color=#FF0000>‎
        والأقواس المربعة مثل ‎[Map]‎ تُعدّ "نصاً عادياً" وتُرسل إلى
        المترجم بلا حماية، فيتلف الملف.
        """
        if not text or not text.strip():
            return False
        if not self._CODE_HINT_RE.search(text):
            return False
        for pat, _, flags in self.protection_patterns:
            try:
                if re.search(pat, text, flags):
                    return True
            except re.error:
                continue
        return False

    def get_protection_stats(self):
        stats = {}
        for ph in self._placeholders:
            stats["PROTECTED"] = stats.get("PROTECTED", 0) + 1
        return stats

    def _make_placeholder(self, label):
        self._counter += 1
        return "{}{}{}".format(self._prefix, self._counter, self._suffix)

    # ============================================================
    #  تشخيص - لمعرفة ما سيُحمى
    # ============================================================

    def preview_protection(self, text):
        """معاينة ما سيتم حمايته قبل الترجمة الفعلية"""
        results = []
        temp_counter = 0
        for pattern, label, flags in self.protection_patterns:
            try:
                compiled = re.compile(pattern, flags) if flags else re.compile(pattern)
                for m in compiled.finditer(text):
                    original = m.group(0)
                    if original.strip():
                        temp_counter += 1
                        results.append({
                            "index":   temp_counter,
                            "label":   label,
                            "text":    original,
                            "start":   m.start(),
                            "end":     m.end(),
                        })
            except re.error:
                continue
        # ترتيب بحسب الموقع
        results.sort(key=lambda x: x["start"])
        return results


class ProtectedTranslator:
    """مترجم محمي"""

    def __init__(self):
        self.protector = TextProtector()
        self._lock = threading.RLock()
        self.stats = {
            "total_protected": 0,
            "total_restored":  0,
            "total_skipped":   0,
            "total_repaired":  0,
            "protection_types": {},
        }
        # نصوص أصلية أسقط النموذج فيها متغيّراً فأُعيد زرعه: موضعه تخمين ⇒ السطر للمراجعة
        self._repaired_sources = set()
        self._tls = threading.local()

    #: الحالة التي تُعطى لسطر أُعيد زرع متغيّر فيه (🔶 = يحتاج مراجعة، لا يدخل ذاكرة الترجمة)
    REPAIRED_STATUS = "🔶 متغيّر"

    def was_repaired(self, source_text) -> bool:
        """هل أسقط النموذج متغيّراً من ترجمة هذا النص في هذه الجلسة؟"""
        with self._lock:
            return source_text in self._repaired_sources

    def forget_repaired(self, source_text) -> None:
        with self._lock:
            self._repaired_sources.discard(source_text)

    def translate_with_protection(self, text, translate_func):
        if not text or not text.strip():
            return text

        if self.protector.should_skip(text):
            with self._lock:
                self.stats["total_skipped"] += 1
            return text

        self._tls.repaired = False
        try:
            return self._translate_guarded(text, translate_func)
        finally:
            with self._lock:
                if getattr(self._tls, "repaired", False):
                    if len(self._repaired_sources) > 200000:
                        self._repaired_sources.clear()
                    self._repaired_sources.add(text)
                else:
                    self._repaired_sources.discard(text)   # ترجمة جديدة سليمة تمحو العلامة

    def _translate_guarded(self, text, translate_func):
        # ── الحفاظ على بنية الأسطر: كل سطر يُحمى ويُترجم مستقلاً ──
        # (\\n الحرفية أو سطر حقيقي). هذا يمنع المترجم من دمج الأسطر
        # أو إسقاط الفقرات أو تشويه الـ placeholders المتجاورة.
        parts = self._LINE_SEP_RE.split(text)
        if len(parts) > 1:
            translatable = [i for i, p in enumerate(parts)
                            if i % 2 == 0 and re.search(r'[^\W\d_]', p)]
            if translatable:
                out = list(parts)
                for i in translatable:
                    seg = parts[i]
                    lead = seg[:len(seg) - len(seg.lstrip())]
                    trail = seg[len(seg.rstrip()):]
                    core = seg.strip()
                    out[i] = lead + self._translate_segment(core, translate_func) + trail
                return "".join(out)
            return text

        return self._translate_segment(text, translate_func)

    _LINE_SEP_RE = re.compile(r'(\\n|\r\n|\n|\r)')

    def _translate_segment(self, text, translate_func):
        """حماية + ترجمة + استعادة لسطر واحد (آمن ضد التوازي)."""
        if not text.strip() or self.protector.should_skip(text):
            return text
        with self._lock:
            protected = self.protector.protect(text)
            # لقطة فورية للحالة: ‎_placeholders‎ حقل مشترك على الكائن، وقراءته
            # بعد عودة المترجم تعني قراءة حالة مقطع آخر إذا تداخلت الترجمة.
            state     = dict(self.protector._placeholders)
            positions = dict(self.protector._placeholder_positions)
            count     = len(state)
            self.stats["total_protected"] += count
            for label, c in self.protector.get_protection_stats().items():
                self.stats["protection_types"][label] = (
                    self.stats["protection_types"].get(label, 0) + c)

        translated = translate_func(protected)

        with self._lock:
            repaired_before = self.protector._repair_count
            restored   = self.protector.unprotect(
                translated, state=state, positions=positions, source=protected)
            n_rep = self.protector._repair_count - repaired_before
            self.stats["total_repaired"] += n_rep
            if n_rep:
                self._tls.repaired = True
            self.stats["total_restored"] += count
        # إصلاح موضع علامات الترقيم بعد الـ tags
        restored   = self.protector.fix_tag_punctuation(restored, original=text)
        final      = self.protector.protect_spacing(text, restored)
        return final

    def get_stats(self):
        with self._lock:
            out = self.stats.copy()
            out["protection_types"] = dict(self.stats["protection_types"])
            return out

    def reset_stats(self):
        with self._lock:
            self.stats = {
                "total_protected": 0, "total_restored": 0,
                "total_skipped": 0, "total_repaired": 0, "protection_types": {},
            }
