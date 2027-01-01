#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج ملفات CSV / TSV - يحافظ على التنسيق
"""

import csv
import os
import re
from .base_handler import FileHandler, clean_raw, decode_keep


class CsvHandler(FileHandler):
    """معالج CSV مع حفظ التنسيق"""
    KEEP_BYTES = True


    def __init__(self):
        super().__init__()
        self.delimiter   = ","
        self.quotechar   = '"'
        self.quoting     = csv.QUOTE_MINIMAL   # ← نحفظ quoting الأصلي
        self.headers     = []
        self.all_rows    = []
        self.translatable_columns = []
        self.has_header  = True
        self.original_content = ""
        self.line_ending = "\n"
        self._cells      = []      # صفوف من (start, end, quoted, value)
        self.key_column  = None
        self.single_column = False

    DELIMITERS = (",", "\t", ";", "|")
    NO_DELIMITER = "\x00"          # ملف بعمود واحد
    KEY_HEADERS = {"key", "keys", "id", "ids", "string_id", "stringid", "identifier", "tag", "label_id"}
    HEADER_WORDS = {
        "id", "key", "keys", "name", "text", "source", "target", "translation", "original",
        "string", "value", "label", "title", "desc", "description", "comment", "context",
        "note", "notes", "message", "msg", "dialog", "dialogue", "speaker", "character",
        "english", "arabic", "french", "german", "spanish", "italian", "japanese", "korean",
        "chinese", "russian", "portuguese", "turkish", "polish", "locale", "language", "lang",
        "en", "ar", "fr", "de", "es", "it", "ja", "jp", "ko", "kr", "zh", "ru", "pt", "tr", "pl",
    }
    _IDENT_RE = re.compile(r"^[A-Za-z0-9]+(?:[_.:/\-][A-Za-z0-9]+)*$")

    def load(self, file_path):
        self.file_path = file_path
        self.encoding = self.detect_encoding(file_path)
        self.entries = []
        self.headers, self.all_rows, self.translatable_columns = [], [], []
        self._cells = []
        self.key_column = None

        # البايتات كما هي: لا تحويل لنهايات الأسطر (وإلا يضيع نوعها)
        self.load_raw(file_path)
        self.original_content = decode_keep(self.original_bytes, self.encoding)
        text = self.original_content

        # كشف نهاية السطر
        if "\r\n" in text:
            self.line_ending = "\r\n"
        elif "\r" in text and "\n" not in text:
            self.line_ending = "\r"
        else:
            self.line_ending = "\n"

        self._detect_delimiter(file_path)
        self._cells = self._scan(text, self.delimiter, self.quotechar)
        rows = [[c[3] for c in row] for row in self._cells]
        if not any(rows):
            return self.entries

        first = next(i for i, r in enumerate(rows) if r)
        self.has_header = self._looks_like_header(rows, first)
        width = max(len(r) for r in rows)
        start = 0
        if self.has_header:
            self.headers = rows[first]
            start = first + 1
        else:
            self.headers = ["Column_{}".format(i) for i in range(width)]
        self.all_rows = rows
        self._detect_columns([r for r in rows[start:] if r])

        for ri in range(start, len(rows)):
            row = rows[ri]
            for ci in self.translatable_columns:
                if ci < len(row):
                    val = row[ci].strip()
                    if val and self._ok(val):
                        cn = self.headers[ci] if ci < len(self.headers) else "Col_{}".format(ci)
                        entry = {
                            "key": "R{}_C{}_{}".format(ri + 1, ci + 1, cn),
                            "value": val, "row": ri, "col": ci,
                            "type": "cell", "column_name": cn
                        }
                        if (self.key_column is not None and self.key_column != ci
                                and self.key_column < len(row)):
                            entry["path"] = row[self.key_column].strip()   # معرّف السطر للسياق
                        self.entries.append(entry)
        for e in self.entries:          # لا رموز بديلة خارج المعالج
            for k, v in e.items():
                e[k] = clean_raw(v)
        return self.entries

    @staticmethod
    def _scan(text, delim, quote='"', max_rows=None):
        """صفوف من خلايا (start, end, quoted, value) بمواضعها في النص — قواعد RFC 4180.

        المواضع تتيح للحفظ استبدال الخلية المترجمة وحدها، فيبقى كل ما عداها (التنصيص،
        المسافات، السطر الأخير بلا نهاية) كما هو بايتاً ببايت. السطر الفارغ = صف []."""
        rows, row = [], []
        n = len(text)
        i = 1 if text.startswith("\ufeff") else 0
        while i <= n:
            start = i
            if i < n and text[i] == quote:
                buf = []
                j = i + 1
                while j < n:
                    ch = text[j]
                    if ch == quote:
                        if j + 1 < n and text[j + 1] == quote:
                            buf.append(quote)
                            j += 2
                            continue
                        j += 1
                        break
                    buf.append(ch)
                    j += 1
                while j < n and text[j] != delim and text[j] not in "\r\n":
                    buf.append(text[j])              # نص بعد علامة الإغلاق (ملف غير منضبط)
                    j += 1
                row.append((start, j, True, "".join(buf)))
            else:
                j = i
                while j < n and text[j] != delim and text[j] not in "\r\n":
                    j += 1
                row.append((start, j, False, text[start:j]))
            if j < n and text[j] == delim:
                i = j + 1
                continue
            # نهاية صف
            if len(row) == 1 and row[0][0] == row[0][1]:
                row = []                             # سطر فارغ
            rows.append(row)
            row = []
            if max_rows and len(rows) >= max_rows:
                break
            if j >= n:
                break
            i = j + 2 if text.startswith("\r\n", j) else j + 1
            if i >= n:
                break
        return rows

    def _detect_delimiter(self, path):
        """الفاصل الذي يقسم «كل» الأسطر إلى العدد نفسه من الأعمدة.

        csv.Sniffer كان يختار حرفاً من داخل النص («;» في جملة، أو حتى حرف مسافة) فيظهر
        الملف عموداً واحداً أو أعمدة مقطّعة. هنا نجرّب كل مرشح فعلياً ونقيس الاتساق."""
        sample = self.original_content[:200000]
        is_tsv = bool(path) and str(path).lower().endswith(".tsv")
        best, best_score = None, 0.0
        for d in self.DELIMITERS:
            if d not in sample:
                continue
            rows = [r for r in self._scan(sample, d, self.quotechar, max_rows=200) if r]
            if len(rows) > 1 and len(sample) == 200000:
                rows = rows[:-1]                     # آخر صف قد يكون مقطوعاً بحدّ العيّنة
            widths = [len(r) for r in rows]
            if not widths:
                continue
            mode = max(set(widths), key=widths.count)
            if mode < 2:
                continue
            ratio = widths.count(mode) / len(widths)
            # «Hello; how are you?»: فاصلة يتبعها فراغ = علامة ترقيم في جملة لا فاصل أعمدة
            later = [c for r in rows for c in r[1:] if not c[2] and c[3]]
            prose = d in ",;" and later and sum(c[3][:1] == " " for c in later) > len(later) / 2
            if prose and ratio < 1.0:
                continue
            # الصف الأول (العناوين) يحدد العرض: نتسامح مع صفوف ناقصة/زائدة تحته
            if ratio < (0.5 if widths[0] == mode else 0.75):
                continue
            score = ratio + min(mode, 10) * 0.001 + (0.05 if d == "\t" else 0) \
                + (1 if is_tsv and d == "\t" else 0)
            if score > best_score:
                best, best_score = d, score
        self.single_column = best is None
        if best is None:
            # قائمة نصوص بعمود واحد: لا فاصل، فلا تُقطَّع الجملة عند فاصلتها
            best = "\t" if is_tsv else self.NO_DELIMITER
        self.delimiter = best

    def _looks_like_header(self, rows, first):
        """هل الصف الأول عناوين أعمدة؟ بلا تخمين Sniffer الذي يخطئ في الملفات النصية."""
        head = [c.strip() for c in rows[first]]
        data = [r for r in rows[first + 1:first + 60] if r]
        if len(head) < 2 or not data or not all(head):
            return False                             # عمود واحد/سطر واحد/خانة عنوان فارغة
        if len(set(h.lower() for h in head)) != len(head):
            return False                             # العناوين لا تتكرر
        low = [h.lower().strip("_ -") for h in head]
        if any(h in self.HEADER_WORDS or re.fullmatch(r"[a-z]{2}[-_][a-z]{2}", h) for h in low):
            return True
        if any(len(h) > 40 or re.search(r"[.!?…]$|\d{3,}", h) for h in head):
            return False                             # جملة أو رقم = بيانات
        # عنوان نصي فوق عمود أرقام
        for ci, h in enumerate(head):
            col = [r[ci].strip() for r in data if ci < len(r) and r[ci].strip()]
            if col and all(re.fullmatch(r"[-+]?\d+(?:[.,]\d+)?", v) for v in col) \
                    and not re.fullmatch(r"[-+]?\d+(?:[.,]\d+)?", h):
                return True
        # الصف الأول يشبه بقية الصفوف في عمود المعرّفات ⇒ بيانات (START,Start Game)
        col0 = [r[0].strip() for r in data if r and r[0].strip()]
        if col0 and self._IDENT_RE.match(head[0]):
            shape = lambda v: ("U" if v.isupper() else "l" if v.islower() else "m") + ("_" if "_" in v else "")
            if all(self._IDENT_RE.match(v) for v in col0) \
                    and shape(head[0]) in {shape(v) for v in col0} \
                    and any(" " in h for h in head[1:]):
                return False
        # كلها كلمات قصيرة بشكل معرّفات، وتحتها نصوص بمسافات ⇒ عناوين
        if all(self._IDENT_RE.match(h) for h in head):
            if any(" " in c for r in data for c in r):
                return not any(" " in h for h in head)
        return False

    def _is_key_column(self, data, ci):
        vals = [r[ci].strip() for r in data if ci < len(r) and r[ci].strip()]
        head = self.headers[ci].strip().lower() if self.has_header and ci < len(self.headers) else ""
        if head in self.KEY_HEADERS and vals and all(" " not in v for v in vals):
            return True
        if len(vals) < 2 or len(set(vals)) != len(vals):
            return False
        return all(self._IDENT_RE.match(v) and (len(v) > 24 or "_" in v or "." in v or v.isupper()
                                              or v.isdigit() or re.search(r"\d", v))
                   for v in vals)

    def _detect_columns(self, data):
        if not data:
            self.translatable_columns = list(range(len(self.headers)))
            return
        kw = ["text", "name", "description", "desc", "title", "label",
              "message", "msg", "string", "value", "content",
              "dialog", "dialogue", "tooltip", "hint", "caption"]
        nc = max(len(r) for r in data) if data else 0
        self.translatable_columns = []
        for ci in range(nc):
            if nc > 1 and self.key_column is None and ci == 0 and self._is_key_column(data, ci):
                self.key_column = ci                 # عمود المعرّفات: مرجع للّعبة لا يُترجم
                continue
            if ci < len(self.headers) and any(k in self.headers[ci].lower() for k in kw):
                self.translatable_columns.append(ci)
                continue
            tc = 0
            ss = min(20, len(data))
            for r in data[:ss]:
                if ci < len(r) and r[ci].strip() and re.search(r'[^\W\d_]', r[ci]) and len(r[ci]) > 3:
                    tc += 1
            if tc > ss * 0.3:
                self.translatable_columns.append(ci)
        if not self.translatable_columns:
            self.translatable_columns = [ci for ci in range(nc) if ci != self.key_column]

    def _ok(self, t):
        if not t or len(t.strip()) < 2:
            return False
        if re.match(r'^[\d\s.\-_/\\,;:]+$', t):
            return False
        return bool(re.search(r'[^\W\d_]', t))

    def _format_cell(self, value, was_quoted):
        q = self.quotechar
        need = (was_quoted or self.delimiter in value or q in value
                or "\n" in value or "\r" in value or value != value.strip())
        return q + value.replace(q, q + q) + q if need else value

    def save(self, file_path, entries, encoding="utf-8"):
        """يستبدل الخلايا المترجمة في مواضعها؛ ما لم يُترجم يبقى بايتاً ببايت."""
        text = self.original_content
        spans = []
        seen = set()
        for e in entries:
            r, c = e.get("row", -1), e.get("col", -1)
            tr = e.get("translated", "")
            if not tr or tr == e.get("value", "") or (r, c) in seen:
                continue
            if not (0 <= r < len(self._cells) and 0 <= c < len(self._cells[r])):
                continue
            start, end, quoted, value = self._cells[r][c]
            if clean_raw(value.strip()) != e.get("value", ""):
                continue                    # تقدّم من نسخة أخرى للملف — لا نكتب في خلية مختلفة
            seen.add((r, c))
            out_val = tr
            if tr == tr.strip() and value != value.strip():
                lead = value[:len(value) - len(value.lstrip())]
                trail = value[len(value.rstrip()):]
                out_val = lead + tr + trail
            spans.append((start, end, self._format_cell(out_val, quoted)))
        spans.sort()
        parts, cur = [], 0
        for start, end, new in spans:
            parts.append(text[cur:start])
            parts.append(new)
            cur = end
        parts.append(text[cur:])
        with open(file_path, "w", encoding=encoding, errors="gft_replace", newline="") as f:
            f.write("".join(parts))

    def get_file_info(self):
        return {
            "format": "CSV", "encoding": self.encoding,
            "delimiter": "—" if self.single_column else repr(self.delimiter), "has_header": self.has_header,
            "columns": len(self.headers), "rows": len(self.all_rows),
            "translatable_columns": len(self.translatable_columns),
            "total_entries": len(self.entries),
            "file_size": os.path.getsize(self.file_path) if self.file_path else 0,
        }
