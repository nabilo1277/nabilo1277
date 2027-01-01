#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""عناصر ونماذج واجهة القاموس المشتركة بين نوافذ القاموس والإحصائيات."""

from __future__ import annotations

from utils.errors import swallowed as _swallowed

from typing import Dict, List

from PySide6.QtCore import (QAbstractTableModel, QModelIndex, QRectF, QSize,
                            QSortFilterProxyModel, Qt, Signal)
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (QAbstractButton, QFrame, QLabel, QSizePolicy,
                               QStyledItemDelegate, QVBoxLayout)

try:
    from ui import pro_theme as T
except Exception:  # pragma: no cover
    _swallowed()
    T = None

TITLE = "القاموس"
_LEFT = Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter

COL_SRC, COL_TGT, COL_HITS, COL_STATE = range(4)
HEADERS = ["المصطلح الأصلي", "الترجمة", "في الملف", "الحالة"]


def theme_mode_for(widget) -> str:
    w = widget.parent() if widget is not None else None
    while w is not None:
        if hasattr(w, "_ui_mode"):
            return "light" if w._ui_mode == "light" else "dark"
        w = w.parent()
    return "dark"


def theme_token(mode: str, key: str, default: str = "#8a94a8") -> str:
    try:
        tokens = T.tok(mode) if T is not None else {}
        if key in tokens:
            return tokens[key]
        if key == "text1" and "text" in tokens:
            return tokens["text"]
        return default
    except Exception:
        _swallowed()
        return default


class TermModel(QAbstractTableModel):
    edit_requested = Signal(str, int, str)        # المصطلح، العمود، القيمة الجديدة

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: List[dict] = []
        self.has_file = False
        self.colors: Dict[str, str] = {}

    def set_rows(self, rows, has_file):
        self.beginResetModel()
        self.rows = rows
        self.has_file = has_file
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 4

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal:
            if role == Qt.DisplayRole:
                return HEADERS[section]
            if role == Qt.TextAlignmentRole:
                return int(_LEFT)
        return None

    def flags(self, index):
        f = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if index.column() in (COL_SRC, COL_TGT):
            f |= Qt.ItemIsEditable
        return f

    def state(self, r) -> str:
        if not self.has_file:
            return "nofile"
        if r["pending"]:
            return "pending"
        if r.get("differ"):
            return "differ"          # تُرجم بكلمة غير مقابل القاموس — ليس «مطبّقاً»
        if r.get("done"):
            return "ok"
        if r["hits"]:
            return "waiting"
        return "unused"

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r = self.rows[index.row()]
        c = index.column()
        if role in (Qt.DisplayRole, Qt.EditRole):
            if c == COL_SRC:
                return r["src"]
            if c == COL_TGT:
                return r["tgt"]
            if c == COL_HITS:
                if not self.has_file:
                    return "—"
                return "{:,}".format(r["hits"]) if r["hits"] else "—"
            return ""
        if role == Qt.UserRole:                     # للفرز
            if c == COL_SRC:
                return r["src"].lower()
            if c == COL_TGT:
                return r["tgt"]
            if c == COL_HITS:
                return r["hits"]
            rank = {"pending": 0, "differ": 1, "ok": 2, "waiting": 3, "unused": 4, "nofile": 5}[self.state(r)]
            return "{}{:08d}{}".format(rank, 99999999 - min(99999999, r["pending"] * 1000 + r["hits"]),
                                       r["src"].lower())
        if role == Qt.UserRole + 1:
            return r
        if role == Qt.TextAlignmentRole:
            return int(_LEFT)
        if role == Qt.ForegroundRole and c == COL_HITS:
            return QColor(self.colors.get("text" if r["hits"] else "text3", "#888"))
        if role == Qt.FontRole and c == COL_SRC:
            f = QFont()
            f.setWeight(QFont.DemiBold)
            return f
        if role == Qt.ToolTipRole:
            if c in (COL_SRC, COL_TGT):
                return "انقر مرتين للتعديل"
            if c == COL_STATE and self.has_file:
                if r["pending"]:
                    return "بقي المصطلح بالإنجليزية في {:,} سطر — «تطبيق على الملف» يصحّحه".format(r["pending"])
                if r.get("differ"):
                    return ("في {:,} من {:,} سطر مترجم لم يُستعمل «{}» — تُرجم بكلمة أخرى.\n"
                            "«تطبيق على الملف» لا يصحّح هذا (يستبدل ما بقي بالإنجليزية فقط)؛ "
                            "راجع الأسطر يدوياً أو أعد ترجمتها.").format(r["differ"], r.get("done", 0), r["tgt"])
                if r.get("done"):
                    return "يظهر في {:,} سطر مترجم والترجمة ملتزمة به".format(r["done"])
                if r["hits"]:
                    return "يظهر في {:,} سطر لم يُترجم بعد — سيُفرض عند الترجمة".format(r["hits"])
                return "لا يظهر في الملف المفتوح"
        return None

    def setData(self, index, value, role=Qt.EditRole):
        if role != Qt.EditRole or index.column() not in (COL_SRC, COL_TGT):
            return False
        r = self.rows[index.row()]
        self.edit_requested.emit(r["src"], index.column(), str(value))
        return False                                # الحوار يعيد البناء بعد التحقق


