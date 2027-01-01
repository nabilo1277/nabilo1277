#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Virtual entries model and table-layout helpers."""

import re

from PySide6.QtCore import Qt, QAbstractTableModel, QModelIndex
from PySide6.QtGui import QColor, QFont, QFontMetrics

from utils.errors import swallowed as _swallowed
from utils.status import normalize as normalize_status
from utils.table_search_sort_helpers import sort_visible_indices


def _st(entry: dict):
    """حالة السطر بشكل قانوني (تستوعب "✅ TM"/"⏭"/"skip" القديمة)."""
    return normalize_status(entry.get("status"))


def column_elide_mode(column: int, arabic: bool = False):
    """نمط القصّ المناسب لكل عمود.

    القاعدة الواحدة `ElideRight` كانت تحذف نهاية المفتاح (وهي التي تميّزه) وبداية
    الجملة العربية (وهي على اليمين) — فيبقى من السطر ما لا يكفي لفهمه.
    """
    if column == 1:
        return Qt.ElideMiddle          # المفتاح: البداية متشابهة، والفرق في النهاية
    if column == 3 and arabic:
        return Qt.ElideLeft            # الترجمة العربية: تُقرأ من اليمين ⇒ لا تقصّ البداية
    return Qt.ElideRight


def status_column_width(table, labels, pad: int = 12, minimum: int = 56) -> int:
    """عرض عمود الحالة من أوسع شارة فعلية بدل رقم ثابت.

    كانت 92px في الاحترافية و56px في الكلاسيكية؛ أوسع شارة («متخطّى» 71px) تتجاوز
    البكسل المتاح عند تكبير Windows 125–150% فتُقصّ الكلمة.
    """
    f = QFont(table.font())
    f.setPointSizeF(max(7.5, table.font().pointSizeF() - 1))
    f.setWeight(QFont.DemiBold)
    fm = QFontMetrics(f)
    widest = max((fm.horizontalAdvance(str(l)) for l in labels), default=0)
    return max(minimum, widest + 26 + pad)


