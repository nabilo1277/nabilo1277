#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""نافذة «إضافة إلى القاموس» (قائمة الزر الأيمن على الجدول)."""

from __future__ import annotations

from utils.errors import swallowed as _swallowed
from utils.glossary_helpers import (
    _AR_RE,
    _clean_text,
    _strip_punct,
    apply_term,
    leftover_count,
)

import re
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui.glossary_widgets import _LEFT, theme_mode_for, theme_token

try:
    from ui import pro_theme as T
    from ui.pro_icons import icon as _icon, pixmap as _pixmap, write_svg_files
except Exception:  # pragma: no cover
    _swallowed()
    T = None
    _icon = _pixmap = write_svg_files = None


class AddTermDialog(QDialog):
    """نافذة صغيرة: «إضافة إلى القاموس» — اقتراحات من السطر + الأصل + الترجمة + تطبيق فوري."""

    def __init__(self, parent=None, glossary=None, entries=None, src="", tgt="",
                 candidates=None, row_pairs=None):
        super().__init__(parent)
        if glossary is None:
            from translation_engine.glossary import get_glossary
            glossary = get_glossary()
        self.glossary = glossary
        self.entries = entries if entries is not None else []
        self.row_pairs = row_pairs or []          # [(الأصل، الترجمة)] للأسطر المحددة — لاقتراح الترجمة
        self.applied: List[int] = []
        self.added: Optional[tuple] = None
        self._scan_cache: Dict[Tuple[int, str], Tuple[int, int]] = {}
        self._scan_timer = QTimer(self)
        self._scan_timer.setSingleShot(True)
        self._scan_timer.setInterval(200)
        self._scan_timer.timeout.connect(self._run_deferred_scan)
        self._mode = theme_mode_for(self)
        self.setWindowTitle("إضافة إلى القاموس")
        self.setLayoutDirection(Qt.LeftToRight)
        self.setMinimumWidth(560)
        self._apply_theme()
        self._build(candidates or [])
        self.src_entry.setText(src)
        if tgt:
            self.tgt_entry.setText(tgt)
        elif src:
            self._prefill_target(src)
        self._update()
        (self.tgt_entry if src and not self.tgt_entry.text() else self.src_entry).setFocus()

    def _theme_mode(self) -> str:
        return theme_mode_for(self)

    def _tok(self, key, default="#8a94a8"):
        return theme_token(self._mode, key, default)

    def _apply_theme(self):
        if T is None:
            return
        try:
            tk = dict(T.tok(self._mode))
            self.setStyleSheet(T.build_pro_qss(self._mode, write_svg_files(tk)) + """
                QDialog { background: %(bg1)s; }
                QLabel#GTitle { font-size: 13pt; font-weight: 700; background: transparent; }
                QLabel#GSub { color: %(text2)s; background: transparent; }
                QLineEdit { min-height: 34px; }
                QPushButton#Chip { background: %(bg3)s; color: %(text)s; border: 1px solid %(border2)s;
                                   border-radius: 13px; padding: 3px 12px; font-weight: 500; }
                QPushButton#Chip:hover { border-color: %(accent)s; }
                QPushButton#Chip:checked { background: %(accent_soft)s; color: %(accent)s;
                                           border-color: %(accent_line)s; font-weight: 600; }
                QLabel#AddHint { font-size: 8.5pt; background: transparent; }
            """ % tk)
        except Exception:
            _swallowed()

    def _build(self, candidates):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(10)
        if _pixmap is not None:
            b = QLabel()
            b.setFixedSize(34, 34)
            b.setAlignment(Qt.AlignCenter)
            b.setPixmap(_pixmap("book", self._tok("warning"), 18))
            b.setStyleSheet("background:{}; border-radius:9px;".format(self._tok("warning_soft")))
            head.addWidget(b)
        col = QVBoxLayout()
        col.setSpacing(0)
        t = QLabel("إضافة إلى القاموس")
        t.setObjectName("GTitle")
        t.setAlignment(_LEFT)
        st = QLabel("سيُفرض هذا المصطلح على كل ترجمة قادمة")
        st.setObjectName("GSub")
        st.setAlignment(_LEFT)
        col.addWidget(t)
        col.addWidget(st)
        head.addLayout(col, 1)
        root.addLayout(head)

        self.chips: List[QPushButton] = []
        if candidates:
            cap = QLabel("اقتراحات من السطر المحدد")
            cap.setObjectName("SectionLabel")
            cap.setAlignment(_LEFT)
            root.addWidget(cap)
            wrap = QWidget()
            g = QGridLayout(wrap)
            g.setContentsMargins(0, 0, 0, 0)
            g.setHorizontalSpacing(6)
            g.setVerticalSpacing(6)
            for i, c in enumerate(candidates):
                chip = QPushButton(c)
                chip.setObjectName("Chip")
                chip.setCheckable(True)
                chip.setCursor(Qt.PointingHandCursor)
                chip.setFixedHeight(28)
                chip.clicked.connect(lambda _c=False, w=c: self.pick(w))
                g.addWidget(chip, i // 4, i % 4)
                self.chips.append(chip)
            g.setColumnStretch(4, 1)
            root.addWidget(wrap)

        form = QHBoxLayout()
        form.setSpacing(8)
        self.src_entry = QLineEdit()
        self.src_entry.setPlaceholderText("المصطلح الأصلي")
        self.src_entry.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute)
        arrow = QLabel()
        if _pixmap is not None:
            arrow.setPixmap(_pixmap("chevron-right", self._tok("text3"), 16))
        arrow.setStyleSheet("background:transparent;")
        self.tgt_entry = QLineEdit()
        self.tgt_entry.setPlaceholderText("الترجمة العربية الثابتة")
        form.addWidget(self.src_entry, 1)
        form.addWidget(arrow)
        form.addWidget(self.tgt_entry, 1)
        root.addLayout(form)
        self.lbl_hint = QLabel(" ")
        self.lbl_hint.setObjectName("AddHint")
        self.lbl_hint.setAlignment(_LEFT)
        root.addWidget(self.lbl_hint)

        self.chk_apply = QCheckBox()
        self.chk_apply.setChecked(True)
        root.addWidget(self.chk_apply)

        foot = QHBoxLayout()
        foot.addStretch()
        self.btn_cancel = QPushButton("إلغاء")
        self.btn_cancel.setProperty("variant", "ghost")
        self.btn_cancel.setFixedHeight(34)
        self.btn_cancel.setMinimumWidth(90)
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_ok = QPushButton("إضافة")
        self.btn_ok.setProperty("variant", "primary")
        self.btn_ok.setFixedHeight(34)
        self.btn_ok.setMinimumWidth(120)
        self.btn_ok.setDefault(True)
        if _icon is not None:
            self.btn_ok.setIcon(_icon("plus", self._tok("on_accent"), 16, disabled_color=self._tok("text3")))
        self.btn_ok.clicked.connect(self.commit)
        foot.addWidget(self.btn_cancel)
        foot.addWidget(self.btn_ok)
        root.addLayout(foot)

        self.src_entry.textChanged.connect(self._update)
        self.tgt_entry.textChanged.connect(self._update)
        self.src_entry.returnPressed.connect(self.tgt_entry.setFocus)
        self.tgt_entry.returnPressed.connect(self.commit)

    # ── منطق ─────────────────────────────────────────────────────
    def _find_key(self, src):
        low = (src or "").strip().lower()
        for k in self.glossary.get_all():
            if k.lower() == low:
                return k
        return None

    def _prefill_target(self, src):
        """إن كان المصطلح هو السطر كاملاً وللسطر ترجمة ⇒ اقترحها؛ وإن كان في القاموس ⇒ ترجمته الحالية."""
        key = self._find_key(src)
        if key:
            self.tgt_entry.setText(self.glossary.get_all()[key])
            return
        for o, tr in self.row_pairs:
            if (_strip_punct(_clean_text(o)).lower() == src.strip().lower() and tr and _AR_RE.search(tr)
                    and not re.search(r"[A-Za-z]", _clean_text(tr))):
                self.tgt_entry.setText(_strip_punct(tr))
                return
        self.tgt_entry.clear()

    def pick(self, word):
        for c in self.chips:
            c.setChecked(c.text() == word)
        self.src_entry.setText(word)
        self._prefill_target(word)
        self.tgt_entry.setFocus()
        self.tgt_entry.selectAll()

    def _hint(self, text, key="text3"):
        self.lbl_hint.setText(text)
        self.lbl_hint.setStyleSheet("color:{}; background:transparent;".format(self._tok(key)))

    def _scan_src_counts(self, src: str) -> Tuple[int, int]:
        key = (len(self.entries), src.lower())
        if key in self._scan_cache:
            return self._scan_cache[key]
        src_low = src.lower()
        pat = re.compile(r"\b" + re.escape(src) + r"\b", re.IGNORECASE)
        n = 0
        for e in self.entries:
            v = str(e.get("value", "") or "")
            if src_low in v.lower() and pat.search(v):
                n += 1
        n_left = leftover_count(self.entries, src)
        if len(self._scan_cache) > 256:
            self._scan_cache.clear()
        self._scan_cache[key] = (n, n_left)
        return n, n_left

    def _apply_leftover_ui(self, src: str, tgt: str, n_left: int):
        self.chk_apply.setVisible(n_left > 0)
        if n_left == 1:
            phrase = "سطراً مترجماً واحداً بقي فيه"
        elif n_left == 2:
            phrase = "سطرين مترجمين بقي فيهما"
        elif 3 <= n_left <= 10:
            phrase = "{} أسطر مترجمة بقي فيها".format(n_left)
        else:
            phrase = "{:,} سطراً مترجماً بقي فيها".format(n_left)
        self.chk_apply.setText("صحّح الآن {} المصطلح بالإنجليزية".format(phrase))
        self.chk_apply.setToolTip("يستبدل «{}» بـ «{}» في الترجمات — Ctrl+Z للتراجع".format(src, tgt or "…"))

    def _run_deferred_scan(self):
        src = self.src_entry.text().strip()
        tgt = self.tgt_entry.text().strip()
        if not src or not self.entries:
            return
        n, n_left = self._scan_src_counts(src)
        key = self._find_key(src)
        if not key and not (tgt and src.lower() == tgt.lower()) and not (tgt and not _AR_RE.search(tgt)):
            self._hint("يظهر في {:,} سطر من الملف".format(n) if n else "لا يظهر في الملف المفتوح",
                       "accent" if n else "text3")
        self._apply_leftover_ui(src, tgt, n_left)

    def _update(self, *_):
        self._scan_timer.stop()
        src = self.src_entry.text().strip()
        tgt = self.tgt_entry.text().strip()
        for c in self.chips:
            c.setChecked(c.text().lower() == src.lower())
        key = self._find_key(src) if src else None
        self.btn_ok.setText("تحديث" if key else "إضافة")
        ok = bool(src and tgt and src.lower() != tgt.lower())
        self.btn_ok.setEnabled(ok)

        cache_key = (len(self.entries), src.lower()) if src else None
        fast_path = (not src) or (not self.entries) or (len(self.entries) <= 3000) or (cache_key in self._scan_cache)
        n_hits, n_left = self._scan_src_counts(src) if (src and self.entries and fast_path) else (0, 0)

        if key:
            self._hint("موجود في القاموس: {} ← {} — سيُحدَّث".format(key, self.glossary.get_all()[key]), "warning")
        elif src and tgt and src.lower() == tgt.lower():
            self._hint("الترجمة مطابقة للأصل", "danger")
        elif tgt and not _AR_RE.search(tgt):
            self._hint("تنبيه: الترجمة لا تحتوي حروفاً عربية", "warning")
        elif src and self.entries:
            if fast_path:
                self._hint("يظهر في {:,} سطر من الملف".format(n_hits) if n_hits else "لا يظهر في الملف المفتوح",
                           "accent" if n_hits else "text3")
            else:
                self._hint("جارٍ عدّ الظهور في الملف…", "text3")
        else:
            self._hint("اختر اقتراحاً أو اكتب المصطلح، ثم ترجمته")

        if src and self.entries and not fast_path:
            self._scan_timer.start()
            self.chk_apply.setVisible(False)
        else:
            self._apply_leftover_ui(src, tgt, n_left)

    def commit(self):
        src = self.src_entry.text().strip()
        tgt = self.tgt_entry.text().strip()
        if not (src and tgt and src.lower() != tgt.lower()):
            return False
        old = self._find_key(src)
        if old is not None and old != src:
            self.glossary.remove(old)
        if not self.glossary.add(src, tgt):
            return False
        self.added = (src, tgt, old is not None)
        if not self.chk_apply.isHidden() and self.chk_apply.isChecked() and self.entries:
            w = self.parent()
            while w is not None and not hasattr(w, "_push_undo"):
                w = w.parent()
            if w is not None and leftover_count(self.entries, src):
                try:
                    w._push_undo("القاموس — " + src)
                except Exception:
                    _swallowed()
            self.applied = apply_term(self.entries, src, tgt)
        self.accept()
        return True