class TermFilter(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.text = ""
        self.mode = "all"
        self.setSortRole(Qt.UserRole)

    def set_text(self, t):
        self.text = (t or "").strip().lower()
        self.invalidateFilter()

    def set_mode(self, m):
        self.mode = m
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent):
        m = self.sourceModel()
        r = m.rows[row]
        if self.mode == "in_file" and not r["hits"]:
            return False
        if self.mode == "pending" and not r["pending"]:
            return False
        if self.text and self.text not in r["src"].lower() and self.text not in r["tgt"].lower():
            return False
        return True


class StateDelegate(QStyledItemDelegate):
    """عمود الحالة: شارة ملوّنة (مطبّق / N لم يُطبَّق / غير مستخدم)."""

    def __init__(self, colors, parent=None):
        super().__init__(parent)
        self.colors = colors

    def paint(self, p: QPainter, option, index):
        super().paint(p, option, index)
        r = index.data(Qt.UserRole + 1)
        if r is None:
            return
        state = index.model().sourceModel().state(r) if hasattr(index.model(), "sourceModel") \
            else index.model().state(r)
        if state == "nofile":
            txt, col, pill = "—", self.colors["text3"], False
        elif state == "pending":
            txt, col, pill = "{:,} لم يُطبَّق".format(r["pending"]), self.colors["warning"], True
        elif state == "differ":
            txt, col, pill = "{:,} بكلمة أخرى".format(r["differ"]), \
                self.colors.get("danger", self.colors["warning"]), True
        elif state == "ok":
            txt, col, pill = "مطبّق", self.colors["success"], True
        elif state == "waiting":
            txt, col, pill = "بانتظار الترجمة", self.colors["accent"], False
        else:
            txt, col, pill = "غير مستخدم", self.colors["text3"], False
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        f = QFont(option.font)
        f.setPointSizeF(max(7.5, f.pointSizeF() - 0.6))
        f.setWeight(QFont.DemiBold if pill else QFont.Normal)
        p.setFont(f)
        fm = QFontMetrics(f)
        rect = option.rect.adjusted(10, 0, -8, 0)
        if pill:
            w = fm.horizontalAdvance(txt) + 26
            pr = QRectF(rect.left(), rect.center().y() - 10, w, 20)
            c = QColor(col)
            c.setAlpha(36)
            p.setPen(Qt.NoPen)
            p.setBrush(c)
            p.drawRoundedRect(pr, 10, 10)
            p.setBrush(QColor(col))
            p.drawEllipse(pr.left() + 9, pr.center().y() - 3, 6, 6)
            p.setPen(QColor(col))
            p.drawText(pr.adjusted(19, 0, -6, 0), Qt.AlignVCenter | Qt.AlignHCenter, txt)
        else:
            p.setPen(QColor(col))
            p.drawText(rect, _LEFT, txt)
        p.restore()


class ToggleSwitch(QAbstractButton):
    def __init__(self, colors, parent=None):
        super().__init__(parent)
        self.colors = colors
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(40, 22)

    def sizeHint(self):
        return QSize(40, 22)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on = self.isChecked()
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.colors["success"] if on else self.colors["bg4"]))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = r.height() - 6
        x = r.right() - d - 3 if on else r.left() + 3
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QRectF(x, r.top() + 3, d, d))


class StatCard(QFrame):
    def __init__(self, caption, color, parent=None):
        super().__init__(parent)
        self.setObjectName("StatCardG")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(2)
        self.value = QLabel("0")
        self.value.setObjectName("StatValueG")
        self.value.setStyleSheet("color:{};".format(color))
        self.caption = QLabel(caption)
        self.caption.setObjectName("StatCaptionG")
        for l in (self.value, self.caption):
            l.setAlignment(_LEFT)
            v.addWidget(l)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set(self, value, caption=None, color=None):
        self.value.setText(value)
        if caption is not None:
            self.caption.setText(caption)
        if color is not None:
            self.value.setStyleSheet("color:{};".format(color))
