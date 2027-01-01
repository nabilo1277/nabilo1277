#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
«الأنماط» — بديل «إدارة الأنماط» القديمة (بسيط، بتصميم الواجهة الاحترافية).

  • قائمة الأنماط: النوع · النطاق (امتداد الملفات) · ماذا تفعل بالملف المفتوح (مطبَّق / يطابق / لا يطابق).
  • نمط جديد / تعديل ← المعالج الموحّد (فيه وضع regex لمن يريده). لا نموذج regex يدوي هنا.
  • تعطيل/تفعيل · حذف قابل للتراجع · النطاق للنمط النصّي (امتداد الملف أو كل الملفات).
  • استيراد/تصدير. الكتابة آمنة (utils.custom_patterns) ولا تكتب أبداً فوق ملف تالف.
  • لا «أولوية» في الواجهة: النمط الأكثر مطابقة للملف هو الذي يُطبَّق (هذا ما يفعله الكشف).
  • self.changed ← النافذة الرئيسية تعيد تحميل الملف المفتوح بعد الإغلاق.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import json
import os

from ui.qt_lifecycle import dispose_dialog as _dispose_dialog

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QFileDialog, QFrame,
                               QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton,
                               QStackedWidget, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from utils.custom_patterns import (KIND_LABELS, PatternFileError, applies_to, extensions_of,
                                   is_enabled, kind_of, pick_pattern, read_patterns, read_sample,
                                   save_patterns, score_pattern)

try:
    from ui import pro_theme as T
    from ui.pro_icons import icon as _icon, pixmap as _pixmap, write_svg_files
except Exception:  # pragma: no cover
    _swallowed()
    T = None
    _icon = _pixmap = write_svg_files = None

_LEFT = Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter
_LRI, _PDI = "\u2066", "\u2069"
# امتدادات لا تمرّ بالأنماط المخصصة في النافذة الرئيسية (أرشيفات/صيغ ثنائية)
from file_handlers import STRUCTURED_EXTS as _NO_CUSTOM_EXTS   # المصدر الواحد (أرشيفات/صيغ ثنائية)


def _iso(t) -> str:
    return _LRI + str(t) + _PDI


def _has_arabic(text: str) -> bool:
    return any("\u0600" <= ch <= "\u06FF" for ch in str(text or ""))


class _BidiDelegate(QStyledItemDelegate):
    """خلية فيها عربي ⇒ اتجاه فقرة RTL (مع بقاء الجدول LTR والمحاذاة يساراً).
    بدونه تُرسم «مطبَّق · 98%» و«خارج النطاق (.txt)» بترتيب مقلوب."""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if _has_arabic(index.data()):
            option.direction = Qt.RightToLeft
            option.displayAlignment = _LEFT


def ext_label(ext: str) -> str:
    """‎.txt‎ ⇒ TXT — النقطة في أول اسم لاتيني داخل نص عربي تُرسم في الجهة الخطأ."""
    return _iso(str(ext or "").lstrip(".").upper() or "—")


def scope_text(p: dict) -> str:
    exts = extensions_of(p)
    if not exts:
        return "كل الملفات"
    return "ملفات " + "، ".join(ext_label(e) for e in exts)