class EntriesModel(QAbstractTableModel):
    """
    Model يعرض فقط الصفوف المرئية على الشاشة.
    يتعامل مع مليون سطر بدون تجميد.
    """
    HEADERS = ["#", "Key / Path", "Original", "Translation", "St."]

    # ── شارات الحالة ─────────────────────────────────────────────
    # قبل: كان يُعرض النص الخام ("✅" / "" / "..."), فالسطر غير المترجم
    # يبدو خالياً تماماً — وفي ملف 2000 سطر لا يمكن معرفة التقدّم بنظرة.
    # الآن: شارة واحدة واضحة لكل حالة + تلميح عربي/إنجليزي + تلوين خفيف للخلية.
    # (المفاتيح تُطبَّع بـnormalize حتى تُقبل "✅ TM" و"skip" و"🔶 92%")
    # استُخدمت رموزاً رسومية بسيطة (✓ ✗ ◐ ○ ») بدل emoji لأن emoji لا تُرسم
    # على كل الخطوط/الأنظمة فتظهر مربعات فارغة — وهذه موجودة في DejaVu وSegoe UI.
    BADGES = {
        "new":     ("○", "غير مترجم"),
        "done":    ("✓", "مترجم"),
        "edited":  ("✓", "معدّل يدوياً"),
        "pasted":  ("✓", "ملصوق يدوياً"),
        "fuzzy":   ("◐", "مطابقة تقريبية من الذاكرة — تحتاج مراجعة"),
        "error":   ("✗", "فشلت الترجمة"),
        "skip":    ("»", "متخطّى"),
        "pending": ("…", "قيد التنفيذ"),
    }

    # ألوان الشارات (تُستخدم أيضاً في عمود الحالة كلون نص)
    BADGE_COLORS = {
        "done":    QColor("#34d399"),
        "edited":  QColor("#34d399"),
        "pasted":  QColor("#34d399"),
        "fuzzy":   QColor("#fbbf24"),
        "error":   QColor("#f87171"),
        "skip":    QColor("#7b869c"),
        "pending": QColor("#5ac8ff"),
        "new":     QColor("#6b7590"),
    }

    @classmethod
    def _st_key(cls, st) -> str:
        """يحوّل أي صيغة حالة إلى مفتاح قانوني في BADGES."""
        try:
            s = str(getattr(st, "value", st) or "").strip()
        except Exception:
            _swallowed()
            s = ""
        low = s.lower()
        if s in ("", "new", "none"):
            return "new"
        if low.startswith("🔶") or low == "fuzzy":
            return "fuzzy"
        if s in ("⏭️", "⏭", "skip", "skipped"):
            return "skip"
        if s in ("❌", "error", "fail", "failed"):
            return "error"
        if low in ("edited", "edit"):
            return "edited"
        if low in ("pasted", "paste"):
            return "pasted"
        if low in ("...", "pending", "running"):
            return "pending"
        if s in ("✅", "ok", "done", "translated") or low.startswith("✅"):
            return "done"
        return "new"

    @classmethod
    def badge(cls, st) -> str:
        return cls.BADGES[cls._st_key(st)][0]

    @classmethod
    def badge_tip(cls, st) -> str:
        return cls.BADGES[cls._st_key(st)][1]

    @classmethod
    def badge_bg(cls, st):
        """تلوين خفيف لخلية الحالة (لا يطغى على ألوان التحديد)."""
        key = cls._st_key(st)
        col = {
            "done":    "#14251c",
            "edited":  "#14251c",
            "pasted":  "#14251c",
            "fuzzy":   "#2a2210",
            "error":   "#2a1214",
            "skip":    "#1b2130",
            "pending": "#1a2030",
            "new":     None,
        }.get(key)
        return QColor(col) if col else None

    COLOR_DONE   = QColor("#4caf50")
    COLOR_ERR    = QColor("#f44336")
    COLOR_MULTI  = QColor("#ff9800")
    COLOR_SKIP   = QColor("#607d8b")
    COLOR_PREFIX = QColor("#555e6b")
    COLOR_FUZZY  = QColor("#e67e22")   # برتقالي غامق — fuzzy TM يحتاج مراجعة

    def __init__(self, parent=None):
        super().__init__(parent)
        self._entries      = []
        self._all_rows     = []
        self._visible      = []
        self._entry_to_vis = {}
        self._skip_pfx     = []
        self._skip_key_pfx = []
        self._to_display   = lambda t: t
        self._sort_col     = None
        self._sort_desc    = False
        # ذاكرة لكل سطر: تُحسب العرض/المحاذاة/اللون مرّة، وتُعاد الحسبة فقط حين تتغيّر
        # الترجمة أو الحالة (مقارنة هوية الكائن — رخيصة وآمنة حتى لو عُدّل السطر بلا إشعار).
        self._rcache       = {}

    # أدوار Qt التي يُجيب عنها النموذج — أي دور آخر يُرفض فوراً بلا أي حساب
    # (Qt يسأل عن ~10 أدوار لكل خلية في كل رسم؛ كانت كلها تمرّ بالمسار الكامل).
    _R_DISPLAY, _R_TOOLTIP, _R_ALIGN, _R_BG, _R_FG, _R_USER = 0, 3, 7, 8, 9, 256
    _HANDLED_ROLES = frozenset((0, 3, 7, 8, 9, 256))
    # الرسّامون يسألون data() مباشرة عن النص (0) والمحاذاة (7) واللون (9) فقط — انظر
    # SyntaxDelegate._paint_plain. نموذج يضيف خطاً/أيقونة/خلفية لخلايا النص يجب أن يعطّل هذا.
    _FAST_PAINT = True
    _ALIGN_CENTER = int(Qt.AlignCenter | Qt.AlignVCenter)
    _ALIGN_LEFT   = int(Qt.AlignLeft | Qt.AlignVCenter)
    _ALIGN_RIGHT  = int(Qt.AlignRight | Qt.AlignVCenter)
    _CODES_RE     = re.compile(r'\{[^}]+\}|\[[^\]]+\]|<[^>]+>')
    _F_RO = Qt.ItemIsEnabled | Qt.ItemIsSelectable
    _F_RW = Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable
    _RCACHE_MAX = 40000

    def invalidate_cache(self):
        self._rcache = {}

    @classmethod
    def _align_for(cls, text):
        if not text:
            return cls._ALIGN_LEFT
        head = text[:50]
        if any('\u0600' <= c <= '\u06FF' for c in head) and not cls._CODES_RE.search(text):
            return cls._ALIGN_RIGHT
        return cls._ALIGN_LEFT

    def _row_info(self, entry_idx, row, e):
        """(t, st, عرض الأصل، عرض الترجمة، مفتاح الحالة، لون النص، محاذاة الأصل، محاذاة الترجمة)."""
        t = e.get("translated", "")
        st = e.get("status", "...")
        # هل الترجمة تعمل الآن؟ يلزم في مفتاح الذاكرة: الحالة «قيد التنفيذ» تختلف
        # بين ساكنٍ ونشط، فبلا هذا يتجمّد أول احتساب.
        translating = bool(getattr(self.parent(), "is_translating", False))
        c = self._rcache.get(entry_idx)
        if c is not None and c[0] is t and c[1] is st and c[8] is translating:
            return c
        val = row.get("value", "") or ""
        key = row.get("key", "") or ""
        ts = t if isinstance(t, str) else str(t or "")
        sts = st if isinstance(st, str) else str(getattr(st, "value", st) or "")
        if (self._skip_pfx and val and any(val.lstrip().startswith(p) for p in self._skip_pfx)) or \
           (self._skip_key_pfx and key and any(key.startswith(p) for p in self._skip_key_pfx)):
            fg = self.COLOR_PREFIX
        elif sts in ("✅", "edited", "pasted", "✅ TM", "✅ GL"):
            fg = self.COLOR_DONE
        elif sts.startswith("🔶"):
            fg = self.COLOR_FUZZY
        elif sts == "❌":
            fg = self.COLOR_ERR
        elif sts in ("⏭️", "skip"):
            fg = self.COLOR_SKIP
        elif "\\n" in val:
            fg = self.COLOR_MULTI
        else:
            fg = None
        stk = self._st_key(st)
        # «…» هي الحالة الافتراضية لسطر لم يُلمس، لا «جارٍ الآن». كانت الكلاسيكية
        # تعرضها «قيد التنفيذ» على ملف ساكن — والتصحيح كان في الواجهة الاحترافية وحدها.
        if stk == "pending" and not ts.strip() and not translating:
            stk = "new"
        c = (t, st, self._to_display(val)[:300], self._to_display(ts)[:300],
             stk, fg, self._align_for(val), self._align_for(ts), translating)
        if len(self._rcache) >= self._RCACHE_MAX:
            self._rcache = {}
        self._rcache[entry_idx] = c
        return c

    def _reindex_visible(self):
        """Map an entry index to its visible row once per filter/model reset."""
        self._entry_to_vis = {
            self._all_rows[all_idx]["entry_idx"]: vis_row
            for vis_row, all_idx in enumerate(self._visible)
            if self._all_rows[all_idx].get("entry_idx") is not None
        }

    def setup(self, entries, all_rows, skip_pfx=None, skip_key_pfx=None, to_display=None):
        self.beginResetModel()
        self._entries      = entries
        self._all_rows     = all_rows
        self._skip_pfx     = skip_pfx or []
        self._skip_key_pfx = skip_key_pfx or []
        if to_display:
            self._to_display = to_display
        self._rcache = {}
        self._search_blobs = None
        # اخفِ سطور metadata (entry_idx is None) تلقائياً مع فهرس O(1) مسبق الحساب
        all_vis = []
        entry_to_all = {}
        all_entry_to_vis = {}
        for i, row in enumerate(all_rows):
            eidx = row.get("entry_idx")
            if eidx is not None and eidx >= 0:
                vis_idx = len(all_vis)
                all_vis.append(i)
                entry_to_all[eidx] = i
                all_entry_to_vis[eidx] = vis_idx
        self._all_entry_row_indices = all_vis
        self._entry_to_all_row      = entry_to_all
        self._all_entry_to_vis      = all_entry_to_vis
        self._visible               = list(all_vis)
        self._entry_to_vis          = dict(all_entry_to_vis)
        self._sort_col              = None
        self._sort_desc             = False
        self.endResetModel()

    def sort_state(self):
        return self._sort_col, self._sort_desc

    def _apply_active_sort(self):
        if self._sort_col is None:
            return
        translating = bool(getattr(self.parent(), "is_translating", False))
        self._visible = sort_visible_indices(
            self._visible, self._all_rows, self._entries,
            self._sort_col, self._sort_desc, self._st_key, translating,
        )

    def set_sort(self, col, desc: bool = False):
        self.beginResetModel()
        self._sort_col = col
        self._sort_desc = bool(desc) if col is not None else False
        if col is None:
            self._visible.sort()
        else:
            self._apply_active_sort()
        self._reindex_visible()
        self.endResetModel()

    def set_filter(self, row_indices):
        self.beginResetModel()
        self._visible = [
            i for i in row_indices
            if self._all_rows[i].get("entry_idx") is not None
            and self._all_rows[i].get("entry_idx") >= 0
        ]
        self._apply_active_sort()
        self._reindex_visible()
        self.endResetModel()

    def set_filter_entry_indices(self, entry_indices):
        self.beginResetModel()
        e2r = getattr(self, "_entry_to_all_row", None)
        if e2r is not None:
            self._visible = [e2r[eidx] for eidx in entry_indices if eidx in e2r]
        else:
            entry_set = set(entry_indices)
            self._visible = [
                i for i, row in enumerate(self._all_rows)
                if row["entry_idx"] in entry_set
            ]
        self._apply_active_sort()
        self._reindex_visible()
        self.endResetModel()

    def show_all(self):
        self.beginResetModel()
        all_vis = getattr(self, "_all_entry_row_indices", None)
        all_e2v = getattr(self, "_all_entry_to_vis", None)
        if all_vis is not None and all_e2v is not None and self._sort_col is None:
            self._visible = list(all_vis)
            self._entry_to_vis = dict(all_e2v)
        else:
            if all_vis is not None:
                self._visible = list(all_vis)
            else:
                self._visible = [
                    i for i, row in enumerate(self._all_rows)
                    if row.get("entry_idx") is not None and row.get("entry_idx") >= 0
                ]
            self._apply_active_sort()
            self._reindex_visible()
        self.endResetModel()

    def search_rows(self, query: str, allowed_entry_indices=None) -> list:
        """بحث فائق السرعة مع ذاكرة جزئية lowercase للمفاتيح والنصوص الأصلية."""
        q = (query or "").strip().lower()
        if not q:
            return list(getattr(self, "_all_entry_row_indices", []))
        blobs = getattr(self, "_search_blobs", None)
        if blobs is None or len(blobs) != len(self._all_rows):
            blobs = [
                f"{row.get('key', '') or ''}\n{row.get('value', '') or ''}".lower()
                if (row.get("entry_idx") is not None and row.get("entry_idx") >= 0)
                else ""
                for row in self._all_rows
            ]
            self._search_blobs = blobs

        entries = self._entries
        n_entries = len(entries)
        visible = []
        if allowed_entry_indices is not None:
            e2r = getattr(self, "_entry_to_all_row", {})
            for eidx in allowed_entry_indices:
                row_i = e2r.get(eidx)
                if row_i is None:
                    continue
                if q in blobs[row_i]:
                    visible.append(row_i)
                elif 0 <= eidx < n_entries and q in (entries[eidx].get("translated", "") or "").lower():
                    visible.append(row_i)
            return visible

        for row_i in getattr(self, "_all_entry_row_indices", range(len(self._all_rows))):
            if q in blobs[row_i]:
                visible.append(row_i)
            else:
                eidx = self._all_rows[row_i].get("entry_idx")
                if eidx is not None and 0 <= eidx < n_entries and q in (entries[eidx].get("translated", "") or "").lower():
                    visible.append(row_i)
        return visible

    def notify_rows_changed(self, entry_indices):
        """Emit the minimum number of repaint ranges for changed visible rows."""
        rows = sorted({self._entry_to_vis[index] for index in entry_indices
                       if index in self._entry_to_vis})
        if not rows:
            return
        start = previous = rows[0]
        for row in rows[1:]:
            if row == previous + 1:
                previous = row
                continue
            self.dataChanged.emit(
                self.index(start, 0), self.index(previous, 4),
                [Qt.DisplayRole, Qt.ForegroundRole, Qt.BackgroundRole, Qt.ToolTipRole],
            )
            start = previous = row
        self.dataChanged.emit(
            self.index(start, 0), self.index(previous, 4),
            [Qt.DisplayRole, Qt.ForegroundRole, Qt.BackgroundRole, Qt.ToolTipRole],
        )

    def notify_row_changed(self, entry_idx):
        self.notify_rows_changed([entry_idx])

    def rowCount(self, parent=QModelIndex()):
        return len(self._visible)

    def columnCount(self, parent=QModelIndex()):
        return 5

    def flags(self, index):
        return self._F_RW if index.column() == 3 else self._F_RO

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self.HEADERS[section]
        return None

    def data(self, index, role=Qt.DisplayRole):
        if role.__class__ is not int:
            role = int(role)
        if role not in self._HANDLED_ROLES or not index.isValid():
            return None
        vis_row = index.row()
        col     = index.column()
        try:
            row = self._all_rows[self._visible[vis_row]]
        except IndexError:
            return None
        entry_idx = row["entry_idx"]

        if entry_idx is None:
            if role == 0:
                if col == 0: return str(row["line_num"])
                if col == 2: return row.get("value", "")
                if col == 4: return "—"
                return ""
            if role == 9:
                return self.COLOR_SKIP
            if role == 256:
                return -1
            return None

        if entry_idx >= len(self._entries):
            return None
        if role == 256:
            return entry_idx
        if col == 0:
            # رقم السجل ثابت حتى عند التصفية؛ رقم الصف المرئي يتغيّر ويُوهم بنقل الترجمات.
            if role == 0: return str(entry_idx + 1)
            if role == 7: return self._ALIGN_CENTER
            if role == 9: return self._row_info(entry_idx, row, self._entries[entry_idx])[5]
            return None
        if col == 1:
            if role == 0 or role == 3: return row.get("key", "")
            if role == 7: return self._ALIGN_LEFT
            if role == 9: return self._row_info(entry_idx, row, self._entries[entry_idx])[5]
            return None

        info = self._row_info(entry_idx, row, self._entries[entry_idx])
        if col == 4:
            if role == 0: return self.BADGES[info[4]][0]
            if role == 3: return self.BADGES[info[4]][1]
            if role == 8: return self.badge_bg(info[1])
            if role == 9: return self.BADGE_COLORS[info[4]]
            if role == 7: return self._ALIGN_CENTER
            return None
        # col 2 / 3
        if role == 0: return info[2] if col == 2 else info[3]
        if role == 7: return info[6] if col == 2 else info[7]
        if role == 9: return info[5]
        if role == 3:
            if col == 2: return (row.get("value", "") or "")[:500]
            t = info[0]
            return (t if isinstance(t, str) else str(t or ""))[:500]
        return None

    def entry_idx_at(self, vis_row):
        if 0 <= vis_row < len(self._visible):
            return self._all_rows[self._visible[vis_row]]["entry_idx"]
        return None

    def find_vis_row_for_entry(self, entry_idx):
        return self._entry_to_vis.get(entry_idx, -1)
