#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FileController — extracted from MainWindow without changing behaviour."""

from utils.errors import swallowed as _swallowed

import os
import weakref

from PySide6.QtWidgets import (
    QFileDialog,
    QMessageBox, QApplication,
)
from PySide6.QtCore import (
    QTimer,
)

# ── سجل الصيغ + قرار الفتح ─────────────────────────────────────────
# 3.8.30: جدول «أي معالج؟» انتقل إلى `load_plan.py` (منطق نقي، قابل للاختبار
# بلا Qt). لذلك لم تعد هذه الوحدة تستورد 17 معالجاً — فقط ما تستخدمه فعلاً.
from file_handlers import handler_for_ext
from file_handlers.unity_loctable_handler import UnityLocTableHandler
from file_handlers.unreal_pak_handler import UnrealPakHandler
from file_handlers.pak_format import PakFile
from file_handlers.psb_archive_handler import PsbArchiveHandler

from .load_plan import decide_load, load_in_background
from . import load_plan as load_plan_kinds   # أنواع القرار: NO_IOSTORE · FOREIGN_PAK · UNSUPPORTED

# ── ثيم داكن (QSS) ────────────────────────────────────────────────



class FileController:
    """Explicit MainWindow collaborator for this responsibility."""

    def __init__(self, window):
        self.window = window


    def _open_file(self):
        mw = self.window
        path, _ = QFileDialog.getOpenFileName(
            mw, "Open File", "",
            "Supported Files (*.txt *.xml *.json *.csv *.tsv *.dat *.mxml *.fxml *.exml *.po *.pot *.sui *.yaml *.yml *.strings *.dlstrings *.ilstrings *.resx *.resw *.lua *.cfg *.vdf *.res *.ini *.properties *.lang *.rpy *.srt *.vtt *.ass *.ssa *.tscn *.tres *.msbt *.db *.sqlite *.sqlite3 *.xliff *.xlf *.locres *.uasset *.uexp *.pak *.utoc *.ucas *.bundle *.assets *.unity3d *.ab *.cy *.m *.bin);;"
            "RPG Maker MV / MZ (Map*.json CommonEvents.json Actors.json Items.json Skills.json System.json *.json);;"
            "Godot Engine (*.tscn *.tres);;"
            "Nintendo MSBT (*.msbt);;"
            "SQLite Game Databases (*.db *.sqlite *.sqlite3);;"
            "XLIFF & Subtitles (*.xliff *.xlf *.srt *.vtt *.ass *.ssa);;"
            "M2 Scenario (*_info.psb.m *_body.bin);;"
            "Unreal Engine (*.pak *.utoc *.ucas *.locres *.uasset *.uexp);;"
            "Unity Bundles (*.bundle *.assets *.unity3d *.ab *.cy);;"
            "INI & Properties / Minecraft (*.ini *.properties *.lang);;"
            "Game Files (*.mxml *.fxml *.lua *.cfg *.vdf *.res);;"
            "SCS — Euro / American Truck Simulator (*.sui);;"
            "Localization Files (*.po *.pot *.sui *.yaml *.yml *.strings *.resx *.resw);;"
            "Bethesda — Skyrim / Fallout (*.strings *.dlstrings *.ilstrings);;"
            "Text & Data (*.txt *.xml *.json *.csv *.tsv *.dat);;"
            "All Files (*.*)"
        )
        if path:
            mw._load_file(path)

    def _custom_patterns_path(self):
        """مسار ملف الأنماط المخصصة (نصّية + هيكلية) — دالة مستقلة لتسهيل الاختبار."""
        from utils.app_paths import user_file
        return user_file("custom_patterns.json", companions=(".bak",))

    @staticmethod
    def _looks_like_text(path) -> bool:
        """ملف نصّي (يمكن تعريفه بنمط) أم ثنائي؟ — بايتات NUL بلا BOM لـ UTF-16 ⇒ ثنائي."""
        try:
            with open(path, "rb") as fh:
                head = fh.read(8192)
        except OSError:
            return False
        if head[:2] in (b"\xff\xfe", b"\xfe\xff"):
            return True
        return b"\x00" not in head

    def _unsupported_format(self, path, ext):
        """صيغة غير معروفة ولا نمط يطابقها: نصّي ⇒ اعرض إنشاء نمط؛ ثنائي ⇒ رسالة واضحة."""
        mw = self.window
        # ‎.ini‎ ⇒ INI: النقطة في أول اسم لاتيني داخل نص عربي تُرسم في الجهة الخطأ
        shown = "\u2066{}\u2069".format((ext or "").lstrip(".").upper() or os.path.basename(path))
        try:
            if os.path.getsize(path) == 0:
                QMessageBox.information(
                    mw, "ملف فارغ",
                    "الملف «{}» فارغ (حجمه صفر) — لا يحتوي أي بيانات.\n\n"
                    "تأكد أنه نُسخ أو استُخرج من اللعبة كاملاً.".format(os.path.basename(path)))
                return
        except OSError:
            pass
        if not mw._looks_like_text(path):
            r = mw._ask("صيغة غير مدعومة",
                          "البرنامج لا يعرف صيغة {} بعد، والملف ثنائي.\n\n"
                          "إن كانت جمل اللعبة ظاهرة فيه كنص، اكتب جملة واحدة تراها في اللعبة "
                          "ويكتشف البرنامج طريقة تخزينها ويستخرج الباقي.\n"
                          "الملفات المضغوطة أو المشفّرة لا تظهر فيها الجمل — هذه لا تنفع.".format(shown),
                          ["أنشئ نمطاً ثنائياً بالمثال…", "إلغاء"], 0)
            if r == 0:
                mw._open_pattern_wizard(path)
            return
        r = mw._ask("صيغة غير مدعومة",
                      "البرنامج لا يعرف صيغة {} بعد، لكن الملف نصّي.\n\n"
                      "أنشئ له نمطاً بالمعالج: تحدّد بالنقر أين النص الذي يُترجم، ثم يُفتح الملف.\n"
                      "بعدها يُفتح أي ملف {} مشابه تلقائياً.".format(shown, shown),
                      ["أنشئ نمطاً…", "إلغاء"], 0)
        if r == 0:
            mw._open_pattern_wizard(path)

    def _try_custom_pattern_handler(self, path):
        """يتحقق من الأنماط المخصصة — يعمل على أي امتداد (المعطّل وخارج النطاق لا يُطبَّق)."""
        mw = self.window
        try:
            from file_handlers.txt_handler import TxtHandler
            from utils.custom_patterns import load_patterns, pick_pattern
            patterns = load_patterns(mw._custom_patterns_path())
            if not patterns:
                return None
            from file_handlers.xml_structural_handler import XmlStructuralHandler, STRUCTURAL_TYPE
            from file_handlers.json_fields_handler import JsonFieldsHandler, JSON_FIELDS_TYPE
            best, _scores = pick_pattern(patterns, path)
            if not best:
                return None
            if best.get("type") == STRUCTURAL_TYPE:
                return XmlStructuralHandler(best)
            if best.get("type") == JSON_FIELDS_TYPE:
                return JsonFieldsHandler(best)
            if best.get("type") == "json_paths":
                from file_handlers.json_paths_handler import JsonPathsHandler
                return JsonPathsHandler(best)
            if best.get("type") == "binary_strings":
                from file_handlers.binary_strings_handler import BinaryStringsHandler
                return BinaryStringsHandler(best)
            h = TxtHandler()
            h.detected_pattern = best["name"]
            h.custom_pattern   = best
            h.separator        = best.get("separator", "=")
            h._pattern_forced  = True
            return h
        except Exception:
            _swallowed()
            return None

    # ══════════════════════════════════════════════════════════════════
    #  فتح ملف — خطوات صغيرة مسمّاة (3.8.30)
    #
    #  كان هذا كتلة واحدة من ≈345 سطراً بتعقيد سيكلوماتي **104**، تخلط:
    #  الحفظ الخلفي، كاش الجلسة، تحويل IoStore، اختيار المعالج (16 فرعاً)،
    #  قرار الخيط الخلفي، تحديث الشارة/الترميز/الأزرار، ووضع «بلا مفتاح».
    #  القرار نفسه انتقل إلى `load_plan.py` (منطق نقي قابل للاختبار)، وهنا
    #  بقي التنسيق فقط: كل خطوة دالة باسم يشرحها، وتعقيد `_load_file` ≈ 8.
    # ══════════════════════════════════════════════════════════════════

    def _load_file(self, path):
        """فتح ملف: حفظ السابق ← قرار ← بناء المعالج ← قراءة ← تحديث الواجهة."""
        mw = self.window
        in_folder_mode = getattr(mw, "folder_project", None) is not None
        self._flush_pending_save(mw)
        mw._last_progress_save = None
        cache = self._session_cache(mw)
        self._remember_in_cache(mw, cache, in_folder_mode)

        mw._loading_file = True
        mw._table_populated_in_load = False
        try:
            mw._set_status("جارٍ فتح: " + os.path.basename(path))
            if not in_folder_mode:
                QApplication.processEvents()

            plan = decide_load(
                path,
                try_custom_pattern=self._try_custom_pattern_handler,
                in_folder_mode=in_folder_mode,
            )
            if plan.kind == load_plan_kinds.NO_IOSTORE_PAK:
                self._explain_missing_iostore_pak(mw)
                mw._set_status("")
                return
            if plan.kind == load_plan_kinds.FOREIGN_PAK:
                self._handle_foreign_pak(mw, plan.path)
                return
            if plan.kind == load_plan_kinds.UNSUPPORTED:
                mw._unsupported_format(plan.path, plan.ext)
                return

            path = plan.path
            cached_hit = None
            if in_folder_mode:
                cached_hit = self._cache_lookup(cache, path, mw)

            if cached_hit is not None:
                self._restore_from_cache(mw, cached_hit, path)
            else:
                self._open_with_plan(mw, plan, in_folder_mode)

            # عند الانتقال بين ملفات المشروع لا يُطبَّق تراجع ملف سابق على الملف الجديد.
            # بعد نجاح القراءة فقط حتى يبقى التراجع عند فشل الفتح.
            mw._undo_stack.clear()
            mw._redo_stack.clear()
            mw._update_undo_actions()
            self._refresh_ui_after_load(mw, path, cached_hit)

            # ── استكمال التقدم المحفوظ + ملء الجدول ──────────────────
            if cached_hit is None:
                mw._load_progress(path)
            if not mw._table_populated_in_load:
                mw._populate_table()

            self._update_folder_panel(mw, path)
            self._schedule_pattern_detect(mw, path, in_folder_mode)
            self._explain_no_entries(mw, path, in_folder_mode)
        except Exception as e:
            QMessageBox.critical(mw, "خطأ", str(e))
            mw.logger.error(str(e))
        finally:
            mw._loading_file = False

    def _explain_no_entries(self, mw, path, in_folder_mode):
        """ملف فُتح بلا أي نص: جدول فارغ بلا تفسير يوحي بأن البرنامج تعطّل."""
        if mw.entries:
            return
        name = os.path.basename(path)
        try:
            with open(path, "rb") as f:
                head = f.read(65536)
            size = os.path.getsize(path)
        except OSError:
            head, size = b"", 0
        if size == 0 or not head.strip(b"\xef\xbb\xbf\xff\xfe\x00 \t\r\n"):
            title, why = "ملف فارغ", "الملف «{}» فارغ — لا يحتوي أي بيانات.".format(name)
            tip = "تأكد أنه نُسخ أو استُخرج من اللعبة كاملاً."
        else:
            fmt = ""
            try:
                fmt = str(mw.current_handler.get_file_info().get("format", ""))
            except Exception:
                fmt = ""
            title = "لا نصوص قابلة للترجمة"
            why = "فُتح الملف «{}»{} لكن لم يُعثر فيه على أي نص قابل للترجمة.".format(
                name, " كـ {}".format(fmt) if fmt else "")
            tip = ("الأسباب المعتادة: الملف مقطوع أو تالف، أو بنيته تختلف عما يتوقعه "
                   "هذا النوع من الملفات، أو أنه لا يحوي نصوصاً أصلاً.\n"
                   "إن كانت نصوص اللعبة ظاهرة فيه، أنشئ له نمطاً من قائمة الأنماط المخصصة.")
        mw._set_status("⚠️ " + why)
        if in_folder_mode:
            return                      # في وضع المجلد: شريط الحالة يكفي، لا نافذة لكل ملف
        QMessageBox.information(mw, title, why + "\n\n" + tip)

    # ── 1) الحفظ والتخزين المؤقت للجلسة ──────────────────────────────
    def _flush_pending_save(self, mw):
        """لا تضيع آخر التعديلات عند فتح ملف آخر (حفظ خلفي غير حاجب)."""
        if getattr(mw, "_dirty", False) and mw.current_file and mw.entries:
            mw._save_progress(async_write=True)

    def _session_cache(self, mw):
        cache = getattr(mw, "_folder_session_cache", None)
        if cache is None:
            cache = mw._folder_session_cache = {}
        return cache

    def _remember_in_cache(self, mw, cache, in_folder_mode):
        """يحفظ حالة الملف المفتوح (حتى 24 ملفاً) ليكون التنقل بينها فورياً."""
        if not (in_folder_mode and mw.current_file and mw.entries
                and mw.current_handler is not None):
            return
        try:
            cur_norm = os.path.normcase(os.path.abspath(mw.current_file))
            st_cur = os.stat(mw.current_file)
            if len(cache) >= 24 and cur_norm not in cache:
                cache.pop(next(iter(cache)), None)
            project = getattr(mw, "folder_project", None)
            item = project.get_item(mw.current_file) if project is not None else None
            revision = item.cache_revision if item is not None else 0
            cache[cur_norm] = (
                int(getattr(st_cur, "st_mtime_ns", st_cur.st_mtime * 1_000_000_000)),
                int(st_cur.st_size),
                mw.current_handler,
                mw.entries,
                mw.all_rows,
                mw._progress_identity,
                mw._loaded_progress_path,
                revision,
            )
        except OSError:
            _swallowed()

    def _cache_lookup(self, cache, path, mw):
        """لا نستعيد ذاكرة جلسة أقدم من تعديل جماعي محفوظ على الملف."""
        try:
            target_norm = os.path.normcase(os.path.abspath(path))
            st_t = os.stat(path)
            t_mtime = int(getattr(st_t, "st_mtime_ns", st_t.st_mtime * 1_000_000_000))
            t_size = int(st_t.st_size)
        except OSError:
            return None
        hit = cache.get(target_norm)
        project = getattr(mw, "folder_project", None)
        item = project.get_item(path) if project is not None else None
        revision = item.cache_revision if item is not None else 0
        if hit is not None and len(hit) == 8 and hit[0] == t_mtime and hit[1] == t_size and hit[7] == revision:
            return hit
        return None

    def _restore_from_cache(self, mw, hit, path):
        (_m, _s, mw.current_handler, mw.entries, mw.all_rows,
         mw._progress_identity, mw._loaded_progress_path, _revision) = hit
        mw.current_file = path
        if getattr(mw.engine, "_tm", None) is not None:
            mw.engine._tm.current_game = os.path.basename(path)
        mw.safe_save.pak_key = getattr(mw.current_handler, "aes_key", None)

    # ── 2) بناء المعالج وقراءة الملف ────────────────────────────────
    def _build_handler(self, mw, plan, in_folder_mode):
        """يبني المعالج من القرار (ويضبط أعمدة uasset/pak قبل أي قراءة)."""
        if plan.direct_custom:
            return plan.handler_factory()
        factory = plan.handler_factory
        name = getattr(factory, "__name__", "")
        if name == "UassetHandler":
            handler = factory().configure(
                mw.config.get("uasset_source_column", 0),
                mw.config.get("uasset_target_column", None),
            )
            if plan.needs_columns_ask and not in_folder_mode:
                mw._ask_uasset_columns(handler, plan.path)
            return handler
        if name == "UnrealPakHandler":
            return factory().set_uasset_columns(
                mw.config.get("uasset_source_column", 0),
                mw.config.get("uasset_target_column", None),
            )
        return factory()

    def _read_entries(self, mw, path, ext):
        """يقرأ الملف ويبني الصفوف — في خيط خلفي للصيغ الثقيلة/الكبيرة."""
        handler = mw.current_handler
        if isinstance(handler, UnrealPakHandler):
            mw.entries = mw._load_pak_with_key(handler, path)
        elif isinstance(handler, PsbArchiveHandler):
            mw.entries = mw._load_psb_archive(handler, path)
        else:
            use_bg_load = load_in_background(
                path, ext, offscreen=os.environ.get("QT_QPA_PLATFORM") == "offscreen")
            if use_bg_load:
                def _bg_load_and_build():
                    loaded_entries = handler.load(path)
                    ident = mw._progress_store.identity_for(path)
                    mw.entries = loaded_entries
                    return loaded_entries, ident, mw._build_all_rows()

                mw.entries, mw._progress_identity, mw.all_rows = mw._run_busy(
                    "جارٍ فتح الملف وتحليله…", _bg_load_and_build, show_after=0.22
                )
                mw.current_file = path
                return
            mw.entries = handler.load(path)
        mw.current_file = path
        mw._progress_identity = mw._progress_store.identity_for(path)
        mw.all_rows = mw._build_all_rows()

    def _open_with_plan(self, mw, plan, in_folder_mode):
        prev_handler = mw.current_handler
        mw.current_handler = self._build_handler(mw, plan, in_folder_mode)
        try:
            self._read_entries(mw, plan.path, plan.ext)
        except BaseException:
            # فشل الفتح: أعِد معالج الملف المفتوح سابقاً حتى لا يُحفظ بمعالج ملف آخر
            mw.current_handler = prev_handler
            raise
        if getattr(mw.engine, "_tm", None) is not None:
            mw.engine._tm.current_game = os.path.basename(plan.path)
        mw._loaded_progress_path = None
        mw.safe_save.pak_key = getattr(mw.current_handler, "aes_key", None)
        # UnityLocTableHandler: الصفوف تُبنى من entries فقط
        if isinstance(mw.current_handler, UnityLocTableHandler):
            mw.all_rows = [
                {"line_num": i + 1, "entry_idx": i,
                 "key": e.get("key", ""), "value": e.get("value", "")}
                for i, e in enumerate(mw.entries)
            ]

    # ── 3) رسائل الحالات غير المدعومة ───────────────────────────────
    def _explain_missing_iostore_pak(self, mw):
        QMessageBox.warning(
            mw, "حاوية Unreal Engine 5",
            "ملفات UTOC و UCAS تحوي أصول اللعبة فقط، أما ملفات الترجمة (locres) "
            "فتكون داخل ملف PAK بنفس الاسم.\n\n"
            "لم يُعثر على ذلك الملف بجانب هذا الملف — افتح ملف PAK من مجلد Paks في اللعبة.")

    def _handle_foreign_pak(self, mw, path):
        """.pak ليس من Unreal: نرشد إلى فكّ الأرشيف أو إنشاء نمط «ثنائي بالمثال»."""
        foreign = PakFile.inspect_non_unreal_magic(path)
        if not foreign:
            mw._unsupported_format(path, os.path.splitext(path)[1].lower())
            return
        r = mw._ask(
            "حزمة PAK ليست من محرك Unreal",
            f"هذا الملف لا يحمل ترويسة Unreal Engine (.pak)، بل يبدو بصيغة:\n"
            f"  • {foreign}\n\n"
            "إن كان أرشيفاً مضغوطاً (مثل ZIP) فكّ ضغطه أولاً لترجمة ملفات النصوص بداخله.\n"
            "وإن كانت جمل اللعبة ظاهرة فيه غير مضغوطة، يمكنك فتحه بالمعالج «ثنائي بالمثال».",
            ["أنشئ نمطاً ثنائياً بالمثال…", "إلغاء"], 1,
        )
        if r == 0:
            mw._open_pattern_wizard(path)

    # ── 4) تحديث الواجهة بعد الفتح ──────────────────────────────────
    _FORMAT_ICONS = {
        "RPG MAKER": "⚔️", "GODOT": "🤖", "NINTENDO MSBT": "🍄",
        "SQLITE": "🗄️", "XLIFF": "🌐", "WEBVTT": "🎬", "ASS/SSA": "🎬", "SRT": "🎬",
        "MXML": "🎮", "PO/POT": "🌍", "YAML": "📄",
        "Apple .strings": "🍎", ".NET RESX": "🔷",
        "Lua": "🌙", "CFG": "⚙️", "XML": "📋",
        "JSON": "{ }", "CSV": "📊", "TXT": "📝",
        "DAT": "🗂️", "LOCRES": "🧩", "UNITY BUNDLE": "📦", "UNREAL PAK": "🎮",
        "BETHESDA": "🐉", "SCS": "🚚", "CY": "📦", "RPY": "🎭",
    }

    def _encoding_label(self, handler) -> str:
        enc = (getattr(handler, "encoding", "utf-8") or "utf-8").upper()
        if enc.endswith("-SIG"):                    # UTF-8-SIG / UTF-16-BE-SIG: الاسم الداخلي
            return enc[:-4] + " + BOM"
        return enc + " + BOM" if getattr(handler, "has_bom", False) else enc

    def _format_icon(self, fmt: str) -> str:
        upper = (fmt or "").upper()
        return next((v for k, v in self._FORMAT_ICONS.items() if k.upper() in upper), "📄")

    def _refresh_ui_after_load(self, mw, path, cached_hit):
        """شارة الصيغة، مؤشر الترميز، الإحصاءات، أزرار العمل، ووضع «بلا مفتاح»."""
        mw._update_bundle_panel()
        info = mw.current_handler.get_file_info()
        enc_display = self._encoding_label(mw.current_handler)
        mw.lbl_encoding.setText(enc_display)

        fmt = info.get("format", "Unknown")
        translated_count = sum(1 for e in mw.entries if e.get("translated", "").strip())
        mw.lbl_file_info.setText(
            "{icon} {name} │ {fmt} │ {total} entries".format(
                icon=self._format_icon(fmt),
                name=os.path.basename(path),
                fmt=fmt,
                total=info["total_entries"])
        )
        mw.lbl_file_info.setToolTip(
            f"الملف: {path}\n"
            f"الصيغة: {fmt}\n"
            f"الترميز: {enc_display}\n"
            f"الإدخالات: {info['total_entries']}\n"
            f"مترجم: {translated_count}"
        )
        mw.lbl_stats.setText(f"{len(mw.entries):,} قابل للترجمة")
        mw._set_status(f"فُتح الملف: {mw._n_lines_ar(len(mw.entries))} — {enc_display} — {fmt}")
        if hasattr(mw, "spn_start"):
            mw.spn_start.setValue(1)
        mw.spn_end.setValue(0)

        self._apply_no_key_mode(mw, path, cached_hit)
        for btn in [mw.btn_translate, mw.btn_save, mw.btn_save_as,
                    mw.btn_save_progress, mw.btn_export_untranslated,
                    mw.btn_import_translation,
                    mw.btn_glossary_fix, mw.btn_detect_pattern]:
            btn.setEnabled(True)
        mw.logger.info(f"Loaded: {path} ({len(mw.entries)}) [{enc_display}]")

    def _apply_no_key_mode(self, mw, path, cached_hit):
        """وضع «بلا مفتاح» يحترم إعداد المستخدم؛ وقد يفرض إعادة قراءة بالوضع النصي."""
        user_no_key = mw.config.get("no_key_mode", False)
        detected = getattr(mw.current_handler, "detected_pattern", "")

        if user_no_key or detected == "plain_text":
            if (cached_hit is None and user_no_key and detected != "plain_text"
                    and hasattr(mw.current_handler, "detected_pattern")):
                mw.current_handler.detected_pattern = "plain_text"
                mw.current_handler._pattern_forced = True
                mw.entries = mw.current_handler.load(path)
                mw.all_rows = mw._build_all_rows()
            mw.chk_no_key_mode.blockSignals(True)
            mw.chk_no_key_mode.setChecked(True)
            mw.chk_no_key_mode.blockSignals(False)
            mw.chk_show_key.setChecked(False)
        else:
            mw.chk_no_key_mode.blockSignals(True)
            mw.chk_no_key_mode.setChecked(False)
            mw.chk_no_key_mode.blockSignals(False)
            mw.chk_show_key.setChecked(True)

    # ── 5) ما بعد الفتح: شجرة المجلد وكشف النمط ─────────────────────
    def _update_folder_panel(self, mw, path):
        if getattr(mw, "folder_project", None) is not None and \
                getattr(mw, "folder_panel", None) is not None:
            mw.folder_panel.set_active_file(path)
            mw.folder_panel.update_file_entries(path, mw.entries)

    def _schedule_pattern_detect(self, mw, path, in_folder_mode):
        """كشف النمط تلقائياً بعد انتهاء كل النوافذ (مؤجَّل خارج وضع المجلد)."""
        if in_folder_mode:
            mw._auto_detect_pattern(path, mw.current_handler)
            return
        mw_ref = weakref.ref(mw)
        handler_ref = mw.current_handler

        def _deferred_detect(p=path, h=handler_ref, ref=mw_ref):
            w = ref()
            if w is None or getattr(w, "_shutting_down", False):
                return
            try:
                w._auto_detect_pattern(p, h)
            except RuntimeError:
                _swallowed()

        QTimer.singleShot(400, _deferred_detect)

    def _build_all_rows(self):
        mw = self.window
        handler  = mw.current_handler
        all_rows = []

        # ── Handlers التي تُرجع entries فقط بدون lines_structure ─
        # مثل UnityLocTableHandler — نبني مباشرة من entries
        from file_handlers.unity_loctable_handler import UnityLocTableHandler
        if isinstance(handler, UnityLocTableHandler):
            for idx, entry in enumerate(mw.entries):
                all_rows.append({
                    "line_num":  idx + 1,
                    "entry_idx": idx,
                    "key":       entry.get("key", ""),
                    "value":     entry.get("value", ""),
                })
            return all_rows
        if hasattr(handler, "lines_structure") and handler.lines_structure:
            ls = handler.lines_structure
            if all(s.get("line_num", 0) == -1 for s in ls if s["type"] == "entry"):
                content    = getattr(handler, "original_content", "")
                orig_lines = content.splitlines()
                line_starts, pos = [], 0
                for line in orig_lines:
                    line_starts.append(pos)
                    pos += len(line) + 1
                def pos_to_line(cp):
                    lo, hi = 0, len(line_starts) - 1
                    while lo < hi:
                        mid = (lo + hi + 1) // 2
                        if line_starts[mid] <= cp: lo = mid
                        else: hi = mid - 1
                    return lo + 1
                line_to_entry, covered = {}, set()
                for s in ls:
                    if s["type"] == "entry":
                        ms = s.get("match_start", 0)
                        me = s.get("match_end", ms)
                        sl = pos_to_line(ms)
                        el = pos_to_line(max(me - 1, ms))
                        line_to_entry[sl] = s["index"]
                        for ln in range(sl + 1, el + 1):
                            covered.add(ln)
                for ln, lc in enumerate(orig_lines, 1):
                    if ln in covered: continue
                    elif ln in line_to_entry:
                        idx   = line_to_entry[ln]
                        entry = mw.entries[idx] if idx < len(mw.entries) else {}
                        all_rows.append({"line_num": ln, "entry_idx": idx,
                                         "key": entry.get("key",""), "value": entry.get("value","")})
                    else:
                        all_rows.append({"line_num": ln, "entry_idx": None, "key": "", "value": lc})
                return all_rows
            line_to_entry = {s["line_num"]: s["index"] for s in ls if s["type"] == "entry"}
            orig_lines    = getattr(handler, "original_lines", [])
            for ln, lc in enumerate(orig_lines, 1):
                if ln in line_to_entry:
                    idx   = line_to_entry[ln]
                    entry = mw.entries[idx] if idx < len(mw.entries) else {}
                    all_rows.append({"line_num": ln, "entry_idx": idx,
                                     "key": entry.get("key",""), "value": entry.get("value","")})
                else:
                    all_rows.append({"line_num": ln, "entry_idx": None, "key": "", "value": lc})
            return all_rows
        for idx, entry in enumerate(mw.entries):
            all_rows.append({"line_num": idx + 1, "entry_idx": idx,
                             "key": entry.get("key",""), "value": entry.get("value","")})
        return all_rows










    def _get_handler_for_ext(self, ext):
        """يُرجع handler مناسب للامتداد المطلوب"""
        return handler_for_ext(ext)