class PatternManagerDialog(QDialog):
    """التوقيع محفوظ: (parent, custom_path, set_status_fn)."""

    COLS = ["الاسم", "النوع", "يُطبَّق على", "على الملف المفتوح"]

    def __init__(self, parent, custom_path, set_status_fn=None, file_path=None):
        super().__init__(parent)
        self.win = parent
        self.custom_path = custom_path
        self._set_status = set_status_fn or (lambda *_: None)
        self.file_path = file_path if file_path is not None else (getattr(parent, "current_file", "") or "")
        self.changed = False
        self._undo = None                      # (index, pattern) لآخر حذف
        self._mode = "light" if getattr(parent, "_ui_mode", "dark") == "light" else "dark"
        self._broken = ""
        self._note = ""
        self._patterns = self._read()
        self.setWindowTitle("الأنماط")
        self.setLayoutDirection(Qt.LeftToRight)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.resize(860, 560)
        self.setMinimumSize(720, 440)
        self._apply_theme()
        self._build()
        self._refresh()

    # ── بيانات ───────────────────────────────────────────────────
    def _read(self):
        try:
            pats, note = read_patterns(self.custom_path)
            self._note = note
            return pats
        except PatternFileError as exc:
            self._broken = str(exc)
            return []

    def _save(self) -> bool:
        if self._broken:
            return False
        try:
            save_patterns(self.custom_path, self._patterns)
        except Exception as exc:
            _swallowed()
            self._show_banner("تعذّر حفظ ملف الأنماط: {}".format(exc))
            return False
        self._note = ""
        self.changed = True
        return True

    def patterns(self):
        return [dict(p) for p in self._patterns]

    # ── بيئة ─────────────────────────────────────────────────────
    def _tok(self, key, default="#8a94a8"):
        try:
            return T.tok(self._mode)[key]
        except Exception:
            _swallowed()
            return default

    def _apply_theme(self):
        if T is None:
            return
        try:
            tk = dict(T.tok(self._mode))
            self.setStyleSheet(T.build_pro_qss(self._mode, write_svg_files(tk)) + """
                QDialog { background: %(bg1)s; }
                QLabel#PTitle { font-size: 14pt; font-weight: 700; background: transparent; }
                QLabel#PSub, QLabel#PDesc { color: %(text3)s; font-size: 9pt; background: transparent; }
                QLabel#PFile { color: %(text2)s; font-size: 9.5pt; background: transparent; }
                QLabel#PEmptyTitle { color: %(text)s; font-size: 13pt; font-weight: 700; background: transparent; }
                QLabel#PEmptyHint { color: %(text3)s; font-size: 9.5pt; background: transparent; }
                QLabel#PBad { color: %(danger)s; font-size: 9pt; background: transparent; }
                QFrame#PCard { background: %(bg2)s; border: 1px solid %(border)s; border-radius: 12px; }
                QFrame#PUndo { background: %(bg3)s; border: 1px solid %(border)s; border-radius: 9px; }
            """ % tk)
        except Exception:
            _swallowed()

    def _label(self, text="", name=None, wrap=False):
        lab = QLabel(text)
        if name:
            lab.setObjectName(name)
        lab.setAlignment(_LEFT)
        lab.setWordWrap(wrap)
        lab.setTextFormat(Qt.PlainText)
        return lab

    def _btn(self, text, icon=None, variant="ghost"):
        b = QPushButton(text)
        b.setProperty("variant", variant)
        b.setFixedHeight(32)
        b.setCursor(Qt.PointingHandCursor)
        if icon and _icon is not None:
            try:
                col = self._tok({"primary": "on_accent", "danger": "danger"}.get(variant, "text2"))
                b.setIcon(_icon(icon, col, 15))
                b.setIconSize(QSize(15, 15))
            except Exception:
                _swallowed()
        return b

    def _ask(self, title, text, buttons, default=0):
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        box.setIcon(QMessageBox.Question)
        btns = [box.addButton(b, QMessageBox.RejectRole if b == "إلغاء" else QMessageBox.AcceptRole)
                for b in buttons]
        box.setDefaultButton(btns[max(0, min(default, len(btns) - 1))])
        box.exec()
        return btns.index(box.clickedButton()) if box.clickedButton() in btns else -1

    # ── البناء ───────────────────────────────────────────────────
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 14)
        root.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(10)
        if _pixmap is not None:
            badge = QLabel()
            badge.setFixedSize(38, 38)
            badge.setAlignment(Qt.AlignCenter)
            try:
                badge.setPixmap(_pixmap("layers", self._tok("accent"), 20))
            except Exception:
                _swallowed()
            badge.setStyleSheet("background:{}; border-radius:10px;".format(self._tok("accent_soft")))
            head.addWidget(badge)
        tb = QVBoxLayout()
        tb.setSpacing(0)
        tb.addWidget(self._label("الأنماط", "PTitle"))
        tb.addWidget(self._label("النمط يعلّم البرنامج أين النص القابل للترجمة في ملفات لعبتك — "
                                 "ويُطبَّق تلقائياً على الملفات التي تطابقه", "PSub"))
        head.addLayout(tb)
        head.addStretch(1)
        root.addLayout(head)

        self.lbl_banner = self._label("", "PBad", wrap=True)
        self.lbl_banner.setVisible(False)
        root.addWidget(self.lbl_banner)

        card = QFrame()
        card.setObjectName("PCard")
        cv = QVBoxLayout(card)
        cv.setContentsMargins(14, 12, 14, 12)
        cv.setSpacing(8)
        self.lbl_file = self._label("", "PFile", wrap=True)
        cv.addWidget(self.lbl_file)

        self.content = QStackedWidget()
        self.content.setObjectName("PatternContent")

        table_page = QWidget()
        table_layout = QVBoxLayout(table_page)
        table_layout.setContentsMargins(0, 0, 0, 0)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(self.COLS)
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setMinimumHeight(200)
        hh = self.tree.header()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        for i in range(1, len(self.COLS)):
            hh.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        self._bidi = _BidiDelegate(self.tree)
        self.tree.setItemDelegate(self._bidi)
        self.tree.itemSelectionChanged.connect(self._on_select)
        self.tree.itemDoubleClicked.connect(lambda *_: self._edit())
        table_layout.addWidget(self.tree)
        self.content.addWidget(table_page)

        empty_page = QWidget()
        empty_layout = QVBoxLayout(empty_page)
        empty_layout.setContentsMargins(24, 20, 24, 20)
        empty_layout.addStretch(1)
        empty_icon = QLabel()
        empty_icon.setAlignment(Qt.AlignCenter)
        if _pixmap is not None:
            try:
                empty_icon.setPixmap(_pixmap("layers", self._tok("accent", "#4f8cff"), 42))
            except Exception:
                _swallowed()
        empty_layout.addWidget(empty_icon)
        self.lbl_empty = self._label("لا توجد أنماط بعد", "PEmptyTitle")
        self.lbl_empty.setAlignment(Qt.AlignCenter)
        empty_layout.addWidget(self.lbl_empty)
        self.lbl_empty_hint = self._label(
            "أنشئ نمطاً جديداً ليعرف البرنامج أين يوجد النص القابل للترجمة في هذا النوع من الملفات.",
            "PEmptyHint", wrap=True)
        self.lbl_empty_hint.setAlignment(Qt.AlignCenter)
        empty_layout.addWidget(self.lbl_empty_hint)
        empty_layout.addStretch(1)
        self.content.addWidget(empty_page)
        cv.addWidget(self.content, 1)

        srow = QHBoxLayout()
        srow.setSpacing(8)
        self.lbl_scope = self._label("النطاق:", "PDesc")
        srow.addWidget(self.lbl_scope)
        self.cmb_scope = QComboBox()
        self.cmb_scope.setMinimumWidth(200)
        self.cmb_scope.setFixedHeight(30)
        self.cmb_scope.activated.connect(self._set_scope)
        srow.addWidget(self.cmb_scope)
        self.lbl_scope_hint = self._label("", "PDesc")
        srow.addWidget(self.lbl_scope_hint, 1)
        cv.addLayout(srow)
        root.addWidget(card, 1)

        # شريط التراجع بعد الحذف
        self.undo_bar = QFrame()
        self.undo_bar.setObjectName("PUndo")
        ub = QHBoxLayout(self.undo_bar)
        ub.setContentsMargins(12, 6, 8, 6)
        self.lbl_undo = self._label("", "PFile")
        ub.addWidget(self.lbl_undo, 1)
        self.btn_undo = self._btn("تراجع", "rotate-ccw")
        self.btn_undo.clicked.connect(self._undo_delete)
        ub.addWidget(self.btn_undo)
        self.undo_bar.setVisible(False)
        root.addWidget(self.undo_bar)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_new = self._btn("نمط جديد…\u200f", "plus", "primary")
        self.btn_new.setToolTip("يفتح المعالج على الملف المفتوح: نصّي أو XML أو JSON")
        self.btn_new.clicked.connect(self._new)
        self.btn_edit = self._btn("تعديل…\u200f", "pen")
        self.btn_edit.clicked.connect(self._edit)
        self.btn_toggle = self._btn("تعطيل", "pause")
        self.btn_toggle.setToolTip("النمط المعطّل لا يُطبَّق على أي ملف، ويبقى محفوظاً")
        self.btn_toggle.clicked.connect(self._toggle)
        self.btn_delete = self._btn("حذف", "trash", "danger")
        self.btn_delete.clicked.connect(self._delete)
        self.btn_import = self._btn("استيراد…\u200f", "download")
        self.btn_import.clicked.connect(self._import)
        self.btn_export = self._btn("تصدير…\u200f", "upload")
        self.btn_export.clicked.connect(self._export)

        # ترتيب بصري عربي: الإجراءات الأساسية يميناً، والاستيراد/التصدير يساراً.
        for b in (self.btn_import, self.btn_export):
            row.addWidget(b)
        row.addStretch(1)
        for b in (self.btn_delete, self.btn_toggle, self.btn_edit, self.btn_new):
            row.addWidget(b)
        root.addLayout(row)

        foot = QHBoxLayout()
        foot.addWidget(self._label("تُحفظ التغييرات فوراً، ويُعاد تحميل الملف المفتوح عند الإغلاق", "PDesc"), 1)
        self.btn_close = self._btn("تم", "check", "primary")
        self.btn_close.setMinimumWidth(100)
        self.btn_close.clicked.connect(self.accept)
        foot.addWidget(self.btn_close)
        root.addLayout(foot)

    # ── عرض ──────────────────────────────────────────────────────
    def _show_banner(self, text):
        self.lbl_banner.setText(text)
        self.lbl_banner.setVisible(bool(text))

    def _file_status(self):
        """{اسم: نص الحالة}، والنمط المطبَّق، ونص سطر الملف."""
        fp = self.file_path
        if not fp or not os.path.exists(fp):
            return {}, None, "لا ملف مفتوح — افتح ملفاً لترى أي نمط يطابقه."
        name = _iso(os.path.basename(fp))
        ext_low = os.path.splitext(fp)[1].lower()
        if ext_low in _NO_CUSTOM_EXTS:
            if ext_low == ".pak":
                from file_handlers.unreal_pak_handler import UnrealPakHandler
                if not UnrealPakHandler.can_handle_content(fp):
                    ext_low = ""
            if ext_low:
                return {}, None, "الملف المفتوح: {} — صيغته لا تستعمل الأنماط المخصصة.".format(name)
        content, sample = read_sample(fp)
        chosen, _ = pick_pattern(self._patterns, fp, content, sample)
        status = {}
        ext = os.path.splitext(fp)[1].lower()
        for p in self._patterns:
            n = p.get("name", "")
            if not is_enabled(p):
                status[n] = "معطّل"
                continue
            if not applies_to(p, fp):
                status[n] = "خارج النطاق ({})".format(ext_label(ext))
                continue
            score, raw = score_pattern(p, fp, content, sample)
            pct = int(round(raw * 100))
            if p is chosen:
                status[n] = "مطبَّق · {}%".format(pct)
            elif score > 0:
                status[n] = "يطابق {}% (نمط آخر أعلى)".format(pct)
            elif raw > 0:
                status[n] = "ضعيف {}%".format(pct)
            else:
                status[n] = "لا يطابق"
        if chosen is not None:
            line = "الملف المفتوح: {} — يُطبَّق عليه «{}»".format(name, _iso(chosen.get("name", "")))
        else:
            line = "الملف المفتوح: {} — لا نمط مخصص يطابقه، يُستعمل الكشف التلقائي".format(name)
        return status, chosen, line

    def _refresh(self, select=None):
        if self._broken:
            self._show_banner("تعذّرت قراءة ملف الأنماط، ولن يُكتب فوقه حتى لا تضيع أنماطك.\n"
                              "أصلحه أو انقله يدوياً: {}\n({})".format(_iso(self.custom_path), self._broken))
        elif self._note:
            self._show_banner(self._note)
        else:
            self._show_banner("")
        cur = select if select is not None else self._selected_index()
        status, chosen, line = self._file_status()
        self.lbl_file.setText(line)
        self.tree.blockSignals(True)
        self.tree.clear()
        muted, ok = QColor(self._tok("text3")), QColor(self._tok("success", "#34d399"))
        for i, p in enumerate(self._patterns):
            n = p.get("name", "")
            it = QTreeWidgetItem([n, KIND_LABELS[kind_of(p)], scope_text(p), status.get(n, "—")])
            it.setData(0, Qt.UserRole, i)
            for c in range(len(self.COLS)):
                it.setTextAlignment(c, _LEFT)
            if not is_enabled(p):
                for c in range(len(self.COLS)):
                    it.setForeground(c, QBrush(muted))
            elif p is chosen:
                it.setForeground(3, QBrush(ok))
            self.tree.addTopLevelItem(it)
        self.tree.blockSignals(False)
        self.content.setCurrentIndex(0 if self._patterns else 1)
        if self._patterns:
            idx = cur if cur is not None and 0 <= cur < len(self._patterns) else 0
            self.tree.setCurrentItem(self.tree.topLevelItem(idx))
        self._on_select()

    def _selected_index(self):
        items = self.tree.selectedItems() if hasattr(self, "tree") else []
        if not items:
            return None
        i = items[0].data(0, Qt.UserRole)
        return i if i is not None and 0 <= i < len(self._patterns) else None

    def _selected(self):
        i = self._selected_index()
        return (i, self._patterns[i]) if i is not None else (None, None)

    def _on_select(self):
        i, p = self._selected()
        locked = bool(self._broken)
        has = p is not None and not locked
        for b in (self.btn_edit, self.btn_toggle, self.btn_delete):
            b.setEnabled(has)
        self.btn_new.setEnabled(not locked)
        self.btn_import.setEnabled(not locked)
        self.btn_export.setEnabled(bool(self._patterns))
        self.btn_toggle.setText("تفعيل" if (p is not None and not is_enabled(p)) else "تعطيل")
        self._fill_scope(p if has else None)

    def _fill_scope(self, p):
        self.cmb_scope.blockSignals(True)
        self.cmb_scope.clear()
        show = p is not None
        for w in (self.lbl_scope, self.cmb_scope, self.lbl_scope_hint):
            w.setVisible(show)
        if not show:
            self.cmb_scope.blockSignals(False)
            return
        exts = extensions_of(p)
        if kind_of(p) != "text":
            self.cmb_scope.addItem(scope_text(p), exts)
            self.cmb_scope.setEnabled(False)
            self.lbl_scope_hint.setText("نطاق الأنماط الهيكلية يحدّده نوع الملف")
        else:
            cur_ext = os.path.splitext(self.file_path or "")[1].lower()
            options = []
            if exts:
                options.append(exts)
            if cur_ext and [cur_ext] not in options:
                options.append([cur_ext])
            options.append([])
            for o in options:
                self.cmb_scope.addItem(scope_text({"extensions": o}) + (" فقط" if o else ""), o)
            self.cmb_scope.setCurrentIndex(0)
            self.cmb_scope.setEnabled(True)
            self.lbl_scope_hint.setText("«كل الملفات» قد يطبّقه على ملفات لعبة أخرى تشبهه")
        self.cmb_scope.blockSignals(False)

    # ── أفعال ────────────────────────────────────────────────────
    def _set_scope(self, index):
        i, p = self._selected()
        if p is None or kind_of(p) != "text":
            return
        exts = list(self.cmb_scope.itemData(index) or [])
        if exts == extensions_of(p):
            return
        p["extensions"] = exts
        if self._save():
            self._set_status("نطاق «{}»: {}".format(p.get("name", ""), scope_text(p)))
        self._refresh(i)

    def _toggle(self):
        i, p = self._selected()
        if p is None:
            return
        if is_enabled(p):
            p["enabled"] = False
        else:
            p.pop("enabled", None)
        if self._save():
            self._set_status("{} النمط «{}»".format("فُعّل" if is_enabled(p) else "عُطّل", p.get("name", "")))
        self._refresh(i)

    def _delete(self):
        i, p = self._selected()
        if p is None:
            return
        self._patterns.pop(i)
        if not self._save():
            self._patterns.insert(i, p)
            return
        self._undo = (i, p)
        self.lbl_undo.setText("حُذف النمط «{}»".format(_iso(p.get("name", ""))))
        self.undo_bar.setVisible(True)
        self._refresh(min(i, len(self._patterns) - 1) if self._patterns else None)

    def _undo_delete(self):
        if not self._undo:
            return
        i, p = self._undo
        self._undo = None
        names = {x.get("name") for x in self._patterns}
        if p.get("name") in names:          # أُنشئ نمط بنفس الاسم بعد الحذف
            p = dict(p, name=p.get("name", "") + " (مستعاد)")
        self._patterns.insert(min(i, len(self._patterns)), p)
        self.undo_bar.setVisible(False)
        if self._save():
            self._set_status("استُعيد النمط «{}»".format(p.get("name", "")))
        self._refresh(min(i, len(self._patterns) - 1))

    def _wizard(self, initial=None):
        def on_saved(pattern):
            self._patterns = self._read()
            self.changed = True
            self._set_status("حُفظ النمط «{}»".format(pattern.get("name", "")))
        from ui.simple_wizard import SimplePatternWizard
        kw = {"initial_pattern": dict(initial)} if initial else {}
        wiz = SimplePatternWizard(parent=self, file_path=self.file_path or "", on_save_callback=on_saved, **kw)
        try:
            wiz.exec()
            name = (getattr(wiz, "saved_pattern", None) or {}).get("name")
        finally:
            _dispose_dialog(wiz)
        idx = next((k for k, x in enumerate(self._patterns) if x.get("name") == name), None)
        self._refresh(idx)

    def _new(self):
        self._wizard()

    def _edit(self):
        i, p = self._selected()
        if p is None or self._broken:
            return
        self._wizard(p)

    def _export(self):
        if not self._patterns:
            return
        path, _ = QFileDialog.getSaveFileName(self, "تصدير الأنماط", "custom_patterns_export.json",
                                              "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"patterns": self._patterns}, fh, ensure_ascii=False, indent=2)
        except Exception as exc:
            _swallowed()
            self._show_banner("تعذّر التصدير: {}".format(exc))
            return
        self._set_status("صُدّر {:,} نمط إلى {}".format(len(self._patterns), os.path.basename(path)))

    @staticmethod
    def _valid(p) -> bool:
        if not isinstance(p, dict) or not p.get("name"):
            return False
        k = kind_of(p)
        if k == "xml":
            return bool(p.get("record"))
        if k == "json":
            return bool(p.get("translate"))
        if k == "jsonp":
            return bool(p.get("targets"))
        if k == "binary":
            return isinstance(p.get("format"), dict)
        if not p.get("detect"):
            return False
        from utils.wizard_helpers import text_pattern_problem
        return not text_pattern_problem(p)       # تعبير غير صالح/بلا مجموعة نص لا يُستورد

    def _import(self, path=None):
        if self._broken:
            return
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "استيراد الأنماط", "", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception as exc:
            _swallowed()
            self._show_banner("الملف ليس JSON صالحاً: {}".format(exc))
            return
        items = data if isinstance(data, list) else (data.get("patterns", []) if isinstance(data, dict) else [])
        valid = [dict(p) for p in items if self._valid(p)]
        invalid = len(items) - len(valid)
        if not valid:
            self._show_banner("لم يُعثر على أنماط صالحة في الملف.")
            return
        existing = {p.get("name") for p in self._patterns}
        dup = [p["name"] for p in valid if p["name"] in existing]
        if dup:
            shown = "، ".join("«{}»".format(n) for n in dup[:6]) + ("…" if len(dup) > 6 else "")
            r = self._ask("أنماط موجودة", "هذه الأنماط موجودة بالفعل:\n{}".format(shown),
                          ["استبدال الموجود", "تجاهل المكرر", "إلغاء"], 1)
            if r == 0:
                self._patterns = [p for p in self._patterns if p.get("name") not in set(dup)]
            elif r == 1:
                valid = [p for p in valid if p["name"] not in existing]
            else:
                return
        self._patterns.extend(valid)
        if self._save():
            msg = "استُورد {:,} نمط".format(len(valid))
            if invalid:
                msg += " · تُجوهل {:,} غير صالح".format(invalid)
            self._set_status(msg)
        self._refresh()
