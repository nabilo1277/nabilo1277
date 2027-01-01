#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FileController — extracted from MainWindow without changing behaviour."""

from utils.errors import swallowed as _swallowed

import os

from PySide6.QtWidgets import (
    QFileDialog,
    QMessageBox,
)
from PySide6.QtCore import (
    Qt,
)





from translation_engine.translator import TranslationEngine
from utils.safe_save import SaveError

_XML_WS_BYTES = b" \t\r\n\x0b\x0c"
_XML_WS_SET = frozenset(_XML_WS_BYTES)


def _xml_start_offset(raw: bytes) -> int:
    pos = 3 if raw.startswith(b"\xef\xbb\xbf") else 0
    n = len(raw)
    while pos < n:
        if raw[pos] in _XML_WS_SET:
            pos += 1
        elif raw[pos:pos + 3] == b"\xef\xbb\xbf":
            pos += 3
        else:
            break
    return pos


def _prepare_xml_for_et(raw: bytes, *, for_validation: bool = False):
    """يجرّد BOM (UTF-8/16/32) والمسافات البيضاء البادئة تمهيداً لتحليل XML."""
    if not raw:
        return b""
    if raw.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        try:
            return raw.decode("utf-32").lstrip()
        except UnicodeDecodeError:
            if for_validation:
                raise
            return b""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16").lstrip()
        except UnicodeDecodeError:
            if for_validation:
                raise
            return b""
    pos = _xml_start_offset(raw)
    return raw[pos:] if pos else raw


def _looks_like_xml_bytes(raw: bytes) -> bool:
    """تحقّق تمهيدي سريع من المحتوى دون افتراض صحة XML أو استدعاء محلّل XML."""
    if not raw:
        return False
    if raw.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        sample = raw[: min(len(raw), 4096) & ~3]
        text = sample.decode("utf-32", errors="ignore").lstrip()
        if text:
            return text.startswith("<")
        full = _prepare_xml_for_et(raw, for_validation=False)
        return isinstance(full, str) and full.startswith("<")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        sample = raw[: min(len(raw), 4096) & ~1]
        text = sample.decode("utf-16", errors="ignore").lstrip()
        if text:
            return text.startswith("<")
        full = _prepare_xml_for_et(raw, for_validation=False)
        return isinstance(full, str) and full.startswith("<")
    pos = _xml_start_offset(raw)
    return pos < len(raw) and raw[pos] == 60


def _is_valid_xml_bytes(raw: bytes) -> bool:
    """يكتشف XML الصالح اعتماداً على المحتوى الفعلي ودون تسجيل تحذيرات لغير XML."""
    if not _looks_like_xml_bytes(raw):
        return False
    from xml.etree import ElementTree as _ET

    prepared = _prepare_xml_for_et(raw, for_validation=False)
    if not prepared:
        return False
    try:
        _ET.fromstring(prepared)
        return True
    except (_ET.ParseError, ValueError):
        return False

# ── ثيم داكن (QSS) ────────────────────────────────────────────────



