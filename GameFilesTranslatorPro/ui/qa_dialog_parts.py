#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
أجزاء نافذة المراجعة: خيوط الفحص وإعادة الترجمة + نموذج الأسطر ورسمها.

نقل بنيوي بلا تغيير سلوك من `ui/qa_dialog.py`، ويعيد التصدير من هناك.
"""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

import gc
import time
from collections import OrderedDict
from typing import Dict, List

from PySide6.QtCore import (QAbstractListModel, QModelIndex, QRectF, QSize, Qt, QThread,
                            Signal)
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (QHBoxLayout,
                               QLabel, QStyle,
                               QStyledItemDelegate, QWidget)

from qa import QAChecker, RULES_BY_ID, Severity
try:
    from translation_engine import cancel as _cancel
except ImportError:                                    # المحرك اختياري لنافذة المراجعة
    _swallowed()
    _cancel = None

try:
    from ui import pro_theme as T
    from ui.pro_icons import icon as _icon, pixmap as _pixmap, write_svg_files
except Exception:  # pragma: no cover
    _swallowed()
    T = None
    _icon = _pixmap = write_svg_files = None

_LEFT = Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter
TITLE = "مراجعة الترجمة"


# ══════════════════════════════════════════════════════════════════
#  الفحص في الخلفية
# ══════════════════════════════════════════════════════════════════


class CheckWorker(QThread):
    progressed = Signal(int, int)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, checker: QAChecker, entries, file_name, app_version, parent=None):
        super().__init__(parent)
        self.checker, self.entries = checker, entries
        self.file_name, self.app_version = file_name, app_version
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        try:
            last_pct = -1

            def _on_prog(done, total):
                nonlocal last_pct
                pct = int(100 * done / max(1, total))
                if pct >= last_pct + 2 or pct == 0 or done >= total:
                    last_pct = pct
                    self.progressed.emit(int(done), int(total))
                    time.sleep(0.001)

            rep = self.checker.check(self.entries, file_name=self.file_name,
                                     app_version=self.app_version,
                                     progress=_on_prog,
                                     should_stop=lambda: self._stop)
            self.done.emit(rep)
        except Exception as exc:                       # noqa: BLE001
            _swallowed()
            self.failed.emit(str(exc))


class RecheckWorker(QThread):
    """إعادة فحص تغييرات صغيرة خارج خيط الواجهة.

    `QAChecker.recheck` لا يلمس Qt؛ إبقاؤه في عامل مستقل يمنع تجمّد
    نافذة المراجعة عند تحديث ملف كبير أو بناء فهرس QA040 لأول مرة.
    """
    done = Signal(object, object)
    failed = Signal(str)

    def __init__(self, checker, report, entries, indices, parent=None):
        super().__init__(parent)
        self.checker = checker
        self.report = report
        self.entries = entries
        self.indices = tuple(indices)
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        try:
            changed = self.checker.recheck(
                self.report, self.entries, self.indices,
                should_stop=lambda: self._stop,
            )
            if not self._stop:
                self.done.emit(self.report, changed)
        except Exception as exc:                       # noqa: BLE001
            _swallowed()
            if not self._stop:
                self.failed.emit(str(exc))


class RetranslateWorker(QThread):
    """إعادة ترجمة أسطر بالمحرك في الخلفية — النتائج تُكتب في خيط الواجهة (لا تلمس Qt هنا)."""
    one = Signal(int, str)
    failed_one = Signal(int, str)
    progressed = Signal(int, int)

    def __init__(self, fn, items, parent=None):
        super().__init__(parent)
        self.fn, self.items = fn, list(items)
        self._stop = False
        self._token = _cancel.CancelToken() if _cancel is not None else None

    def stop(self):
        """يقطع الطلب الجاري فوراً (بدل انتظار ردّ المزوّد عند إغلاق النافذة)."""
        self._stop = True
        if self._token is not None:
            self._token.cancel()

    def _log(self, idx, exc):
        # يُسجَّل في خيط الواجهة (_on_rt_failed)
        self.failed_one.emit(idx, "{}: {}".format(type(exc).__name__, exc))

    def run(self):
        if _cancel is None:
            self._run_items()
            return
        with _cancel.scope(self._token):
            try:
                self._run_items()
            except _cancel.TranslationStopped:
                return                                 # أُغلقت النافذة — لا شيء يُكتب

    def _run_items(self):
        n = len(self.items)
        for k, (idx, entry) in enumerate(self.items):
            if self._stop:
                break
            try:
                text = self.fn(entry)
            except Exception as exc:                   # noqa: BLE001 — يُعرض عدد الفاشل
                self._log(idx, exc)
            else:
                self.one.emit(idx, str(text or ""))
            self.progressed.emit(k + 1, n)


def _collect_garbage():
    """اجمع المهملات في خيط الواجهة قبل تشغيل خيط خلفي: كائنات Qt متروكة (نوافذ مغلقة) إن جُمعت
    داخل الخيط الخلفي أسقطت البرنامج (PySide6)."""
    try:
        gc.collect()
    except Exception:
        _swallowed()


# ══════════════════════════════════════════════════════════════════
#  تجميع المشاكل حسب النوع
# ══════════════════════════════════════════════════════════════════

class Group:
    """كل المشاكل من نوع (قاعدة) واحد."""

    def __init__(self, rule_id: str):
        rule = RULES_BY_ID.get(rule_id)
        self.rule_id = rule_id
        self.name = rule.name_ar if rule else rule_id
        self.hint = rule.hint_ar if rule else ""
        self.desc = rule.desc_ar if rule else ""
        self.severity = rule.severity if rule else Severity.WARN
        self.issues: List = []

    @property
    def lines(self) -> int:
        return len({i.entry_index for i in self.issues})

    @property
    def fixable(self) -> int:
        return sum(1 for i in self.issues if i.fixable)


def group_issues(issues) -> List[Group]:
    groups: "OrderedDict[str, Group]" = OrderedDict()
    for i in issues:
        if i.waived:
            continue
        g = groups.get(i.rule_id)
        if g is None:
            g = groups[i.rule_id] = Group(i.rule_id)
        g.issues.append(i)
    return sorted(groups.values(), key=lambda g: (-int(g.severity), -g.lines, g.rule_id))


# ══════════════════════════════════════════════════════════════════
#  قائمة الأسطر (نموذج + رسّام) — تتحمّل آلاف الأسطر
# ══════════════════════════════════════════════════════════════════

class IssueListModel(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.issues: List = []

    def set_issues(self, issues):
        self.beginResetModel()
        self.issues = list(issues)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.issues)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        issue = self.issues[index.row()]
        if role == Qt.UserRole:
            return issue
        if role == Qt.DisplayRole:
            return issue.target
        if role == Qt.ToolTipRole:
            return "{}\n\nالأصل: {}\nالترجمة: {}".format(issue.message, issue.source, issue.target)
        return None


class IssueDelegate(QStyledItemDelegate):
    """بطاقة من ثلاثة أسطر: (المفتاح · الوصف) / الأصل / الترجمة."""

    H = 82

    def __init__(self, colors: Dict[str, str], parent=None):
        super().__init__(parent)
        self.c = colors

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), self.H)

    def paint(self, p: QPainter, option, index):
        issue = index.data(Qt.UserRole)
        if issue is None:
            return
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(option.rect).adjusted(2, 3, -2, -3)
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        p.setPen(QPen(QColor(self.c["accent"] if selected else self.c["border"]), 1.2 if selected else 1))
        p.setBrush(QColor(self.c["sel"] if selected else (self.c["bg4"] if hover else self.c["bg3"])))
        p.drawRoundedRect(r, 8, 8)

        x, w = r.left() + 14, r.width() - 28
        base = QFont(option.font)
        small = QFont(base)
        small.setPointSizeF(max(7.5, base.pointSizeF() - 1))
        fm_s, fm_b = QFontMetrics(small), QFontMetrics(base)

        # السطر 1: المفتاح · الوصف
        y = r.top() + 8
        p.setFont(small)
        key = issue.key or "#{}".format(issue.entry_index + 1)
        key_w = min(fm_s.horizontalAdvance(key) + 6, w * 0.45)
        p.setPen(QColor(self.c["accent"]))
        p.drawText(QRectF(x, y, key_w + 2, fm_s.height()), int(_LEFT),
                   fm_s.elidedText(key, Qt.ElideMiddle, int(key_w)))
        p.setPen(QColor(self.c["text3"]))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.c["text3"]))
        p.drawEllipse(QRectF(x + key_w + 4, y + fm_s.height() / 2 - 1.5, 3, 3))
        p.setPen(QColor(self.c["text3"]))
        msg_x = x + key_w + 14
        p.drawText(QRectF(msg_x, y, w - (msg_x - x), fm_s.height()), int(_LEFT),
                   fm_s.elidedText(issue.message, Qt.ElideRight, int(w - (msg_x - x))))
        # السطر 2: الأصل
        y += fm_s.height() + 5
        src = " ".join((issue.source or "").split()) or "—"
        p.setPen(QColor(self.c["text2"]))
        p.drawText(QRectF(x, y, w, fm_s.height()), int(_LEFT), fm_s.elidedText(src, Qt.ElideRight, int(w)))
        # السطر 3: الترجمة
        y += fm_s.height() + 4
        p.setFont(base)
        tgt = " ".join((issue.target or "").split()) or "(فارغة)"
        p.setPen(QColor(self.c["text"] if issue.target else self.c["text3"]))
        p.drawText(QRectF(x, y, w, fm_b.height()), int(_LEFT), fm_b.elidedText(tgt, Qt.ElideRight, int(w)))
        p.restore()


# ══════════════════════════════════════════════════════════════════
#  صف نوع مشكلة (يسار)
# ══════════════════════════════════════════════════════════════════

class GroupRow(QWidget):
    def __init__(self, group: Group, color: str, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 0, 12, 0)
        lay.setSpacing(10)
        dot = QLabel()
        dot.setFixedSize(8, 8)
        dot.setStyleSheet("background:{}; border-radius:4px;".format(color))
        lay.addWidget(dot)
        name = QLabel(group.name)
        name.setAlignment(_LEFT)
        name.setStyleSheet("background:transparent; font-weight:600;")
        lay.addWidget(name, 1)
        if group.fixable:
            auto = QLabel("تلقائي")
            auto.setObjectName("AutoTag")
            auto.setToolTip("يمكن إصلاحه تلقائياً")
            lay.addWidget(auto)
        cnt = QLabel("{:,}".format(group.lines))
        cnt.setObjectName("CountPill")
        cnt.setAlignment(Qt.AlignCenter)
        cnt.setMinimumWidth(30)
        cnt.setFixedHeight(20)
        lay.addWidget(cnt, 0, Qt.AlignVCenter)


# ══════════════════════════════════════════════════════════════════
#  الحوار
# ══════════════════════════════════════════════════════════════════
