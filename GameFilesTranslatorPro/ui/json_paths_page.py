#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
صفحة «JSON بالمثال» في معالج الأنماط — للملفات المعقّدة.

١) انقر جملة تعرفها من الملف ← ٢) البرنامج يعمّم المسار ويقترح وحده:
   اللغات الموازية · اسم المتحدث · الحقول المرتبطة (عدد الحروف، نسخة بلا ‎\\n‎) ·
   الشرط (مثل code = 401) ← ٣) معاينة ما سيظهر في جدول الترجمة.

المنطق كله في file_handlers/json_paths_handler.py (بلا Qt، مُختبَر)؛ هنا العرض فقط.
"""

from utils.errors import swallowed as _swallowed

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QPushButton, QSplitter, QTableWidgetItem, QVBoxLayout, QWidget,
)

from file_handlers.json_paths_handler import (
    ANY_IDX, ANY_KEY, JSON_PATHS_TYPE, JsonIndex, JsonPathsHandler, format_path,
    is_wild, match_path, parse_path, sentence_like,
)

MAX_LIST = 1500           # أقصى عدد قيم في قائمة الأمثلة (البحث يضيّق الباقي)
MAX_PREVIEW = 15


def _iso(s):
    """مسار لاتيني داخل جملة عربية: عزل الاتجاه حتى لا تختلط الأقواس."""
    return "\u2066" + s + "\u2069"


def _last_seg(path):
    segs = parse_path(path)
    return format_path(segs[-1:]) if segs else path


def _one_line(s, n=110):
    s = (s or "").replace("\r", " ").replace("\n", " ")
    return s if len(s) <= n else s[:n - 1] + "…"


class JsonPathsPageMixin:
    """يُخلط مع SimplePatternWizard. الحالة: _jp_index · _jp_targets · _jp_sel · _jp_sugg."""

    # ── البناء ───────────────────────────────────────────────────
    def _jp_init_state(self):
        self._jp_index = None
        self._jp_error = ""
        self._jp_targets = []
        self._jp_sel = -1
        self._jp_sugg = None
        self._jp_busy = False
        self._jp_ready = False

    def _build_jsonp_page(self):
        self._jp_init_state()
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)

        split = QSplitter(Qt.Horizontal)

        # ١) قائمة القيم
        left = QGroupBox("١) انقر جملة تعرفها من الملف — يكفي مثال واحد")
        ll = QVBoxLayout(left)
        row = QHBoxLayout()
        self.txt_jp_search = QLineEdit()
        self.txt_jp_search.setPlaceholderText("ابحث بكلمة من جملة في اللعبة…")
        self.txt_jp_search.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute)
        self.txt_jp_search.textChanged.connect(self._jp_fill_values)
        row.addWidget(self.txt_jp_search, 1)
        self.chk_jp_sentences = QCheckBox("الجمل فقط")
        self.chk_jp_sentences.setChecked(True)
        self.chk_jp_sentences.setToolTip("يُخفي أسماء الملفات والأكواد والأرقام من القائمة")
        self.chk_jp_sentences.toggled.connect(self._jp_fill_values)
        row.addWidget(self.chk_jp_sentences)
        ll.addLayout(row)
        self.tbl_jp_values = self._make_table(["النص", "المسار"])
        self.tbl_jp_values.setColumnWidth(0, 300)
        self.tbl_jp_values.cellDoubleClicked.connect(lambda *_: self._jp_add_from_selection())
        ll.addWidget(self.tbl_jp_values, 1)
        brow = QHBoxLayout()
        self.lbl_jp_values = QLabel("")
        self.lbl_jp_values.setObjectName("Hint")
        brow.addWidget(self.lbl_jp_values, 1)
        self.btn_jp_add = QPushButton("✚ هذا نص للترجمة")
        self.btn_jp_add.setObjectName("Check")
        self.btn_jp_add.setToolTip("البرنامج يعمّم المسار من هذا المثال ويجد كل الأسطر المشابهة (أو انقر مرتين)")
        self.btn_jp_add.clicked.connect(self._jp_add_from_selection)
        brow.addWidget(self.btn_jp_add)
        ll.addLayout(brow)
        split.addWidget(left)

        # ٢) ما فهمه البرنامج
        right = QGroupBox("٢) ما فهمه البرنامج")
        rl = QVBoxLayout(right)
        trow = QHBoxLayout()
        self.lst_jp_targets = QListWidget()
        self.lst_jp_targets.setFixedHeight(44)
        self.lst_jp_targets.currentRowChanged.connect(self._jp_select)
        trow.addWidget(self.lst_jp_targets, 1)
        self.btn_jp_remove = QPushButton("✕ احذف")
        self.btn_jp_remove.setToolTip("احذف هذا المسار من النمط")
        self.btn_jp_remove.clicked.connect(self._jp_remove)
        trow.addWidget(self.btn_jp_remove)
        rl.addLayout(trow)

        rl.addWidget(QLabel("المسار — انقر رقماً ليصير «الكل» [*] أو العكس:"))
        self._jp_chips_box = QWidget()
        self._jp_chips = QHBoxLayout(self._jp_chips_box)
        self._jp_chips.setContentsMargins(0, 0, 0, 0)
        self._jp_chips.setSpacing(2)
        rl.addWidget(self._jp_chips_box)
        self.lbl_jp_count = QLabel("")
        self.lbl_jp_count.setStyleSheet(f"font-weight:bold; color:{self._tok('success', '#34d399')};")
        rl.addWidget(self.lbl_jp_count)

        lrow = QHBoxLayout()
        self.lbl_jp_lang = QLabel("اقرأ من:")
        self.lbl_jp_lang.setToolTip("الملف فيه عدة لغات — الخانة التي تُقرأ منها الجملة للترجمة")
        self.lbl_jp_lang.setFixedWidth(110)
        lrow.addWidget(self.lbl_jp_lang)
        self.cmb_jp_lang = QComboBox()
        self.cmb_jp_lang.currentIndexChanged.connect(self._jp_lang_changed)
        lrow.addWidget(self.cmb_jp_lang, 1)
        rl.addLayout(lrow)
        wrow = QHBoxLayout()
        self.lbl_jp_write = QLabel("اكتب العربية في:")
        self.lbl_jp_write.setToolTip("الخانة التي تُكتب فيها الترجمة العربية — اختر لغة لا تحتاجها لتبقى "
                                     "لغة المصدر سليمة في الملف (ثم اخترها من إعدادات اللعبة)")
        self.lbl_jp_write.setFixedWidth(110)
        wrow.addWidget(self.lbl_jp_write)
        self.cmb_jp_write = QComboBox()
        self.cmb_jp_write.currentIndexChanged.connect(self._jp_write_changed)
        wrow.addWidget(self.cmb_jp_write, 1)
        rl.addLayout(wrow)

        crow = QHBoxLayout()
        lbl = QLabel("اسم المتحدث:")
        lbl.setFixedWidth(82)
        crow.addWidget(lbl)
        self.cmb_jp_ctx = QComboBox()
        self.cmb_jp_ctx.currentIndexChanged.connect(self._jp_ctx_changed)
        crow.addWidget(self.cmb_jp_ctx, 1)
        rl.addLayout(crow)
        self.chk_jp_names = QCheckBox("ترجم الأسماء أيضاً — مرة واحدة لكل اسم")
        self.chk_jp_names.setToolTip("«Futaro» يظهر سطراً واحداً في الجدول، وترجمته تُكتب في كل مواضعه")
        self.chk_jp_names.toggled.connect(self._jp_names_changed)
        rl.addWidget(self.chk_jp_names)

        self.lbl_jp_linked = QLabel("حقول مرتبطة بالنص — تُحدَّث تلقائياً عند الحفظ:")
        rl.addWidget(self.lbl_jp_linked)
        self._jp_linked_box = QVBoxLayout()
        rl.addLayout(self._jp_linked_box)
        self.lbl_jp_where = QLabel("شرط — يستبعد ما ليس جملاً في المسار نفسه:")
        rl.addWidget(self.lbl_jp_where)
        self._jp_where_box = QVBoxLayout()
        rl.addLayout(self._jp_where_box)

        adv = QHBoxLayout()
        self.txt_jp_path = QLineEdit()
        self.txt_jp_path.setPlaceholderText("متقدّم: اكتب مساراً مثل scenes[*].texts[*][1][1][1] أو **.text")
        self.txt_jp_path.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute)
        self.txt_jp_path.returnPressed.connect(self._jp_apply_typed_path)
        adv.addWidget(self.txt_jp_path, 1)
        b = QPushButton("طبّق")
        b.clicked.connect(self._jp_apply_typed_path)
        adv.addWidget(b)
        rl.addLayout(adv)
        rl.addStretch(1)
        split.addWidget(right)
        split.setSizes([560, 480])
        lay.addWidget(split, 3)

        # ٣) المعاينة
        bottom = QGroupBox("٣) المعاينة — هذا فقط ما سيظهر في جدول الترجمة")
        bl = QVBoxLayout(bottom)
        self.lbl_jp_preview = QLabel("")
        self.lbl_jp_preview.setStyleSheet(f"font-weight:bold; color:{self._tok('text3', '#6c7494')};")
        bl.addWidget(self.lbl_jp_preview)
        self.tbl_jp_preview = self._make_table(["المفتاح", "السياق", "النص"])
        self.tbl_jp_preview.setColumnWidth(0, 250)
        self.tbl_jp_preview.setColumnWidth(1, 110)
        self.tbl_jp_preview.setMinimumHeight(130)
        bl.addWidget(self.tbl_jp_preview, 1)
        lay.addWidget(bottom, 2)
        self._jp_show_target()
        return page

    # ── تحميل الملف ─────────────────────────────────────────────
    def _jp_load(self):
        self._jp_ready = True
        self._jp_error = ""
        if not self.file_path or not os.path.exists(self.file_path):
            self._jp_index = None
            self._jp_error = "افتح ملف JSON أو YAML أو CSV أولاً."
        elif getattr(self, "_is_binary", False):
            self._jp_index = None
            self._jp_error = "هذا ملف ثنائي — اختر وضع «ثنائي بالمثال» أو افتح ملف JSON / YAML / CSV."
        elif self._jp_index is None:              # قد يكون مُحمَّلاً من فحص الوضع الافتراضي
            try:
                self._jp_index = JsonIndex.from_file(self.file_path)
            except (UnicodeDecodeError, ValueError, OSError) as exc:
                from file_handlers.tree_syntax import SYNTAX_LABELS, syntax_of
                self._jp_error = "الملف ليس {} صالحاً: {}".format(
                    SYNTAX_LABELS.get(syntax_of(self.file_path), "JSON"), exc)
            except Exception as exc:
                _swallowed()
                from file_handlers.tree_syntax import SYNTAX_LABELS, syntax_of
                self._jp_error = "الملف ليس {} صالحاً: {}".format(
                    SYNTAX_LABELS.get(syntax_of(self.file_path), "JSON"), exc)
        self._jp_fill_values()
        if self._jp_targets:
            self._jp_refresh_targets()
        else:
            self._jp_show_target()

    def _jp_fill_values(self, *_):
        t = self.tbl_jp_values
        t.setRowCount(0)
        ix = self._jp_index
        if ix is None:
            self.lbl_jp_values.setText(self._jp_error)
            return
        q = self.txt_jp_search.text().strip().casefold()
        only = self.chk_jp_sentences.isChecked()
        firsts, reps = {}, {}                    # القيمة المكرّرة (اسم شخصية) تظهر مرة واحدة
        for s in ix.scalars:
            if s.kind != "str" or not s.value.strip():
                continue
            if only and not sentence_like(s.value):
                continue
            if q and q not in s.value.casefold():
                continue
            if s.value in firsts:
                reps[s.value] += 1
                old = firsts[s.value]          # text/searchtext/speechtext بنفس الجملة ⇒ اعرض text
                if s.path[-1] == "text" and old.path[:-1] == s.path[:-1]:
                    firsts[s.value] = s
            else:
                firsts[s.value] = s
                reps[s.value] = 1
        total = len(firsts)
        rows = list(firsts.values())[:MAX_LIST]
        t.setRowCount(len(rows))
        for r, s in enumerate(rows):
            it = QTableWidgetItem(_one_line(s.value))
            it.setData(Qt.UserRole, s.path)
            it.setToolTip(s.value[:600])
            t.setItem(r, 0, it)
            n = reps[s.value]
            t.setItem(r, 1, QTableWidgetItem(format_path(list(s.path)) + ("   ×{:,}".format(n) if n > 1 else "")))
        all_str = sum(1 for s in ix.scalars if s.kind == "str")
        self.lbl_jp_values.setText(
            "{:,} قيمة نصية في الملف — المعروض {:,}{}".format(
                all_str, len(rows), " (ضيّق بالبحث)" if total > len(rows) else ""))

    # ── الأهداف ─────────────────────────────────────────────────
    def _jp_add_from_selection(self):
        if self._jp_index is None:
            return
        r = self.tbl_jp_values.currentRow()
        it = self.tbl_jp_values.item(r, 0) if r >= 0 else None
        if it is None:
            self.lbl_status.setText("اختر جملة من القائمة أولاً.")
            return
        self.jp_add_example(tuple(it.data(Qt.UserRole)))

    def jp_add_example(self, path):
        """مثال واحد ← هدف كامل بالاقتراحات (يُستدعى من الواجهة والاختبارات)."""
        ix = self._jp_index
        path = tuple(path)
        for t in self._jp_targets:                         # المثال داخل هدف موجود ⇒ اختره فقط
            if match_path(parse_path(t["path"]), path) is not None:
                self._jp_sel = self._jp_targets.index(t)
                self._jp_refresh_targets()
                self.lbl_status.setText("هذه الجملة داخل مسار موجود فعلاً.")
                return
        t = ix.auto_target(path)
        t["_example"] = path
        self._jp_targets.append(t)
        self._jp_sel = len(self._jp_targets) - 1
        self._jp_refresh_targets()

    def _jp_remove(self):
        if 0 <= self._jp_sel < len(self._jp_targets):
            del self._jp_targets[self._jp_sel]
            self._jp_sel = min(self._jp_sel, len(self._jp_targets) - 1)
            self._jp_refresh_targets()

    def _jp_refresh_targets(self):
        self._jp_busy = True
        self.lst_jp_targets.clear()
        for t in self._jp_targets:
            n = self._jp_index.count(t["path"]) if self._jp_index else 0
            QListWidgetItem("{}   ({:,})".format(t["path"], n), self.lst_jp_targets)
        if 0 <= self._jp_sel < len(self._jp_targets):
            self.lst_jp_targets.setCurrentRow(self._jp_sel)
        self._jp_busy = False
        self._jp_show_target()

    def _jp_select(self, row):
        if self._jp_busy:
            return
        self._jp_sel = row
        self._jp_show_target()

    def _jp_cur(self):
        return self._jp_targets[self._jp_sel] if 0 <= self._jp_sel < len(self._jp_targets) else None

    def _jp_example_of(self, t):
        ex = t.get("_example")
        if ex and match_path(parse_path(t["path"]), ex) is not None:
            return tuple(ex)
        if self._jp_index is not None:
            m = self._jp_index.matches(t["path"])
            if m:
                return m[0][0].path
        return tuple(ex or ())

    # ── عرض الهدف المختار ───────────────────────────────────────
    def _clear_layout(self, lay):
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()

    def _jp_show_target(self):
        t = self._jp_cur()
        has = t is not None and self._jp_index is not None
        for w in (self.cmb_jp_lang, self.cmb_jp_ctx, self.chk_jp_names, self.btn_jp_remove,
                  self.lbl_jp_lang, self.lbl_jp_linked, self.lbl_jp_where, self.cmb_jp_write, self.lbl_jp_write):
            w.setEnabled(has)
        self._clear_layout(self._jp_chips)
        self._clear_layout(self._jp_linked_box)
        self._clear_layout(self._jp_where_box)
        self._jp_busy = True
        self.cmb_jp_lang.clear()
        self.cmb_jp_write.clear()
        self.cmb_jp_ctx.clear()
        self.chk_jp_names.setChecked(bool(t and t.get("names")))
        self._jp_busy = False
        if not has:
            self.cmb_jp_write.setVisible(False)
            self.lbl_jp_write.setVisible(False)
            self.lbl_jp_count.setText("لا مسار بعد — انقر جملة من القائمة ثم «✚ هذا نص للترجمة»."
                                      if self._jp_index is not None else self._jp_error)
            self.lbl_jp_count.setStyleSheet(f"font-weight:bold; color:{self._tok('warning', '#fbbf24')};")
            self.txt_jp_path.setText(t["path"] if t else "")
            self._preview_jsonp()
            return
        ix = self._jp_index
        sug = self._jp_sugg = ix.suggest(t["path"])
        self.txt_jp_path.setText(t["path"])

        # الرقائق
        segs = parse_path(t["path"])
        c_ok = self._tok("success", "#34d399")
        c_txt = self._tok("text", "#eef1fb")
        c_key = self._tok("accent2", "#22d3ee")
        for i, sg in enumerate(segs):
            if isinstance(sg, int) or sg == ANY_IDX:
                b = QPushButton("[*]" if sg == ANY_IDX else "[%d]" % sg)
                b.setCheckable(True)
                b.setChecked(sg == ANY_IDX)
                b.setToolTip("الكل" if sg == ANY_IDX else "هذا العنصر فقط — انقر ليصير «الكل»")
                b.setStyleSheet("padding:2px 6px; color:%s;" % (c_ok if sg == ANY_IDX else c_txt))
                b.clicked.connect(lambda _c=False, k=i: self._jp_toggle_seg(k))
                self._jp_chips.addWidget(b)
            elif sg == ANY_KEY or isinstance(sg, str):
                b = QPushButton(".*" if sg == ANY_KEY else "." + sg)
                b.setCheckable(True)
                b.setChecked(sg == ANY_KEY)
                b.setToolTip("أي مفتاح" if sg == ANY_KEY else "هذا المفتاح فقط — انقر ليصير «أي مفتاح»")
                b.setStyleSheet("padding:2px 6px; color:%s;" % (c_ok if sg == ANY_KEY else c_key))
                b.clicked.connect(lambda _c=False, k=i: self._jp_toggle_seg(k))
                self._jp_chips.addWidget(b)
            else:
                lbl = QLabel(".**")
                self._jp_chips.addWidget(lbl)
        self._jp_chips.addStretch(1)
        self.lbl_jp_count.setText("{:,} سطراً بهذا المسار".format(sug["count"]))
        self.lbl_jp_count.setStyleSheet(
            "font-weight:bold; color:%s;" % self._tok("success" if sug["count"] else "warning",
                                                     "#34d399" if sug["count"] else "#fbbf24")
        )

        # اللغات الموازية
        self._jp_busy = True
        langs = sug.get("languages") or []
        self.cmb_jp_lang.setVisible(bool(langs))
        self.lbl_jp_lang.setVisible(bool(langs))
        for o in langs:
            self.cmb_jp_lang.addItem("{} — «{}»".format(o["script"], _one_line(o["sample"], 60)), o["path"])
            self.cmb_jp_lang.setItemData(self.cmb_jp_lang.count() - 1, o["path"], Qt.ToolTipRole)
            if o["current"]:
                self.cmb_jp_lang.setCurrentIndex(self.cmb_jp_lang.count() - 1)
        # خانة كتابة العربية (3.8.6): نفس الخانة، أو خانة لغة أخرى فتبقى لغة المصدر سليمة
        self.cmb_jp_write.setVisible(len(langs) >= 2)
        self.lbl_jp_write.setVisible(len(langs) >= 2)
        cur_lang = next((o for o in langs if o["current"]), None)
        self.cmb_jp_write.addItem("نفس الخانة — مكان {}".format(cur_lang["script"] if cur_lang else "المصدر"), "")
        for o in langs:
            if o["current"]:
                continue
            self.cmb_jp_write.addItem("مكان {} — «{}»".format(o["script"], _one_line(o["sample"], 50)), o["path"])
            self.cmb_jp_write.setItemData(self.cmb_jp_write.count() - 1, o["path"], Qt.ToolTipRole)
        wi = self.cmb_jp_write.findData(t.get("write") or "")
        self.cmb_jp_write.setCurrentIndex(max(wi, 0))

        # السياق
        self.cmb_jp_ctx.addItem("بلا سياق", "")
        cur_ctx = t.get("context") or ""
        known = False
        for c in sug.get("context") or []:
            self.cmb_jp_ctx.addItem("، ".join(_one_line(x, 20) for x in c["samples"][:3])
                                    + (" …" if c["distinct"] > 3 else ""), c["path"])
            self.cmb_jp_ctx.setItemData(self.cmb_jp_ctx.count() - 1, c["path"], Qt.ToolTipRole)
            known = known or c["path"] == cur_ctx
        if cur_ctx and not known:
            self.cmb_jp_ctx.addItem(cur_ctx, cur_ctx)
        i = self.cmb_jp_ctx.findData(cur_ctx)
        self.cmb_jp_ctx.setCurrentIndex(max(i, 0))
        self.chk_jp_names.setEnabled(bool(cur_ctx))
        self._jp_busy = False

        # المرتبط
        cur_links = {(l["path"], l["kind"], l["how"]) for l in t.get("linked") or []}
        links = sug.get("linked") or []
        self.lbl_jp_linked.setVisible(bool(links))
        for l in links:
            cb = QCheckBox("{} — الخانة {} في {:,} سطراً".format(l["label"], _iso(_last_seg(l["path"])), l["count"]))
            cb.setToolTip(l["path"])
            cb.setChecked((l["path"], l["kind"], l["how"]) in cur_links)
            cb.toggled.connect(lambda on, L=l: self._jp_link_toggled(L, on))
            self._jp_linked_box.addWidget(cb)
        # الشرط
        cur_where = {w["path"] for w in t.get("where") or []}
        wh = sug.get("where") or []
        self.lbl_jp_where.setVisible(bool(wh))
        for w in wh:
            cb = QCheckBox("{} — يستبعد {:,} قيمة ليست جملاً".format(_iso(w["label"]), w["removed"]))
            cb.setToolTip(w["path"])
            cb.setChecked(w["path"] in cur_where)
            cb.toggled.connect(lambda on, W=w: self._jp_where_toggled(W, on))
            self._jp_where_box.addWidget(cb)
        self._preview_jsonp()

    # ── تعديلات المستخدم ────────────────────────────────────────
    def _jp_reset_target(self, t, new_path):
        """مسار جديد ⇒ اقتراحات جديدة (السياق والمرتبط والشرط تتبع الخانة الجديدة)."""
        sug = self._jp_index.suggest(new_path)
        old_w = self._jp_write_index(t)
        t.pop("write", None)
        for o in sug.get("languages") or []:
            if old_w is not None and o["index"] == old_w and not o["current"]:
                t["write"] = o["path"]
        t["path"] = new_path
        t["context"] = sug["context"][0]["path"] if sug["context"] else ""
        t["names"] = bool(t.get("names")) and bool(t["context"])
        t["linked"] = [{"path": l["path"], "kind": l["kind"], "how": l["how"]} for l in sug["linked"]]
        t["where"] = [{"path": w["path"], "in": w["in"]} for w in sug.get("where") or []]
        self._invalidate()
        self._jp_refresh_targets()

    def _jp_toggle_seg(self, k):
        t = self._jp_cur()
        if t is None:
            return
        segs = parse_path(t["path"])
        ex = self._jp_example_of(t)
        sg = segs[k]
        if sg == ANY_IDX:
            segs[k] = ex[k] if k < len(ex) and isinstance(ex[k], int) else 0
        elif isinstance(sg, int):
            segs[k] = ANY_IDX
        elif sg == ANY_KEY:
            if k < len(ex) and isinstance(ex[k], str):
                segs[k] = ex[k]
            else:
                return
        elif isinstance(sg, str):
            segs[k] = ANY_KEY
        self._jp_reset_target(t, format_path(segs))

    def _jp_lang_changed(self, _i):
        if self._jp_busy:
            return
        t = self._jp_cur()
        p = self.cmb_jp_lang.currentData()
        if t is None or not p or p == t["path"]:
            return
        ex = list(self._jp_example_of(t))
        new_segs = parse_path(p)
        if len(ex) == len(new_segs):            # المثال يتبع الخانة الجديدة
            t["_example"] = tuple(n if not is_wild(n) else e for n, e in zip(new_segs, ex))
        self._jp_reset_target(t, p)

    @staticmethod
    def _jp_write_index(t):
        """رقم خانة لغة الكتابة (أو None) — الموضع الوحيد الذي يختلف فيه write عن path."""
        try:
            a, b = parse_path(t.get("path") or ""), parse_path(t.get("write") or "")
        except ValueError:
            return None
        diff = [y for x, y in zip(a, b) if x != y]
        return diff[0] if len(a) == len(b) and len(diff) == 1 and isinstance(diff[0], (int, str)) else None

    def _jp_write_changed(self, _i):
        if self._jp_busy:
            return
        t = self._jp_cur()
        if t is None:
            return
        p = self.cmb_jp_write.currentData() or ""
        if p and p != t.get("path"):
            t["write"] = p
        else:
            t.pop("write", None)
        self._invalidate()
        self._preview_jsonp()

    def _jp_ctx_changed(self, _i):
        if self._jp_busy:
            return
        t = self._jp_cur()
        if t is None:
            return
        t["context"] = self.cmb_jp_ctx.currentData() or ""
        if not t["context"]:
            t["names"] = False
        self.chk_jp_names.setEnabled(bool(t["context"]))
        self._invalidate()
        self._preview_jsonp()

    def _jp_names_changed(self, on):
        if self._jp_busy:
            return
        t = self._jp_cur()
        if t is None:
            return
        t["names"] = bool(on) and bool(t.get("context"))
        self._invalidate()
        self._preview_jsonp()

    def _jp_link_toggled(self, l, on):
        t = self._jp_cur()
        if t is None:
            return
        key = (l["path"], l["kind"], l["how"])
        t["linked"] = [x for x in t.get("linked") or [] if (x["path"], x["kind"], x["how"]) != key]
        if on:
            t["linked"].append({"path": l["path"], "kind": l["kind"], "how": l["how"]})
        self._invalidate()
        self._preview_jsonp()

    def _jp_where_toggled(self, w, on):
        t = self._jp_cur()
        if t is None:
            return
        t["where"] = [x for x in t.get("where") or [] if x["path"] != w["path"]]
        if on:
            t["where"].append({"path": w["path"], "in": w["in"]})
        self._invalidate()
        self._preview_jsonp()

    def _jp_apply_typed_path(self):
        if self._jp_index is None:
            return
        txt = self.txt_jp_path.text().strip()
        if not txt:
            return
        try:
            segs = parse_path(txt)
        except ValueError as exc:
            self.lbl_status.setText(str(exc))
            return
        if not segs:
            return
        p = format_path(segs)
        t = self._jp_cur()
        if t is None or not t.get("path"):
            t = {"path": p, "context": "", "names": False, "linked": []}
            self._jp_targets.append(t)
            self._jp_sel = len(self._jp_targets) - 1
        self._jp_reset_target(t, p)

    # ── النمط والمعاينة ─────────────────────────────────────────
    def _jsonp_pattern(self):
        if self._jp_index is None or not self._jp_targets:
            return None
        targets = []
        for t in self._jp_targets:
            c = {k: v for k, v in t.items() if not k.startswith("_")}
            if not c.get("where"):
                c.pop("where", None)
            targets.append(c)
        ext = os.path.splitext(self.file_path)[1].lower() if self.file_path else ""
        return {
            "name": self.txt_name.text().strip() or "نمطي",
            "type": JSON_PATHS_TYPE,
            "syntax": getattr(self._jp_index, "syntax", "json"),
            "priority": self.spn_prio.value(),
            "targets": targets,
            "signature": self._jp_index.root_keys()[:100],
            "extensions": [ext or ".json"],
            "skip_no_letters": True,
        }

    def _preview_jsonp(self):
        p = self._jsonp_pattern()
        if not p:
            self._fill_table(self.tbl_jp_preview, [])
            self.lbl_jp_preview.setText("انقر جملة من القائمة لتبدأ.")
            self.lbl_jp_preview.setStyleSheet(f"font-weight:bold; color:{self._tok('warning', '#fbbf24')};")
            return
        try:
            h = JsonPathsHandler(p)
            entries = h.load(self.file_path, index=self._jp_index)
        except Exception as exc:
            _swallowed()
            self.lbl_jp_preview.setText("تعذّرت المعاينة: {}".format(exc))
            return
        names = sum(1 for e in entries if e.get("type") == "json_path_name")
        linked = sum(len(t.get("linked") or []) for t in p["targets"])
        where = ""
        if h.writes_elsewhere and self.cmb_jp_write.currentIndex() > 0:
            where = " — العربية تُكتب في {}".format(self.cmb_jp_write.currentText().split(" — ")[0])
            if h.no_slot_count:
                where += " ({:,} سطر بلا خانة — يُستبعد)".format(h.no_slot_count)
        self.lbl_jp_preview.setText(
            "للترجمة: {:,}{} — مخفية ومحمية: {:,}{}{}".format(
                len(entries) - names, " + {:,} اسم".format(names) if names else "", h.hidden_count,
                " — {} حقل مرتبط يُحدَّث عند الحفظ".format(linked) if linked else "", where))
        self.lbl_jp_preview.setStyleSheet(f"font-weight:bold; color:{self._tok('success', '#34d399')};")
        self._fill_table(self.tbl_jp_preview,
                         [(e["key"], e.get("context", ""), e["value"]) for e in entries[:MAX_PREVIEW]])

    def _jp_load_pattern(self, p):
        """تحميل نمط محفوظ للتعديل."""
        self._jp_targets = [dict(t) for t in p.get("targets") or [] if isinstance(t, dict) and t.get("path")]
        self._jp_sel = 0 if self._jp_targets else -1
        if self._jp_index is not None and self._jp_ready:
            self._jp_refresh_targets()
        else:
            self._jp_show_target()
