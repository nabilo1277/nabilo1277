"""
الواجهة الاحترافية (Pro) — إعادة بناء كاملة لهيكل النافذة الرئيسية
══════════════════════════════════════════════════════════════════════

الفكرة: «واجهة جديدة فوق نفس المحرك».
`ProMainWindow` يرث `MainWindow` ويستبدل **طبقة البناء البصري فقط**
(_build_ui / _build_menubar / _build_statusbar / _modernize …)، بينما يبقى
كل منطق العمل كما هو حرفياً: فتح الملفات، المعالجات، الترجمة في الخلفية،
الحفظ الآمن، نقاط الاستئناف، التراجع، QA، المعاينة، إصلاح المحركات…

لذلك تُنشأ كل الودجتس التي يعتمد عليها المنطق القديم بنفس الأسماء
(btn_save، txt_translated، spn_batch، chk_protection …) — بعضها ظاهر في
تصميم جديد، وبعضها داخل قوائم منبثقة، والقليل مخفي للتوافق فقط.

التخطيط (من اليسار لليمين — LTR، والنصوص عربية):
  ┌──────────┬──────────────────────────────────────────────────────────┐
  │ الشريط   │ شريط علوي: ملف · عنوان المشروع · اللغات · المزوّد · ▶ ترجمة │
  │ الجانبي  ├──────────────────────────────────────┬───────────────────┤
  │ التقدّم   │ بطاقة الجدول: بحث · تخطّي · عرض       │ لوحة تحرير السطر  │
  │ المرشحات │ جدول الأسطر (افتراضي — مليون سطر)     │ الأصل / الترجمة   │
  │ الأدوات   │                                      │ أزرار + إصلاح     │
  ├──────────┴──────────────────────────────────────┴───────────────────┤
  │ شريط الحالة: نبض · رسالة · تقدّم · عدّاد · ترميز · الإصدار              │
  └─────────────────────────────────────────────────────────────────────┘
"""

import weakref

from PySide6.QtCore import QTimer
from utils.errors import swallowed as _swallowed

from ui.main_window import MainWindow  # الحفاظ على نفس الوراثة الأصلية
from ui.pro_common import (  # noqa: F401  (إعادة تصدير للتوافق)
    STATUS_LABELS,
    FILTERS_STATUS,
    FILTERS_SMART,
    NAV_ICON_COLORS,
    FILTER_LABELS,
    SUPPORTED_FORMATS,
    _TAG_RE,
    _NUM_RE,
    _LETTER_RE,
    _ThemeState,
    _soft,
    _syntax_patterns,
    _ThemedSyntaxMixin,
)
from ui.pro_delegates import (  # noqa: F401  (إعادة تصدير للتوافق)
    ProEntriesModel,
    StatusPillDelegate,
    ProSyntaxDelegate,
    ProInlineEditDelegate,
    ProHighlighter,
)
from ui.pro_widgets import (  # noqa: F401  (إعادة تصدير للتوافق)
    NavItem,
    ProgressRing,
    DropZone,
    IconBadge,
    ProDropOverlay,
    _StartGlow,
    _EnableMirror,
    ProToastManager,
    _MenuPolisher,
    _ThemeController,
)
from ui.pro_build import (  # noqa: F401  (إعادة تصدير للتوافق)
    ProBuildMixin,
)
from ui.pro_build_table import (  # noqa: F401  (إعادة تصدير للتوافق)
    ProTableBuildMixin,
)
from ui.pro_actions import (  # noqa: F401  (إعادة تصدير للتوافق)
    ProActionsMixin,
)
from ui.pro_stats import (  # noqa: F401  (إعادة تصدير للتوافق)
    ProStatsMixin,
)


class ProMainWindow(ProActionsMixin, ProBuildMixin, ProTableBuildMixin, ProStatsMixin, MainWindow):
    """واجهة احترافية بنفس منطق MainWindow."""

    def showEvent(self, e):
        super().showEvent(e)
        if not getattr(self, "_tm_split_restored", False):
            self._tm_split_restored = True
            wref = weakref.ref(self)

            def _restore(ref=wref):
                w = ref()
                if w is None or getattr(w, "_shutting_down", False):
                    return
                try:
                    w._restore_tm_split()
                except RuntimeError:
                    _swallowed()

            QTimer.singleShot(0, _restore)      # بعد أن يأخذ المحرر حجمه الحقيقي
            helper = getattr(self, "_col_layout_helper", None)
            if helper is not None:
                href = weakref.ref(helper)

                def _apply_cols(w_ref=wref, h_ref=href):
                    w = w_ref()
                    h = h_ref()
                    if w is None or h is None or getattr(w, "_shutting_down", False):
                        return
                    try:
                        h.apply()
                    except RuntimeError:
                        _swallowed()

                QTimer.singleShot(0, _apply_cols)