class SaveController:
    """Safe output saving, encoding and post-save validation."""

    def __init__(self, window):
        self.window = window


    def _run_busy(self, text, fn, show_after=0.35):
        """ينفّذ fn في خيط خلفي والواجهة تبقى ترسم نفسها (لا «لا يستجيب»).
        fn يجب ألا تلمس عناصر Qt. مدخلات المستخدم تُحجب حتى الانتهاء، ونافذة انتظار
        تظهر فقط إن طال العمل. يعيد قيمة fn أو يرفع استثناءها."""
        mw = self.window
        import threading, time
        from PySide6.QtCore import QEventLoop
        from PySide6.QtWidgets import QApplication, QProgressDialog
        box = {}

        def _job():
            try:
                box["value"] = fn()
            except BaseException as exc:          # يُعاد رفعه في الخيط الرئيسي
                _swallowed()
                box["error"] = exc

        th = threading.Thread(target=_job, name="save-worker", daemon=True)
        th.start()
        dlg, t0 = None, time.monotonic()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            while th.is_alive():
                th.join(0.03)
                if dlg is None and time.monotonic() - t0 > show_after and th.is_alive():
                    dlg = QProgressDialog(text, None, 0, 0, mw)
                    dlg.setWindowTitle("حفظ")
                    dlg.setCancelButton(None)
                    dlg.setWindowModality(Qt.WindowModal)
                    dlg.setMinimumDuration(0)
                    dlg.setMinimumWidth(340)
                    dlg.show()
                QApplication.processEvents(QEventLoop.ExcludeUserInputEvents, 30)
        finally:
            if dlg is not None:
                dlg.close()
                dlg.deleteLater()
            QApplication.restoreOverrideCursor()
        if "error" in box:
            raise box["error"]
        return box.get("value")

    def _validate_saved_handler_output(self, path, handler, entries):
        """إعادة قراءة الملف المحفوظ والتحقق من سلامة البنية وبقاء الترجمات."""
        mw = self.window
        from collections import Counter
        try:
            validator = type(handler)()
            for _a in ("aes_key", "oodle_path", "key", "lang_index", "source_column", "target_column",
                       "uasset_source_column", "uasset_target_column"):       # حزم pak المشفّرة تحتاج المفتاح لإعادة القراءة
                if hasattr(handler, _a):
                    setattr(validator, _a, getattr(handler, _a))
            # انقل حالة النمط المكتشف/المحدد يدوياً حتى يقرأ المدقق الملف
            # بنفس طريقة المعالج الأصلي (وإلا أعاد كشف نمط مختلف وفشل الفحص زوراً).
            if getattr(handler, "detected_pattern", None) is not None and hasattr(validator, "_pattern_forced"):
                for _a in ("detected_pattern", "custom_pattern", "separator"):
                    if hasattr(handler, _a):
                        setattr(validator, _a, getattr(handler, _a))
                validator._pattern_forced = True
            if getattr(handler, "writes_elsewhere", False):     # العربية في خانة لغة أخرى (json_paths)
                validator.read_written = True
            loaded = validator.load(path)
        except Exception as exc:
            raise SaveError(f"فشل اختبار إعادة قراءة الملف بعد الحفظ: {exc}") from exc
        if not isinstance(loaded, list):
            raise SaveError("المعالج لم يُرجع قائمة Entries بعد إعادة القراءة.")

        # ── سلامة البنية: إذا كان الأصل XML صالحاً فيجب أن يبقى الناتج XML صالحاً ──
        try:
            orig_bytes = getattr(handler, "original_bytes", b"") or b""
            if orig_bytes and _is_valid_xml_bytes(orig_bytes):
                from xml.etree import ElementTree as _ET
                with open(path, "rb") as _f:
                    new_bytes = _f.read()
                try:
                    _ET.fromstring(_prepare_xml_for_et(new_bytes, for_validation=True))
                except Exception as exc:
                    raise SaveError(
                        "الملف الناتج لم يعد XML صالحاً (غالباً رمز مثل & أو < أو \" في الترجمة): "
                        f"{exc}") from exc
        except SaveError:
            raise
        except Exception:
            _swallowed()

        def _norm(t):
            # المعالجات تقصّ المسافات الطرفية وتوحّد نهايات الأسطر عند القراءة،
            # فنقارن بعد التطبيع حتى لا يفشل الفحص زوراً.
            return t.replace("\r\n", "\n").replace("\r", "\n").strip()

        modified = []
        for entry in entries or []:
            # بعض الـHandlers (مثل Lua) تعرض مراجع/مفاتيح مساعدة للعرض
            # لكنها لا تكتبها إلى الملف. لا نعتبرها Entries قابلة للحفظ.
            if entry.get("type") in {"lua_locale_ref"}:
                continue
            translated = str(entry.get("translated", ""))
            original = str(entry.get("value", ""))
            if translated and translated != original:
                # المعالج الذي يهرّب عند الكتابة (نمط "نص": " ← \") يعرف ما سيُقرأ بعدها.
                # بدونه كانت أي ترجمة فيها علامة " تُرفض: كُتبت \" وقُرئت \" والمقارنة مع ".
                expect = getattr(handler, "expected_readback", None)
                if expect is not None:
                    try:
                        translated = str(expect(entry, translated))
                    except Exception:
                        _swallowed()
                modified.append(_norm(translated))
        if not modified:
            return loaded

        available = []
        for entry in loaded:
            for key in ("translated", "value", "text"):
                value = entry.get(key, "")
                if value:
                    available.append(_norm(str(value)))
        counts = Counter(available)
        missing = []
        for value in modified:
            if counts[value] > 0:
                counts[value] -= 1
            else:
                missing.append(value)
        if missing:
            # احتياط: قد يقرأ المعالج الملف بنمط مختلف؛ نتأكد أن النص مكتوب فعلاً في الملف.
            try:
                with open(path, "rb") as _f:
                    _raw = _f.read()
                _txt = _norm(_raw.decode(mw._resolve_save_encoding().replace("utf-8-sig", "utf-8"),
                                         errors="replace"))
                missing = [m for m in missing if m not in _txt]
            except Exception:
                _swallowed()
        if missing:
            preview = " | ".join(missing[:3])
            raise SaveError(
                "فشل التحقق من الترجمة بعد الحفظ: بعض الترجمات لا تظهر عند إعادة قراءة الملف. "
                f"أمثلة: {preview[:240]}"
            )
        expected = len(entries or [])
        if expected and len(loaded) < max(1, int(expected * 0.80)):
            raise SaveError(
                f"عدد العناصر بعد الحفظ انخفض بشكل غير متوقع: {len(loaded)} من {expected}. "
                "تم رفض الملف الناتج."
            )
        return loaded

    def _resolve_save_encoding(self) -> str:
        """
        يحدد ترميز الحفظ مثل Notepad++:
        1. ترميز الملف الأصلي (المكتشف عند التحميل)
        2. إذا المستخدم غيّره يدوياً في Settings → استخدم الإعدادات
        """
        mw = self.window
        mw._enc_switch_note = ""          # لا تبقى ملاحظة حفظ سابق (إعداد يدوي يعود مبكراً)
        # ترميز الملف الأصلي
        original = getattr(mw.current_handler, "encoding", None)
        has_bom  = getattr(mw.current_handler, "has_bom", False)

        # إذا المستخدم حدّد ترميزاً في الإعدادات → استخدمه
        override = mw.config.get("encoding", "")
        _ascii = {"ascii", "us-ascii"}
        if override and override.lower().replace("_", "-") not in _ascii:
            return override
        # ASCII لا يستطيع تمثيل العربية → UTF-8 (متطابق بايتياً للنص الإنجليزي)
        if original and original.lower().replace("_", "-") in _ascii:
            original = "utf-8"

        # حافظ على BOM للترميزات التي تحتاجه، وليس UTF-8 فقط.
        if has_bom and original:
            low = original.lower().replace("_", "-")
            # ترتيب البايتات يبقى كما في الملف: "utf-16" يكتب LE دائماً، فملف
            # UTF-16 BE كان يُحفظ LE وتقرؤه اللعبة رموزاً.
            if low in {"utf-16-be", "utf-16-be-sig"}:
                return "utf-16-be-sig"
            if low in {"utf-32-be", "utf-32-be-sig"}:
                return "utf-32-be-sig"
            if low == "utf-16-le":
                return "utf-16"
            if low == "utf-32-le":
                return "utf-32"
            if "utf-8" in low:
                return "utf-8-sig"

        return mw._arabic_safe_encoding(original or "utf-8")

    def _arabic_safe_encoding(self, enc: str) -> str:
        """ترميز الملف الأصلي لا يحمل الترجمة (Shift-JIS / GBK / cp1252 + عربية) ⇒ UTF-8.

        قبل ذلك كان الحفظ يُرفض برسالة ترميز؛ والبديل الوحيد الذي يحمل العربية هو
        UTF-8، فنحفظ به ونقول ذلك صراحة في رسالة الحفظ."""
        mw = self.window
        mw._enc_switch_note = ""
        try:
            import codecs as _codecs
            name = _codecs.lookup(enc).name.replace("-", "_").lower()
        except (LookupError, TypeError):
            return enc
        if name.startswith(("utf_8", "utf_16", "utf_32")):
            return enc
        for e in mw.entries or ():
            t = e.get("translated", "") or ""
            if not t:
                continue
            try:
                t.encode(enc)
            except UnicodeEncodeError:
                mw._enc_switch_note = (
                    "حُفظ بترميز UTF-8 لأن ترميز الملف الأصلي ({}) لا يحمل العربية — "
                    "تأكد أن اللعبة تقرأ UTF-8".format(enc.upper()))
                return "utf-8"
        return enc

    def _save_file(self):
        mw = self.window
        if not mw.current_file or not mw.current_handler:
            mw._save_file_as()
            return
        try:
            # ── العربية للعبة: تجهيز تلقائي عند الحفظ ───────────────
            mw._game_arabic_on_save()

            # ── فحص BiDi ──────────────────────────────────────────
            bidi_count = sum(
                1 for e in mw.entries
                if any(ch in e.get("translated", "") for ch in mw._BIDI_CHARS)
            )
            if bidi_count > 0:
                # إذا كان المستخدم اختار "تلقائي دائماً" → احذف بدون سؤال
                if mw.config.get("auto_clean_bidi", False):
                    removed = mw._clean_bidi_from_entries()
                    mw._set_status(f"🧹 تم حذف BiDi تلقائياً من {removed} سطر")
                else:
                    from PySide6.QtWidgets import QCheckBox as _QCB
                    msg = QMessageBox(mw)
                    msg.setWindowTitle("رموز BiDi خفية")
                    msg.setText(
                        f"تم اكتشاف {bidi_count} سطر يحتوي رموز BiDi خفية.\n\n"
                        f"هذه الرموز تظهر في Notepad++ وتكسر أكواد الألعاب.\n\n"
                        f"نعم  = احذف الرموز ثم احفظ\n"
                        f"لا   = احفظ كما هو"
                    )
                    chk_auto = _QCB("تلقائي دائماً — لا تسأل مجدداً")
                    msg.setCheckBox(chk_auto)
                    msg.setStandardButtons(
                        QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
                    msg.setDefaultButton(QMessageBox.Yes)
                    btn = msg.exec()
                    if btn == QMessageBox.Cancel:
                        return
                    if btn == QMessageBox.Yes:
                        removed = mw._clean_bidi_from_entries()
                        mw._set_status(f"🧹 تم حذف رموز الاتجاه الخفية من {removed:,} سطر")
                    if chk_auto.isChecked():
                        mw.config.set("auto_clean_bidi", btn == QMessageBox.Yes)
                        mw.config.save()

            # ── ترميز الحفظ — مثل Notepad++ ──────────────────────
            enc = mw._resolve_save_encoding()
            # تحقق قبل إنشاء أي ملف: لا تسمح بترميز غير قادر على حفظ الترجمة.
            mw.safe_save.validate_entries_encoding(mw.entries, enc)
            mw.safe_save.validate_line_structure(mw.current_handler, mw.entries)

            # ── اسم الملف الناتج ──────────────────────────────────
            base, ext = os.path.splitext(mw.current_file)
            lang = TranslationEngine.get_language_code(mw.cmb_target.currentText())
            out  = f"{base}_translated_{lang}{ext}"
            if hasattr(mw.current_handler, "output_path"):
                out = mw.current_handler.output_path(mw.current_file, lang)

            def _write(path):
                if mw._handler_accepts_encoding(mw.current_handler):
                    return mw.current_handler.save(path, mw.entries, encoding=enc)
                return mw.current_handler.save(path, mw.entries)

            def _commit():
                from file_handlers.unreal_pak_handler import UnrealPakHandler as _UPH
                mw.safe_save.save(
                    out,
                    _write,
                    encoding=("binary" if getattr(mw.current_handler, "binary_output", False) else enc),
                    validate_pak=isinstance(mw.current_handler, _UPH),
                    allow_raw_bytes=getattr(mw.current_handler, "has_raw_bytes", False),
                )
                if hasattr(mw.current_handler, "write_companions"):
                    mw.current_handler.write_companions(out)
                if hasattr(mw.current_handler, "write_side_files"):     # UE5 IoStore: utoc/ucas
                    mw.current_handler.write_side_files(out)
                try:
                    mw._validate_saved_handler_output(out, mw.current_handler, mw.entries)
                except SaveError as exc:
                    # الملف كُتب قبل هذا الفحص: يجب أن يعرف المستخدم أنه موجود وغير موثوق
                    raise SaveError("{}\nالملف «{}» كُتب لكنه لم يجتز الفحص — لا تستعمله في اللعبة."
                                    .format(exc, os.path.basename(out))) from exc

            mw._run_busy("جارٍ حفظ الملف والتحقق منه…", _commit)
            # A saved output can still be partial. Keep the resume checkpoint.
            # async_write avoids UI freeze (6117 entries JSON ~1MB) which froze after save
            try:
                mw._save_progress(async_write=True)
            except Exception:
                # fallback sync if async not available
                try:
                    mw._save_progress()
                except Exception:
                    pass

            mw._announce_successful_save(out, enc, "Saved",
                                           note=" · ".join(n for n in (
                                               getattr(mw.current_handler, "last_save_note", ""),
                                               getattr(mw, "_enc_switch_note", "")) if n))
        except SaveError as e:
            mw.logger.error(f"Safe save error: {e}")
            mw._show_save_error(e)
        except Exception as e:
            mw.logger.error(f"Save error: {e}")
            mw._show_save_error(e, unexpected=True)

    def _save_file_as(self):
        mw = self.window
        if not mw.current_handler:
            QMessageBox.warning(mw, "تنبيه", "افتح ملفاً أولاً.")
            return
        ext = os.path.splitext(mw.current_file)[1].lower() if mw.current_file else ".txt"
        filters = (
            f"Same format (*{ext});;"
            "TXT Files (*.txt);;"
            "XML Files (*.xml);;"
            "JSON Files (*.json);;"
            "CSV Files (*.csv);;"
            "DAT Files (*.dat);;"
            "MXML Files (*.mxml *.fxml);;"
            "PO/POT Files (*.po *.pot);;"
            "YAML Files (*.yaml *.yml);;"
            "SCS Localization (*.sui);;"
            "Apple Strings (*.strings);;"
            ".NET RESX (*.resx *.resw);;"
            "Lua Scripts (*.lua);;"
            "Unreal Engine (*.pak *.locres *.uasset *.uexp);;"
            "Unity Bundles (*.bundle *.assets *.unity3d *.ab *.cy);;"
            "INI & Properties (*.ini *.properties *.lang);;"
            "CFG/VDF Files (*.cfg *.vdf *.res);;"
            "All Files (*.*)"
        )
        path, _ = QFileDialog.getSaveFileName(
            mw, "Save As", "", filters)
        if not path:
            return
        try:
            # ── العربية للعبة: تجهيز تلقائي عند الحفظ ───────────────
            mw._game_arabic_on_save()

            # ── فحص BiDi ──────────────────────────────────────────
            bidi_count = sum(
                1 for e in mw.entries
                if any(ch in e.get("translated", "") for ch in mw._BIDI_CHARS)
            )
            if bidi_count > 0:
                btn = QMessageBox.question(
                    mw, "رموز BiDi خفية",
                    f"يوجد {bidi_count} سطر يحتوي رموز BiDi خفية.\n\n"
                    f"نعم = احذف الرموز ثم احفظ\nلا = احفظ كما هو",
                    QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel
                )
                if btn == QMessageBox.Cancel:
                    return
                if btn == QMessageBox.Yes:
                    mw._clean_bidi_from_entries()

            # ── إذا تغيّرت الصيغة: تصدير جديد من الصفر ──────────────
            # (المعالج الجديد لم يقرأ أي ملف، فيكتب ملفاً فارغاً؛ لذلك نستخدم ExportManager)
            new_ext = os.path.splitext(path)[1].lower()
            _h = mw.current_handler
            # معالج بملفات مرافقة يكتب صيغته فقط؛ امتداد خارج صيغته = تصدير لا حفظ (كان يكتب ثنائياً باسم .txt)
            _own = tuple(getattr(_h, "SUPPORTED_EXTENSIONS", ()) or ())
            exporting = new_ext != ext and not (
                hasattr(_h, "write_companions") and (not _own or new_ext in _own))
            if exporting:
                from utils.export_manager import ExportManager
                if not ExportManager.supports(new_ext):
                    QMessageBox.warning(mw, "تنبيه",
                        f"الصيغة {new_ext} غير مدعومة للحفظ.")
                    return
                handler = None
            else:
                handler = mw.current_handler

            enc = mw._resolve_save_encoding()
            mw.safe_save.validate_entries_encoding(mw.entries, enc)
            if handler is not None:
                mw.safe_save.validate_line_structure(handler, mw.entries)

            def _write_as(target_path):
                if exporting:
                    return ExportManager.write(target_path, mw.entries, new_ext, enc)
                if mw._handler_accepts_encoding(handler):
                    return handler.save(target_path, mw.entries, encoding=enc)
                return handler.save(target_path, mw.entries)

            def _commit_as():
                from file_handlers.unreal_pak_handler import UnrealPakHandler as _UPH
                mw.safe_save.save(
                    path,
                    _write_as,
                    encoding=("binary" if getattr(handler, "binary_output", False) else enc),
                    validate_pak=(not exporting) and isinstance(handler, _UPH),
                    allow_raw_bytes=(not exporting) and getattr(handler, "has_raw_bytes", False),
                )
                if not exporting and hasattr(handler, "write_companions"):
                    handler.write_companions(path)
                if not exporting and hasattr(handler, "write_side_files"):
                    handler.write_side_files(path)
                if exporting:
                    try:
                        ExportManager.verify(path, mw.entries, new_ext, enc)
                    except Exception as exc:
                        raise SaveError(f"فشل التحقق من الملف المُصدَّر: {exc}") from exc
                else:
                    mw._validate_saved_handler_output(path, handler, mw.entries)

            mw._run_busy("جارٍ حفظ الملف والتحقق منه…", _commit_as)
            # Save As may also be an intermediate export; never erase resume data.
            try:
                mw._save_progress(async_write=True)
            except Exception:
                try:
                    mw._save_progress()
                except Exception:
                    pass
            mw._announce_successful_save(path, enc, "Saved as",
                                           note=" · ".join(n for n in (
                                               getattr(handler, "last_save_note", "") if not exporting else "",
                                               getattr(mw, "_enc_switch_note", "")) if n))
        except SaveError as e:
            mw.logger.error(f"Safe Save As error: {e}")
            mw._show_save_error(e)
        except Exception as e:
            mw.logger.error(f"Save As error: {e}")
            mw._show_save_error(e, unexpected=True)

    def _show_save_error(self, exc, unexpected=False):
        """فشل الحفظ يجب أن يُرى (كان يُكتب في السجل فقط فيظن المستخدم أن الملف حُفظ).
        غير مقيِّد عمداً (test_save_as_is_a_primary_toolbar_control_and_save_errors_are_non_modal):
        إشعار أحمر طويل + سطر الحالة، بلا نافذة تحجب العمل."""
        mw = self.window
        import traceback
        if unexpected:
            try:
                mw.logger.error(traceback.format_exc())
            except Exception:
                _swallowed()
        text = str(exc) or type(exc).__name__
        if unexpected:
            text = "خطأ غير متوقع أثناء الحفظ:\n{}: {}".format(type(exc).__name__, text)
        try:
            mw._set_status("⛔ الحفظ لم يكتمل — " + text.splitlines()[0][:120])
        except Exception:
            _swallowed()
        mw.toast("الحفظ لم يكتمل — {}\nترجمتك ما زالت في البرنامج ولم يضع منها شيء.".format(
            text if len(text) <= 400 else text[:397] + "…"), "error", 15000)

    def _save_warnings(self) -> str:
        """فحص المتغيّرات بعد الحفظ: تنبيه فقط، لا يوقف الحفظ أبداً."""
        mw = self.window
        try:
            from qa import QAChecker
            from utils.progress_store import _readable
            entries = []
            for e in mw.entries:
                text = _readable(e, e.get("translated", ""))
                entries.append(e if text is None else dict(e, translated=text))
            report = QAChecker(enabled_rules=("QA010", "QA011", "QA012")).check(entries)
            rows = sorted({i.entry_index + 1 for i in report.issues})
            if not rows:
                return ""
            for issue in report.issues[:50]:
                mw.logger.warning(f"السطر {issue.entry_index + 1}: {issue.message}")
            shown = "، ".join(map(str, rows[:8])) + ("…" if len(rows) > 8 else "")
            return f"متغيّرات لا تطابق الأصل في {len(rows)} سطر: {shown} — افتح فحص الجودة"
        except Exception:
            _swallowed()
            return ""

    def _announce_successful_save(self, path, encoding, log_label="Saved", note=""):
        """Show an unmistakable success confirmation for every completed output save.

        The persistent status-bar message and the in-app toast provide feedback
        even if a desktop window manager places modal dialogs behind the main
        window.  QMessageBox was removed on Windows because IBM Plex Sans Arabic
        triggers a C++ abort (qt.text.font.db: OpenType support missing, script 11)
        — silent exit with no crash_log (Python try cannot catch it).
        """
        mw = self.window
        enc_display = str(encoding).upper().replace("-SIG", " + BOM")
        file_name = os.path.basename(str(path))
        # السجل أولاً — حتى لو انهار الرسم يبقى دليل النجاح في الطرفية/اللوغ
        try:
            mw.logger.info(f"{log_label}: {path} (encoding={encoding})")
        except Exception:
            _swallowed()
        try:
            mw._set_status(f"💾 تم حفظ الملف: {file_name} [{enc_display}]")
        except Exception:
            _swallowed()
        try:
            mw.toast(f"✅ تم حفظ الملف بنجاح — {file_name}", "success", 6500)
        except Exception:
            _swallowed()
        note = " · ".join(n for n in (note, self._save_warnings()) if n)
        if note:
            try:
                mw.logger.warning(note)
                mw._set_status(f"⚠️ حُفظ الملف {file_name} — {note}")
            except Exception:
                _swallowed()
        # لا QMessageBox هنا — هو سبب الإغلاق الصامت على ويندوز (C++ abort لا
        # يُمسك بـ except ولا يُكتب في crash_log.txt). الشريط + الـ toast
        # يكفيان للتأكيد، والحوار السابق كان ينهي البرنامج قبل أن تراه.

    def _handler_accepts_encoding(self, handler=None):
        """هل الـ handler يقبل مَعامل encoding؟"""
        mw = self.window
        import inspect
        h = handler or mw.current_handler
        try:
            sig = inspect.signature(h.save)
            return "encoding" in sig.parameters
        except Exception:
            _swallowed()
            return False
