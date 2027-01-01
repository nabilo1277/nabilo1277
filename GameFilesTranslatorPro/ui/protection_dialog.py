#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
«ما لا يُترجم» — بديل «مدير الحماية» القديم (عربي، بأقسام، بنفس الإعدادات المحفوظة).

  كلمات لا تُترجم   أسماء الشخصيات والأماكن… تبقى كما هي مع كل المزوّدين (Google أيضاً)
                     ← custom_protection.json › words
  أسطر تُتخطّى       يبدأ النص بـ… (config.skip_prefixes) · يبدأ المفتاح بـ… (config.skip_key_prefixes)
  متقدم              قواعد Regex مخصصة ← custom_protection.json › patterns (وتصبح رموزاً مقفلة)

الرموز والمتغيرات ({0}، <b>، %s، \\n …) محمية تلقائياً دون أي إعداد.
التغييرات تُحفظ فوراً (كما في النافذة القديمة).
"""

from __future__ import annotations

import re
import weakref

from utils.errors import swallowed as _swallowed

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QPushButton, QScrollArea, QStackedWidget,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)
from ui.qt_lifecycle import (
    install_app_shutdown_hooks as _install_shutdown_hooks,
    safe_disconnect as _safe_disconnect,
)

try:
    from ui import pro_theme as T
    from ui.pro_icons import icon as _icon, pixmap as _pixmap, write_svg_files
except Exception:  # pragma: no cover
    _swallowed()
    T = None
    _icon = _pixmap = write_svg_files = None

_LEFT = Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter
_LRI, _PDI = "\u2066", "\u2069"
_COUNT_BUDGET = 3_000_000          # حدّ عمليات العدّ في الملف (كلمات × أسطر) حتى لا تتجمّد النافذة
SAMPLE = "Hero {player} has $gold=100 and HP:500 <color=#FF0000>red</color> [ICON_SWORD]"

SEC_WORDS, SEC_SKIP, SEC_ADVANCED = "words", "skip", "advanced"


def _iso(t) -> str:
    return _LRI + str(t) + _PDI


def split_words(text: str):
    """«Geralt، Ciri, Novigrad» ⇒ ['Geralt', 'Ciri', 'Novigrad']."""
    return [w.strip() for w in re.split(r"[,\u060C\n]", text or "") if w.strip()]


class ProtectionManagerDialog(QDialog):
    """اسم الكلاس محفوظ للتوافق (main_window يستورده من ui.dialogs)."""

    def __init__(self, parent, protector, config=None):
        super().__init__(parent)
        self.win = parent
        self.protector = protector
        self.config = config
        self._tearing_down = False
        self._nav_handler = None
        self._mode = "light" if getattr(parent, "_ui_mode", "dark") == "light" else "dark"
        self.setWindowTitle("ما لا يُترجم")
        self.setLayoutDirection(Qt.LeftToRight)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.resize(860, 620)
        self.setMinimumSize(720, 480)
        self._sections = []
        _install_shutdown_hooks()
        self._apply_theme()
        self._build()
        self._refresh_all()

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
                QLabel#PPage { font-size: 12pt; font-weight: 700; background: transparent; }
                QLabel#PCardTitle { font-weight: 700; font-size: 10.5pt; background: transparent; color: %(text)s; }
                QLabel#PHint { color: %(accent)s; font-size: 9pt; background: transparent; }
                QLabel#PBad { color: %(danger)s; font-size: 9pt; background: transparent; }
                QLabel#POk { color: %(success)s; font-size: 9pt; background: transparent; }
                QFrame#PCard { background: %(bg2)s; border: 1px solid %(border)s; border-radius: 12px; }
                QListWidget#PNav { background: transparent; border: none; outline: none; }
                QListWidget#PNav::item { padding: 9px 10px; border-radius: 9px; color: %(text2)s; margin: 1px 0; }
                QListWidget#PNav::item:hover { background: %(bg3)s; }
                QListWidget#PNav::item:selected { background: %(accent_soft)s; color: %(accent)s; font-weight: 600; }
                QScrollArea#PScroll { background: transparent; border: none; }
                QWidget#PPageBody { background: transparent; }
            """ % tk)
        except Exception:
            _swallowed()

    # ── عناصر ────────────────────────────────────────────────────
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

    def _edit(self, placeholder, mono=False):
        e = QLineEdit()
        e.setPlaceholderText(placeholder)
        e.setFixedHeight(32)
        if mono:
            e.setStyleSheet("font-family: Consolas, 'JetBrains Mono', monospace;")
        return e

    def _card(self, title, desc=""):
        card = QFrame()
        card.setObjectName("PCard")
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 12, 16, 14)
        v.setSpacing(8)
        v.addWidget(self._label(title, "PCardTitle"))
        if desc:
            v.addWidget(self._label(desc, "PDesc", wrap=True))
        return card, v

    def _tree(self, headers, height=200):
        t = QTreeWidget()
        t.setHeaderLabels(headers)
        t.setRootIsDecorated(False)
        t.setAlternatingRowColors(True)
        t.setSelectionMode(QAbstractItemView.ExtendedSelection)
        t.setMinimumHeight(height)
        t.header().setStretchLastSection(False)
        t.header().setSectionResizeMode(0, QHeaderView.Stretch)
        for i in range(1, len(headers)):
            t.header().setSectionResizeMode(i, QHeaderView.ResizeToContents)
        return t

    def _page(self, sid, title, icon):
        scroll = QScrollArea(self.stack)
        scroll.setObjectName("PScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget(scroll)
        body.setObjectName("PPageBody")
        v = QVBoxLayout(body)
        v.setContentsMargins(4, 0, 10, 8)
        v.setSpacing(12)
        v.addWidget(self._label(title, "PPage"))
        scroll.setWidget(body)
        self.stack.addWidget(scroll)
        it = QListWidgetItem(title)
        if _icon is not None:
            try:
                it.setIcon(_icon(icon, self._tok("text2"), 16))
            except Exception:
                _swallowed()
        self.nav.addItem(it)
        self._sections.append(sid)
        return v

    # ── البناء ───────────────────────────────────────────────────
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 14)
        root.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(10)
        if _pixmap is not None:
            badge = QLabel(self)
            badge.setFixedSize(38, 38)
            badge.setAlignment(Qt.AlignCenter)
            badge.setPixmap(_pixmap("shield", self._tok("accent"), 20))
            badge.setStyleSheet("background:{}; border-radius:10px;".format(self._tok("accent_soft")))
            head.addWidget(badge)
        tb = QVBoxLayout()
        tb.setSpacing(0)
        tb.addWidget(self._label("ما لا يُترجم", "PTitle"))
        tb.addWidget(self._label("الرموز والمتغيرات مثل {} و{} محمية تلقائياً — هنا تضيف ما تريد أن يبقى كما هو"
                                 .format(_iso("{0}"), _iso("<b>")), "PSub"))
        head.addLayout(tb)
        head.addStretch(1)
        root.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(14)
        self.nav = QListWidget(self)
        self.nav.setObjectName("PNav")
        self.nav.setFixedWidth(180)
        self.nav.setIconSize(QSize(16, 16))
        body.addWidget(self.nav)
        self.stack = QStackedWidget(self)
        body.addWidget(self.stack, 1)
        root.addLayout(body, 1)

        self._build_words()
        self._build_skip()
        self._build_advanced()
        wself = weakref.ref(self)

        def _on_nav_row_changed(row, ref=wself):
            dlg = ref()
            if dlg is None or dlg._tearing_down:
                return
            stack = getattr(dlg, "stack", None)
            if stack is not None and 0 <= row < stack.count():
                stack.setCurrentIndex(row)

        self._nav_handler = _on_nav_row_changed
        self.nav.currentRowChanged.connect(_on_nav_row_changed)
        self.nav.setCurrentRow(0)

        foot = QHBoxLayout()
        self.lbl_summary = self._label("", "PDesc")
        foot.addWidget(self.lbl_summary, 1)
        foot.addWidget(self._label("تُحفظ التغييرات فوراً", "PDesc"))
        self.btn_close = self._btn("تم", "check", "primary")
        self.btn_close.setMinimumWidth(100)
        self.btn_close.clicked.connect(self.accept)
        foot.addWidget(self.btn_close)
        root.addLayout(foot)

    def _build_words(self):
        v = self._page(SEC_WORDS, "كلمات لا تُترجم", "shield")
        card, cv = self._card(
            "تبقى كما هي في الترجمة",
            "مع كل المزوّدين، حتى Google. مثل أسماء الشخصيات والأماكن والعلامات التجارية.")
        r = QHBoxLayout()
        r.setSpacing(8)
        self.ed_word = self._edit("اكتب كلمة، أو عدة كلمات بينها فاصلة — مثال: Geralt, Novigrad")
        self.ed_word.returnPressed.connect(self._add_words)
        r.addWidget(self.ed_word, 1)
        self.btn_add_word = self._btn("إضافة", "plus", "primary")
        self.btn_add_word.clicked.connect(self._add_words)
        r.addWidget(self.btn_add_word)
        cv.addLayout(r)
        self.lbl_word_msg = self._label("", "PHint")
        cv.addWidget(self.lbl_word_msg)
        self.ed_word_filter = self._edit("بحث في القائمة…")
        self.ed_word_filter.textChanged.connect(self._filter_words)
        cv.addWidget(self.ed_word_filter)
        self.tree_words = self._tree(["الكلمة", "في الملف الحالي"], 220)
        cv.addWidget(self.tree_words, 1)
        r = QHBoxLayout()
        r.setSpacing(8)
        self.btn_del_word = self._btn("حذف المحدد", "trash", "danger")
        self.btn_del_word.clicked.connect(self._remove_words)
        r.addWidget(self.btn_del_word)
        r.addStretch(1)
        self.btn_import_words = self._btn("استيراد", "download")
        self.btn_import_words.clicked.connect(self._import_words)
        r.addWidget(self.btn_import_words)
        self.btn_export_words = self._btn("تصدير", "upload")
        self.btn_export_words.clicked.connect(self._export_words)
        r.addWidget(self.btn_export_words)
        cv.addLayout(r)
        v.addWidget(card, 1)

    def _prefix_card(self, title, desc, placeholder, attr):
        card, cv = self._card(title, desc)
        r = QHBoxLayout()
        r.setSpacing(8)
        ed = self._edit(placeholder, mono=True)
        r.addWidget(ed, 1)
        add = self._btn("إضافة", "plus", "primary")
        r.addWidget(add)
        cv.addLayout(r)
        tree = self._tree(["البادئة", "في الملف الحالي"], 110)
        cv.addWidget(tree)
        r = QHBoxLayout()
        rem = self._btn("حذف المحدد", "trash", "danger")
        r.addWidget(rem)
        r.addStretch(1)
        cv.addLayout(r)
        wself = weakref.ref(self)

        def _add(ref=wself, a=attr):
            dlg = ref()
            if dlg is not None and not dlg._tearing_down:
                dlg._add_prefix(a)

        def _rem(ref=wself, a=attr):
            dlg = ref()
            if dlg is not None and not dlg._tearing_down:
                dlg._remove_prefixes(a)

        ed.returnPressed.connect(_add)
        add.clicked.connect(_add)
        rem.clicked.connect(_rem)
        return card, ed, tree

    def _build_skip(self):
        v = self._page(SEC_SKIP, "أسطر تُتخطّى", "skip")
        v.addWidget(self._label("تُنسخ هذه الأسطر كما هي دون ترجمة — للنصوص التقنية التي لا يراها اللاعب.",
                                "PDesc", wrap=True))
        card, self.ed_pfx, self.tree_pfx = self._prefix_card(
            "يبدأ النص بـ…", "مثال: DEBUG أو // أو [DEV]", "DEBUG", "skip_prefixes")
        v.addWidget(card)
        card, self.ed_kpx, self.tree_kpx = self._prefix_card(
            "يبدأ المفتاح بـ…", "مثال: UI/ أو debug_ — كل المفاتيح التي تبدأ بها تُتخطّى.",
            "debug_", "skip_key_prefixes")
        v.addWidget(card)

        card, cv = self._card("جرّب", "اكتب نص سطر أو مفتاحه لترى هل سيُتخطّى.")
        self.ed_try = self._edit("DEBUG Player spawned", mono=True)
        self.ed_try.textChanged.connect(self._try_skip)
        cv.addWidget(self.ed_try)
        self.lbl_try = self._label("", "PDesc")
        cv.addWidget(self.lbl_try)
        v.addWidget(card)
        v.addStretch(1)

    def _build_advanced(self):
        v = self._page(SEC_ADVANCED, "متقدم", "code")
        card, cv = self._card(
            "قواعد حماية مخصصة (Regex)",
            "للمحترفين فقط: رموز خاصة بلعبتك لا يعرفها البرنامج. ما يطابق القاعدة لا يُترجم، "
            "ويظهر كرمز مقفل في المحرر.")
        r = QHBoxLayout()
        r.setSpacing(8)
        self.ed_pat = self._edit(r"\[ICON_[A-Z_]+\]", mono=True)
        self.ed_pat.textChanged.connect(self._test_pattern)
        self.ed_pat.returnPressed.connect(self._add_pattern)
        r.addWidget(self.ed_pat, 1)
        self.btn_add_pat = self._btn("إضافة", "plus", "primary")
        self.btn_add_pat.clicked.connect(self._add_pattern)
        r.addWidget(self.btn_add_pat)
        cv.addLayout(r)
        self.ed_sample = self._edit("نص للتجربة", mono=True)
        self.ed_sample.setText(SAMPLE)
        self.ed_sample.setCursorPosition(0)
        self.ed_sample.textChanged.connect(self._test_pattern)
        cv.addWidget(self.ed_sample)
        self.lbl_pat = self._label("", "PDesc", wrap=True)
        cv.addWidget(self.lbl_pat)
        self.tree_pat = self._tree(["القاعدة", "الوصف"], 200)
        cv.addWidget(self.tree_pat, 1)
        r = QHBoxLayout()
        self.btn_del_pat = self._btn("حذف المحدد", "trash", "danger")
        self.btn_del_pat.clicked.connect(self._remove_patterns)
        r.addWidget(self.btn_del_pat)
        r.addStretch(1)
        cv.addLayout(r)
        v.addWidget(card, 1)

    # ── بيانات ───────────────────────────────────────────────────
    def _entries(self):
        return list(getattr(self.win, "entries", None) or [])

    def _get_list(self, attr):
        if self.config is None:
            return []
        return [str(p) for p in (self.config.get(attr, []) or []) if str(p)]

    def _set_list(self, attr, values):
        if self.config is None:
            return
        self.config.set(attr, list(values))
        try:
            self.config.save()
        except Exception:
            _swallowed()

    def _count_in_file(self, needles, where):
        """{needle: عدد الأسطر} أو None إن كان الملف كبيراً جداً للعدّ السريع."""
        entries = self._entries()
        if not entries or not needles:
            return {}
        if len(needles) * len(entries) > _COUNT_BUDGET:
            return None
        out = {}
        for n in needles:
            if where == "word":
                out[n] = sum(1 for e in entries if n in str(e.get("value", "") or ""))
            elif where == "text":
                out[n] = sum(1 for e in entries if str(e.get("value", "") or "").lstrip().startswith(n))
            else:
                out[n] = sum(1 for e in entries if str(e.get("key", "") or "").startswith(n))
        return out

    @staticmethod
    def _count_text(counts, n):
        if counts is None:
            return "—"
        c = counts.get(n)
        if c is None:
            return ""
        return "في {:,} سطر".format(c) if c else "لا يوجد"

    def _refresh_all(self):
        self._refresh_words()
        self._refresh_prefixes("skip_prefixes")
        self._refresh_prefixes("skip_key_prefixes")
        self._refresh_patterns()
        self._try_skip()
        self._test_pattern()

    def _refresh_summary(self):
        w = len(self.protector.get_custom_words())
        p = len(self.protector.get_custom_patterns())
        s = len(self._get_list("skip_prefixes")) + len(self._get_list("skip_key_prefixes"))
        self.lbl_summary.setText("{} كلمة · {} بادئة تخطٍّ · {} قاعدة مخصصة".format(w, s, p))

    # كلمات
    def _refresh_words(self):
        words = self.protector.get_custom_words()
        counts = self._count_in_file(words, "word")
        self.tree_words.clear()
        for w in words:
            it = QTreeWidgetItem([w, self._count_text(counts, w)])
            it.setData(0, Qt.UserRole, w)
            self.tree_words.addTopLevelItem(it)
        self._filter_words()
        self._refresh_summary()

    def _filter_words(self, *_):
        q = self.ed_word_filter.text().strip().lower()
        for i in range(self.tree_words.topLevelItemCount()):
            it = self.tree_words.topLevelItem(i)
            it.setHidden(bool(q) and q not in it.text(0).lower())

    def _add_words(self):
        words = split_words(self.ed_word.text())
        if not words:
            return
        added = [w for w in words if self.protector.add_custom_word(w)]
        dup = len(words) - len(added)
        self.ed_word.clear()
        self._refresh_words()
        msg = "أُضيفت {} كلمة".format(len(added)) if added else ""
        if dup:
            msg += (" · " if msg else "") + "{} موجودة من قبل".format(dup)
        self.lbl_word_msg.setText(msg)

    def _remove_words(self):
        items = self.tree_words.selectedItems()
        for it in items:
            self.protector.remove_custom_word(it.data(0, Qt.UserRole))
        if items:
            self.lbl_word_msg.setText("حُذفت {} كلمة".format(len(items)))
        self._refresh_words()

    def _import_words(self):
        path, _ = QFileDialog.getOpenFileName(self, "استيراد كلمات", "", "ملفات نصية (*.txt);;الكل (*.*)")
        if path:
            n = self.protector.import_words_from_file(path)
            self._refresh_words()
            err = getattr(self.protector, "last_error", "")
            self.lbl_word_msg.setText("تعذّرت قراءة الملف — {}".format(err) if err and not n
                                      else "استُوردت {} كلمة".format(n))

    def _export_words(self):
        path, _ = QFileDialog.getSaveFileName(self, "تصدير الكلمات", "protected_words.txt", "ملفات نصية (*.txt)")
        if path:
            ok = self.protector.export_words_to_file(path)
            self.lbl_word_msg.setText("صُدّرت القائمة" if ok else
                                      "تعذّر التصدير — {}".format(getattr(self.protector, "last_error", "")))

    # بادئات
    def _widgets_for(self, attr):
        return (self.ed_pfx, self.tree_pfx) if attr == "skip_prefixes" else (self.ed_kpx, self.tree_kpx)

    def _refresh_prefixes(self, attr):
        _ed, tree = self._widgets_for(attr)
        vals = self._get_list(attr)
        counts = self._count_in_file(vals, "text" if attr == "skip_prefixes" else "key")
        tree.clear()
        for p in vals:
            it = QTreeWidgetItem([p, self._count_text(counts, p)])
            it.setData(0, Qt.UserRole, p)
            tree.addTopLevelItem(it)
        self._refresh_summary()

    def _add_prefix(self, attr):
        ed, _tree = self._widgets_for(attr)
        p = ed.text().strip()
        if not p:
            return
        vals = self._get_list(attr)
        if p not in vals:
            vals.append(p)
            self._set_list(attr, vals)
        ed.clear()
        self._refresh_prefixes(attr)
        self._try_skip()

    def _remove_prefixes(self, attr):
        _ed, tree = self._widgets_for(attr)
        drop = {it.data(0, Qt.UserRole) for it in tree.selectedItems()}
        if drop:
            self._set_list(attr, [p for p in self._get_list(attr) if p not in drop])
        self._refresh_prefixes(attr)
        self._try_skip()

    def skip_reason(self, text: str) -> str:
        """سبب تخطّي سطر/مفتاح، أو "" إن كان سيُترجم."""
        t = text or ""
        m = next((p for p in self._get_list("skip_prefixes") if t.lstrip().startswith(p)), None)
        if m:
            return "النص يبدأ بـ «{}»".format(_iso(m))
        m = next((p for p in self._get_list("skip_key_prefixes") if t.startswith(p)), None)
        if m:
            return "المفتاح يبدأ بـ «{}»".format(_iso(m))
        return ""

    def _try_skip(self, *_):
        t = self.ed_try.text()
        if not t.strip():
            self.lbl_try.setObjectName("PDesc")
            self.lbl_try.setText("")
        else:
            why = self.skip_reason(t)
            self.lbl_try.setObjectName("PBad" if why else "POk")
            self.lbl_try.setText("سيُتخطّى — " + why if why else "سيُترجم")
        self.lbl_try.style().unpolish(self.lbl_try)
        self.lbl_try.style().polish(self.lbl_try)

    # قواعد
    def _refresh_patterns(self):
        self.tree_pat.clear()
        for p in self.protector.get_custom_patterns():
            desc = p.get("note") or p.get("label") or ""
            it = QTreeWidgetItem([p.get("pattern", ""), desc])
            it.setData(0, Qt.UserRole, p.get("pattern", ""))
            self.tree_pat.addTopLevelItem(it)
        self._refresh_summary()

    def _test_pattern(self, *_):
        pat = self.ed_pat.text().strip()
        if not pat:
            self.lbl_pat.setObjectName("PDesc")
            self.lbl_pat.setText("اكتب قاعدة لترى ما تطابقه في نص التجربة.")
        else:
            try:
                rx = re.compile(pat)
                hits = [m.group(0) for m in rx.finditer(self.ed_sample.text()) if m.group(0)]
                self.lbl_pat.setObjectName("POk" if hits else "PDesc")
                self.lbl_pat.setText("تطابق: " + "  ".join(_iso(h) for h in hits[:12]) if hits
                                     else "لا تطابق شيئاً في نص التجربة.")
            except re.error as exc:
                self.lbl_pat.setObjectName("PBad")
                self.lbl_pat.setText("قاعدة غير صالحة: {}".format(_iso(exc)))
        self.lbl_pat.style().unpolish(self.lbl_pat)
        self.lbl_pat.style().polish(self.lbl_pat)

    def _add_pattern(self):
        pat = self.ed_pat.text().strip()
        if not pat:
            return
        try:
            re.compile(pat)
        except re.error:
            self._test_pattern()
            return
        if self.protector.add_custom_pattern(pat, "CUSTOM"):
            self.ed_pat.clear()
        self._refresh_patterns()

    def _remove_patterns(self):
        for it in self.tree_pat.selectedItems():
            self.protector.remove_custom_pattern(it.data(0, Qt.UserRole))
        self._refresh_patterns()

    def teardown(self):
        """تفكيك آمن للإشارات والمراجع المتبادلة قبل الحذف المؤجّل (PySide6 6.12+)."""
        if self._tearing_down:
            return
        self._tearing_down = True
        nav = getattr(self, "nav", None)
        if nav is not None:
            try:
                nav.blockSignals(True)
            except RuntimeError:
                _swallowed()
            _safe_disconnect(getattr(nav, "currentRowChanged", None), self._nav_handler)
        stack = getattr(self, "stack", None)
        if stack is not None:
            try:
                stack.blockSignals(True)
            except RuntimeError:
                _swallowed()
        for attr, sig_name in (
            ("btn_close", "clicked"),
            ("ed_word", "returnPressed"),
            ("btn_add_word", "clicked"),
            ("ed_word_filter", "textChanged"),
            ("btn_del_word", "clicked"),
            ("btn_import_words", "clicked"),
            ("btn_export_words", "clicked"),
            ("ed_try", "textChanged"),
            ("ed_pat", "textChanged"),
            ("ed_pat", "returnPressed"),
            ("btn_add_pat", "clicked"),
            ("ed_sample", "textChanged"),
            ("btn_del_pat", "clicked"),
        ):
            w = getattr(self, attr, None)
            if w is not None:
                _safe_disconnect(getattr(w, sig_name, None))
        self._nav_handler = None
        self.win = None

    def done(self, result):
        nav = getattr(self, "nav", None)
        if nav is not None:
            try:
                nav.blockSignals(True)
            except RuntimeError:
                _swallowed()
        try:
            super().done(result)
        finally:
            if nav is not None and not self._tearing_down:
                try:
                    nav.blockSignals(False)
                except RuntimeError:
                    _swallowed()

    def closeEvent(self, event):
        nav = getattr(self, "nav", None)
        if nav is not None:
            try:
                nav.blockSignals(True)
            except RuntimeError:
                _swallowed()
        try:
            super().closeEvent(event)
        finally:
            if nav is not None and not self._tearing_down:
                try:
                    nav.blockSignals(False)
                except RuntimeError:
                    _swallowed()

    # ── واجهة عامة ───────────────────────────────────────────────
    def show_section(self, sid):
        if sid in self._sections:
            self.nav.setCurrentRow(self._sections.index(sid))
            return True
        return False
