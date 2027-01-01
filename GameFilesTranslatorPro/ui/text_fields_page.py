"""Role-table front end for the text wizard (advanced regex mode stays available)."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QGroupBox, QHBoxLayout, QLabel, QPushButton,
    QStackedWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)
from utils.text_fields import discover_fields, fields_pattern


class TextFieldsPageMixin:
    def _build_text_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(QLabel('طريقة تعريف النصوص:'))
        self.cmb_text_method = QComboBox()
        self.cmb_text_method.addItem('جدول الحقول — ترجمة / مفتاح / تجاهل', 'fields')
        self.cmb_text_method.addItem('متقدم — تحديد النص بالمثال / Regex', 'advanced')
        row.addWidget(self.cmb_text_method, 1)
        layout.addLayout(row)
        self.text_method_stack = QStackedWidget()
        fields_page = QWidget()
        fl = QVBoxLayout(fields_page)
        fl.setContentsMargins(0, 0, 0, 0)
        hint = QLabel('اختر دور كل حقل كما في جدول JSON. الحقول المتجاهلة لا تظهر في جدول الترجمة ولا تتغيّر عند الحفظ.')
        hint.setWordWrap(True)
        fl.addWidget(hint)
        self.tbl_text_fields = self._make_table(['الحقل', 'العدد', 'مثال', 'الدور'])
        self.tbl_text_fields.setColumnWidth(0, 165)
        self.tbl_text_fields.setColumnWidth(1, 75)
        self.tbl_text_fields.setColumnWidth(2, 370)
        self.tbl_text_fields.setMinimumHeight(160)
        fl.addWidget(self.tbl_text_fields, 1)
        self.lbl_text_fields_hint = QLabel()
        self.lbl_text_fields_hint.setWordWrap(True)
        fl.addWidget(self.lbl_text_fields_hint)
        filters = QGroupBox('استثناءات اختيارية — تُحفظ الأسطر المستبعدة دون تغيير')
        fil = QHBoxLayout(filters)
        self.tf_skip_links = QCheckBox('الروابط')
        self.tf_skip_marked = QCheckBox('تعليقات DONTLOCALIZE')
        self.tf_skip_symbols = QCheckBox('الفارغ والأرقام والرموز والمتغيرات فقط')
        self.tf_skip_symbols.setToolTip('يتخطّى القيم التي لا تحتوي نصاً خارج المتغيرات والوسوم، مثل {player} أو <color=red>{0}</color>.')
        for cb in (self.tf_skip_links, self.tf_skip_marked, self.tf_skip_symbols):
            cb.setChecked(True)
            fil.addWidget(cb)
        fl.addWidget(filters)
        actions = QHBoxLayout()
        ignore = QPushButton('تجاهل الكل')
        ignore.clicked.connect(lambda: self._tf_apply_roles({}))
        actions.addWidget(ignore)
        preview = QPushButton('معاينة النصوص المختارة')
        preview.clicked.connect(self._preview_text)
        actions.addWidget(preview)
        actions.addStretch()
        fl.addLayout(actions)
        self.text_method_stack.addWidget(fields_page)
        advanced = self._build_text_advanced_page()
        advanced.layout().removeWidget(self.tbl_text)
        self.lbl_coverage.setParent(None)
        self.text_method_stack.addWidget(advanced)
        layout.addWidget(self.text_method_stack, 2)
        layout.addWidget(self.lbl_coverage)
        layout.addWidget(QLabel('معاينة جدول الترجمة:'))
        layout.addWidget(self.tbl_text, 1)
        self._tf_timer = QTimer(self)
        self._tf_timer.setSingleShot(True)
        self._tf_timer.setInterval(180)
        self._tf_timer.timeout.connect(self._tf_refresh)
        self._tf_combos = {}
        self._tf_fields = discover_fields(self._lines)
        self._tf_populate()
        self.cmb_text_method.currentIndexChanged.connect(self._tf_method_changed)
        for cb in (self.tf_skip_links, self.tf_skip_marked, self.tf_skip_symbols):
            cb.toggled.connect(self._tf_changed)
        return page

    def _tf_populate(self, roles=None):
        roles = roles or {}
        fields = dict(self._tf_fields)
        # Retain configured names even when editing with a different/no sample file.
        for key in roles:
            fields.setdefault(key, {'count': 0, 'example': ''})
        self._tf_combos = {}
        self.tbl_text_fields.setRowCount(len(fields))
        for row, (name, data) in enumerate(fields.items()):
            for col, value in enumerate((name, f"{data['count']:,}", data['example'])):
                item = QTableWidgetItem(str(value))
                item.setToolTip(str(value))
                self.tbl_text_fields.setItem(row, col, item)
            combo = QComboBox()
            combo.addItem('تجاهل', 'ignore')
            combo.addItem('ترجمة', 'translate')
            combo.addItem('مفتاح', 'key')
            combo.setToolTip('مفتاح: قيمة آخر حقل بهذا الدور تُستعمل معرّفاً للنصوص التالية، ولا تُترجم.')
            combo.setCurrentIndex(max(0, combo.findData(roles.get(name, 'ignore'))))
            self.tbl_text_fields.setCellWidget(row, 3, combo)
            self._tf_combos[name] = combo
            combo.currentIndexChanged.connect(self._tf_changed)
        count = sum(data['count'] for data in self._tf_fields.values())
        self.lbl_text_fields_hint.setText(
            f'اكتُشف {len(fields):,} حقلًا في {count:,} سطر. اختر «ترجمة» لحقل واحد على الأقل. '
            'كل حقل جديد غير محدد يبقى متجاهلًا. يدعم حقلًا واحدًا في السطر بفاصل : أو = أو Tab؛ '
            'للصيغ الأخرى استخدم الوضع المتقدم.'
        )

    def _tf_apply_roles(self, roles):
        for name, combo in self._tf_combos.items():
            combo.blockSignals(True)
            combo.setCurrentIndex(max(0, combo.findData(roles.get(name, 'ignore'))))
            combo.blockSignals(False)
        self._tf_changed()

    def _tf_roles_pattern(self):
        roles = {name: combo.currentData() for name, combo in self._tf_combos.items()}
        filters = {'links': self.tf_skip_links.isChecked(),
                   'dontlocalize': self.tf_skip_marked.isChecked(),
                   'nonlinguistic': self.tf_skip_symbols.isChecked()}
        pattern = fields_pattern(self.txt_name.text().strip(), roles, filters)
        if pattern:
            pattern['priority'] = self.spn_prio.value()
        return pattern

    def _tf_changed(self, *_):
        self._invalidate()
        self._tf_timer.start()
        for row, combo in enumerate(self._tf_combos.values()):
            color = {'translate': '#34d399', 'key': '#60a5fa', 'ignore': '#8a94a8'}[combo.currentData()]
            item = self.tbl_text_fields.item(row, 0)
            if item:
                item.setForeground(QColor(color))

    def _tf_method_changed(self, index):
        self.text_method_stack.setCurrentIndex(index)
        self._tf_changed()

    def _tf_refresh(self):
        if not hasattr(self, 'txt_name') or self.mode() != 'text':
            return
        if self.cmb_text_method.currentData() == 'fields' and not self._tf_roles_pattern():
            self._fill_table(self.tbl_text, [])
            self.lbl_coverage.setText('لا توجد حقول للترجمة')
            self.lbl_status.setText('اختر «ترجمة» بجانب الحقل الذي يحتوي نصوص اللعبة.')
            return
        self._preview_text()

    def _tf_load_pattern(self, pattern):
        self._tf_populate(pattern.get('text_fields', {}))
        filters = pattern.get('text_filters', {})
        for cb, key in ((self.tf_skip_links, 'links'), (self.tf_skip_marked, 'dontlocalize'),
                        (self.tf_skip_symbols, 'nonlinguistic')):
            cb.setChecked(filters.get(key, True))
        self.cmb_text_method.setCurrentIndex(0)
        self._tf_changed()
