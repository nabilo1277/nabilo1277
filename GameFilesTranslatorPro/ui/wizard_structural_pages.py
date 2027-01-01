#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""صفحتا «هيكلي — XML» و«هيكلي — JSON (حقول)» في معالج الأنماط الموحّد."""

from __future__ import annotations

from utils.errors import swallowed as _swallowed
from utils.wizard_helpers import XML_EXTS, _XmlModel, _el_label, _read_text

import json
import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from file_handlers.json_fields_handler import (
    JSON_FIELDS_TYPE,
    JsonFieldsHandler,
    all_key_names,
    collect_fields,
    suggest_roles,
)
from file_handlers.xml_structural_handler import (
    STRUCTURAL_TYPE,
    XmlStructuralHandler,
    _match as _xml_match,
    describe_field,
    describe_step,
)

JSON_ROLES = (("translate", "ترجمة"), ("context", "سياق فقط"),
              ("both", "ترجمة + سياق"), ("ignore", "تجاهل"))
JSON_ROLE_COLORS = {"translate": "#34d399", "context": "#6e6df2",
                    "both": "#34d399", "ignore": "#6c7494"}


class XmlPageMixin:
    """صفحة «هيكلي — XML» في SimplePatternWizard."""

    def _build_xml_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Horizontal)

        left = QGroupBox("شجرة الملف — اختر عنصراً ثم اضغط زر دوره")
        ll = QVBoxLayout(left)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.currentItemChanged.connect(self._on_tree_select)
        ll.addWidget(self.tree)
        self.lbl_tree = QLabel("")
        self.lbl_tree.setObjectName("Hint")
        ll.addWidget(self.lbl_tree)
        split.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        roles = QGroupBox("أدوار العناصر")
        g = QGridLayout(roles)
        self._role_labels, self._role_from = {}, {}
        rows = (("record", "السجل", "العنصر المتكرر الذي يمثّل سطراً واحداً"),
                ("key", "المفتاح", "معرّف السطر (اختياري)"),
                ("source", "المصدر", "النص الأصلي المراد ترجمته"),
                ("target", "الهدف", "أين تُكتب الترجمة — إن تُرك فارغاً تُكتب مكان المصدر"))
        for r, (role, txt, tip) in enumerate(rows):
            b = QPushButton(txt)
            b.setObjectName("PickBtn")
            b.setToolTip(tip)
            b.clicked.connect(lambda _c=False, ro=role: self._assign_role(ro))
            g.addWidget(b, r * 2, 0)
            lbl = QLabel("—")
            lbl.setObjectName("Field")
            lbl.setWordWrap(True)
            g.addWidget(lbl, r * 2, 1, 1, 2)
            self._role_labels[role] = lbl
            if role != "record":
                cmb = QComboBox()
                cmb.setToolTip("من أين تُقرأ القيمة: سمة في العنصر أو النص داخله")
                cmb.currentIndexChanged.connect(lambda _i, ro=role: self._on_from_changed(ro))
                g.addWidget(QLabel("يُقرأ من:"), r * 2 + 1, 1)
                g.addWidget(cmb, r * 2 + 1, 2)
                self._role_from[role] = cmb
        clr = QPushButton("مسح الهدف (الكتابة مكان المصدر)")
        clr.clicked.connect(lambda: self._clear_role("target"))
        g.addWidget(clr, 8, 1, 1, 2)
        self.chk_skip_empty = QCheckBox("تخطَّ السجلات التي مصدرها فارغ")
        self.chk_skip_empty.setChecked(True)
        self.chk_skip_empty.toggled.connect(self._invalidate)
        g.addWidget(self.chk_skip_empty, 9, 0, 1, 3)
        rl.addWidget(roles)

        self.lbl_xml_count = QLabel("")
        self.lbl_xml_count.setStyleSheet(f"font-weight:bold; color:{self._tok('text3', '#6c7494')};")
        rl.addWidget(self.lbl_xml_count)
        self.tbl_xml = self._make_table(["المفتاح", "المصدر", "الهدف الحالي"])
        rl.addWidget(self.tbl_xml, 1)
        split.addWidget(right)
        split.setSizes([480, 540])
        lay.addWidget(split, 1)
        return page

    def _load_xml_tree(self, max_nodes=2500):
        if not self.file_path or not os.path.exists(self.file_path):
            self._xml = None
            self.tree.clear()
            self.lbl_tree.setText("افتح ملف XML أولاً.")
            return
        if getattr(self, "_is_binary", False):
            self._xml = None
            self.tree.clear()
            self.lbl_tree.setText("هذا ملف ثنائي — اختر وضع «ثنائي بالمثال» أو افتح ملف XML.")
            return
        try:
            text = _read_text(self.file_path)
        except (UnicodeDecodeError, ValueError, OSError) as e:
            self.lbl_tree.setText(f"تعذّرت قراءة الملف: {e}")
            return
        except Exception as e:
            _swallowed()
            self.lbl_tree.setText(f"تعذّرت قراءة الملف: {e}")
            return
        self._xml = _XmlModel(text)
        self.tree.clear()
        self._xml_nodes = {}
        shown = 0

        def add(parent_item, el, depth):
            nonlocal shown
            if shown >= max_nodes:
                return
            it = QTreeWidgetItem([_el_label(el, text)])
            it.setData(0, Qt.UserRole, id(el))
            self._xml_nodes[id(el)] = el
            (parent_item.addChild(it) if parent_item else self.tree.addTopLevelItem(it))
            shown += 1
            for c in el.children:
                add(it, c, depth + 1)
            if depth < 2:
                it.setExpanded(True)

        for r in self._xml.roots:
            add(None, r, 0)
        more = len(self._xml.els) - shown
        self.lbl_tree.setText(f"العناصر: {len(self._xml.els):,}"
                              + (f" — تُعرض أول {shown:,} فقط" if more > 0 else ""))

    def _current_el(self):
        it = self.tree.currentItem()
        return self._xml_nodes.get(it.data(0, Qt.UserRole)) if it else None

    def _on_tree_select(self, *_):
        el = self._current_el()
        if el is not None and self._xml is not None:
            # يبدأ بالنص اللاتيني حتى لا يختلط ترتيب الكلمات (bidi)
            self.lbl_status.setText(_el_label(el, self._xml.text, 160) + "   — العنصر المحدد")

    def _n_records(self):
        if not self._xml or not self._xml_spec["record"]:
            return 0
        step = self._xml_spec["record"]
        return sum(1 for el in self._xml.els if _xml_match(el, self._xml.text, step))

    def _assign_role(self, role):
        el = self._current_el()
        if el is None:
            self.lbl_status.setText("اختر عنصراً من الشجرة أولاً.")
            return
        if role == "record":
            self._xml_spec["record"] = self._xml.record_step(el)
            self._record_el = el
            self._role_labels["record"].setText(describe_step(self._xml_spec["record"])
                                                + f"   — سجلات: {self._n_records():,}")
            # الأدوار الأخرى مرتبطة بالسجل القديم
            for r in ("key", "source", "target"):
                self._clear_role(r, quiet=True)
            self.lbl_status.setText("حُدّد السجل. اختر الآن عنصر المصدر (والمفتاح والهدف إن وُجدا).")
            self._invalidate()
            return
        if not self._xml_spec["record"]:
            self.lbl_status.setText("حدّد «السجل» أولاً.")
            return
        path = self._xml.path_from(self._xml_spec["record"], el, self._n_records())
        if path is None:
            self.lbl_status.setText("هذا العنصر ليس داخل سجل — اختر عنصراً داخل السجل أو السجل نفسه.")
            return
        cmb = self._role_from[role]
        cmb.blockSignals(True)
        cmb.clear()
        step_attrs = set((path[-1].get("attrs") or {}).keys()) if path else set(self._xml_spec["record"]["attrs"].keys())
        attrs = el.attrs(self._xml.text)
        best, best_len = None, -1
        for k, v in attrs.items():
            cmb.addItem("السمة " + k, "attr:" + k)
            if k in step_attrs:
                continue
            score = len(v[0])
            if role == "key" and k.lower().lstrip("_") in ("id", "key", "name", "uid"):
                score += 10000
            if score > best_len:
                best, best_len = "attr:" + k, score
        cmb.addItem("النص داخل العنصر", "text")
        # الهدف يُقرأ عادةً بنفس طريقة المصدر (value ← value)
        src = self._xml_spec.get("source")
        if role == "target" and src and src.get("from", "").startswith("attr:") \
                and src["from"][5:] in attrs and src["from"][5:] not in step_attrs:
            best = src["from"]
        if not el.children and not el.sc and self._xml.text[el.cs:el.ce].strip() and role != "key":
            best = "text" if best is None or not attrs else best
        if best is None:
            best = "text"
        cmb.setCurrentIndex(max(cmb.findData(best), 0))
        cmb.blockSignals(False)
        self._xml_spec[role] = {"path": path, "from": cmb.currentData()}
        self._update_role_label(role)
        if any(1 for c in (self._xml.parent.get(id(el)) or el).children
               if c is not el and path and c.tag == el.tag
               and all(c.attrs(self._xml.text).get(k, (None,))[0] == v
                       for k, v in (path[-1].get("attrs") or {}).items())):
            self.lbl_status.setText("تنبيه: في السجل أكثر من عنصر بهذا الشكل — سيؤخذ الأول.")
        self._invalidate()
        self._preview_xml()

    def _on_from_changed(self, role):
        spec = self._xml_spec.get(role)
        if spec:
            spec["from"] = self._role_from[role].currentData()
            self._update_role_label(role)
            self._invalidate()
            self._preview_xml()

    def _update_role_label(self, role):
        spec = self._xml_spec.get(role)
        if role == "target" and not spec:
            self._role_labels[role].setText("مكان المصدر نفسه")
            return
        self._role_labels[role].setText(describe_field(spec) if spec else "—")

    def _clear_role(self, role, quiet=False):
        self._xml_spec[role] = None
        if role in self._role_from:
            self._role_from[role].blockSignals(True)
            self._role_from[role].clear()
            self._role_from[role].blockSignals(False)
        self._update_role_label(role)
        if not quiet:
            self._invalidate()
            self._preview_xml()

    def _xml_pattern(self):
        sp = self._xml_spec
        if not sp["record"] or not sp["source"]:
            return None
        ext = os.path.splitext(self.file_path)[1].lower() if self.file_path else ""
        p = {
            "name":       self.txt_name.text().strip() or "نمطي",
            "type":       STRUCTURAL_TYPE,
            "priority":   self.spn_prio.value(),
            "record":     sp["record"],
            "source":     sp["source"],
            "skip_empty_source": self.chk_skip_empty.isChecked(),
            "extensions": sorted({ext} | ({".xml", ".mxml", ".exml"} if ext in XML_EXTS else set())) if ext else [],
        }
        if sp["key"]:
            p["key"] = sp["key"]
        if sp["target"]:
            p["target"] = sp["target"]
        return p

    def _preview_xml(self):
        p = self._xml_pattern()
        if not p or not self.file_path:
            self._fill_table(self.tbl_xml, [])
            self.lbl_xml_count.setText("")
            return
        try:
            h = XmlStructuralHandler(p)
            entries = h.load(self.file_path)
        except Exception as e:
            _swallowed()
            self.lbl_xml_count.setText(f"تعذّرت المعاينة: {e}")
            return
        msg = f"سجلات: {h.records_found:,} — قابلة للترجمة: {len(entries):,}"
        if h.missing_target:
            msg += f" — بلا حقل هدف: {h.missing_target:,} (لن تُكتب)"
        self.lbl_xml_count.setText(msg)
        self.lbl_xml_count.setStyleSheet("font-weight:bold; color:%s;"
                                         % self._tok("success" if (entries and not h.missing_target) else "warning",
                                                     "#34d399" if (entries and not h.missing_target) else "#fbbf24"))
        self._fill_table(self.tbl_xml, [(e["key"], e["value"], e["translated"]) for e in entries[:12]])


class JsonFieldsPageMixin:
    """صفحة «هيكلي — JSON (حقول)» في SimplePatternWizard."""

    def _build_json_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)

        top = QGroupBox("١) حدّد دور كل حقل — المتجاهل لا يظهر للترجمة ولا يُلمس عند الحفظ")
        tl = QVBoxLayout(top)
        bar = QHBoxLayout()
        self.lbl_json_info = QLabel("")
        self.lbl_json_info.setObjectName("Hint")
        bar.addWidget(self.lbl_json_info, 1)
        for role, txt in (("translate", "الكل ترجمة"), ("ignore", "الكل تجاهل")):
            b = QPushButton(txt)
            b.clicked.connect(lambda _c=False, ro=role: self._json_set_all(ro))
            bar.addWidget(b)
        b = QPushButton("اقتراح تلقائي")
        b.setToolTip("الجمل ← ترجمة، اسم المتحدث ← سياق، الأكواد وأسماء الملفات ← تجاهل")
        b.clicked.connect(lambda: self._json_apply_roles(suggest_roles(self._json_fields)))
        bar.addWidget(b)
        tl.addLayout(bar)
        self.tbl_fields = self._make_table(["الحقل", "العدد", "مثال", "الدور"])
        self.tbl_fields.setColumnWidth(0, 170)
        self.tbl_fields.setColumnWidth(1, 60)
        self.tbl_fields.setColumnWidth(2, 430)
        self.tbl_fields.horizontalHeader().setStretchLastSection(True)
        tl.addWidget(self.tbl_fields, 1)
        lay.addWidget(top, 3)

        bottom = QGroupBox("٢) المعاينة — هذا فقط ما سيظهر في جدول الترجمة")
        bl = QVBoxLayout(bottom)
        self.lbl_json_count = QLabel("")
        self.lbl_json_count.setStyleSheet(f"font-weight:bold; color:{self._tok('text3', '#6c7494')};")
        bl.addWidget(self.lbl_json_count)
        self.tbl_json = self._make_table(["المفتاح", "النص"])
        self.tbl_json.setColumnWidth(0, 330)
        bl.addWidget(self.tbl_json, 1)
        lay.addWidget(bottom, 2)
        return page

    def _load_json_fields(self):
        self._json_fields, self._json_combos = {}, {}
        self.tbl_fields.setRowCount(0)
        if not self.file_path or not os.path.exists(self.file_path):
            self._json_data = None
            self.lbl_json_info.setText("افتح ملف JSON أولاً.")
            return
        if getattr(self, "_is_binary", False):
            self._json_data = None
            self.lbl_json_info.setText("هذا ملف ثنائي — اختر وضع «ثنائي بالمثال» أو افتح ملف JSON.")
            return
        try:
            text = _read_text(self.file_path)
            try:
                self._json_data = json.loads(text)
            except json.JSONDecodeError:
                self._json_data = json.loads(JsonFieldsHandler()._fix_json(text))
        except (UnicodeDecodeError, ValueError, OSError) as e:
            self._json_data = None
            self.lbl_json_info.setText(f"الملف ليس JSON صالحاً: {e}")
            return
        except Exception as e:
            _swallowed()
            self._json_data = None
            self.lbl_json_info.setText(f"الملف ليس JSON صالحاً: {e}")
            return
        fields = {k: v for k, v in collect_fields(self._json_data).items() if v["strings"]}
        self._json_fields = fields
        self.tbl_fields.setRowCount(len(fields))
        for r, (name, d) in enumerate(fields.items()):
            it = QTableWidgetItem(name)
            self.tbl_fields.setItem(r, 0, it)
            self.tbl_fields.setItem(r, 1, QTableWidgetItem(f"{d['strings']:,}"))
            sample = " │ ".join(x.replace("\n", " ")[:90] for x in d["samples"][:2])
            self.tbl_fields.setItem(r, 2, QTableWidgetItem(sample))
            cmb = QComboBox()
            for role, txt in JSON_ROLES:
                cmb.addItem(txt, role)
            cmb.currentIndexChanged.connect(lambda _i, n=name: self._json_role_changed(n))
            self.tbl_fields.setCellWidget(r, 3, cmb)
            self._json_combos[name] = cmb
        self.lbl_json_info.setText(f"{len(fields):,} حقلاً نصياً في الملف — الأرقام والقيم المنطقية لا تُعرض")
        self._json_apply_roles(suggest_roles(fields))

    def _json_apply_roles(self, roles):
        for name, cmb in self._json_combos.items():
            i = cmb.findData(roles.get(name, "ignore"))
            cmb.blockSignals(True)
            cmb.setCurrentIndex(max(i, 0))
            cmb.blockSignals(False)
            self._json_paint(name)
        self._invalidate()
        self._preview_json()

    def _json_set_all(self, role):
        self._json_apply_roles({n: role for n in self._json_combos})

    def _json_role_changed(self, name):
        self._json_paint(name)
        self._invalidate()
        self._preview_json()

    def _json_paint(self, name):
        cmb = self._json_combos.get(name)
        row = list(self._json_combos).index(name)
        it = self.tbl_fields.item(row, 0)
        if cmb is not None and it is not None:
            role = cmb.currentData()
            tok_key = {"translate": "success", "both": "success",
                       "context": "accent2", "ignore": "text3"}.get(role, "text")
            it.setForeground(QColor(self._tok(tok_key, JSON_ROLE_COLORS.get(role, "#eef1fb"))))

    def _json_roles(self):
        return {n: c.currentData() for n, c in self._json_combos.items()}

    def _json_pattern(self):
        if self._json_data is None:
            return None
        roles = self._json_roles()
        tr = sorted(n for n, r in roles.items() if r in ("translate", "both"))
        cx = sorted(n for n, r in roles.items() if r in ("context", "both"))
        if not tr:
            return None
        ext = os.path.splitext(self.file_path)[1].lower() if self.file_path else ""
        return {
            "name":       self.txt_name.text().strip() or "نمطي",
            "type":       JSON_FIELDS_TYPE,
            "priority":   self.spn_prio.value(),
            "translate":  tr,
            "context":    cx,
            "signature":  sorted(all_key_names(self._json_data))[:300],
            "extensions": [ext or ".json"],
        }

    def _preview_json(self):
        p = self._json_pattern()
        if not p or not self.file_path:
            self._fill_table(self.tbl_json, [])
            self.lbl_json_count.setText("اختر حقلاً واحداً على الأقل بدور «ترجمة».")
            self.lbl_json_count.setStyleSheet(f"font-weight:bold; color:{self._tok('warning', '#fbbf24')};")
            return
        try:
            h = JsonFieldsHandler(p)
            entries = h.load(self.file_path)
        except Exception as e:
            _swallowed()
            self.lbl_json_count.setText(f"تعذّرت المعاينة: {e}")
            return
        self.lbl_json_count.setText(f"للترجمة: {len(entries):,} — مخفية ومحمية: {h.hidden_count:,}")
        self.lbl_json_count.setStyleSheet(f"font-weight:bold; color:{self._tok('success', '#34d399')};")
        self._fill_table(self.tbl_json, [(e["key"], e["value"]) for e in entries[:12]])
