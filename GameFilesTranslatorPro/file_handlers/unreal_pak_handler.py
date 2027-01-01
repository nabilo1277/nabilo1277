#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
معالج حزم Unreal Engine (.pak)

يفتح الحزمة، يبحث فيها عن كل ملفات *.locres (Game.locres وغيرها لكل لغة)
وعن أزواج ‎.uasset + .uexp‎ من نوع DataTable (مثل DT_Translation_* في Manor Lords)،
يستخرجها تلقائياً (مع فك التشفير/الضغط) ويعرض نصوصها للترجمة.
عند الحفظ تُبنى حزمة جديدة: بيانات الحزمة الأصلية كما هي + الملفات المعدّلة
+ فهرس جديد — فلا يُمس أي ملف آخر في الحزمة.

الحزم المشفّرة تحتاج مفتاح AES-256 (يُمرَّر عبر set_key()).

Unreal Engine 5:
  • الحزم حتى V13 (UE 5.7+) مدعومة.
  • ألعاب IoStore (.utoc/.ucas): ملفات الترجمة .locres تبقى دائماً داخل الـ .pak المرافق،
    أما .ucas فتحوي الأصول (Zen packages) فقط. لذلك فتح .utoc/.ucas يحوَّل إلى الـ .pak.
  • المخرَج يُسمّى ‎…_P.pak‎ (أولوية الترقيع في المحرك فيطغى على الأصل)، وفي ألعاب IoStore
    تُنسخ global.utoc/global.ucas بنفس اسمه لأن المحرك لا يركّب .pak بلا .utoc مرافق (UE 5.6+).
"""

from utils.errors import swallowed as _swallowed

import os
import shutil
from collections import Counter

from .base_handler import FileHandler
from .locres_handler import LocresHandler
from .uasset_handler import UassetHandler
from .uasset_format import PACKAGE_TAG_BYTES
from .pak_format import PakFile, PakError, PakEncryptedError, parse_aes_key

__all__ = ["UnrealPakHandler", "PakError", "PakEncryptedError",
           "iostore_sibling_pak", "is_iostore_pak", "find_locres_paks"]


# ── UE5 IoStore ──────────────────────────────────────────────
def iostore_sibling_pak(path: str):
    """لملف .utoc/.ucas: مسار الـ .pak المرافق (بنفس الاسم) إن وُجد، وإلا None."""
    base, ext = os.path.splitext(path)
    if ext.lower() not in (".utoc", ".ucas"):
        return None
    for cand in (base + ".pak", base + ".PAK"):
        if os.path.isfile(cand):
            return cand
    return None


def is_iostore_pak(path: str) -> bool:
    """هل هذه الحزمة جزء من حاوية IoStore (بجانبها .utoc بنفس الاسم)؟"""
    base = os.path.splitext(path)[0]
    return os.path.isfile(base + ".utoc") or os.path.isfile(base + ".UTOC")


def find_locres_paks(path: str, key=None, oodle=None, limit: int = 80) -> list:
    """يفحص فهارس حزم .pak المجاورة فقط ويرجع [(اسم الحزمة، عدد ملفات locres)].
    الحزم المشفّرة بلا مفتاح صحيح أو التالفة تُتجاوز بصمت."""
    folder = os.path.dirname(os.path.abspath(path))
    me = os.path.normcase(os.path.abspath(path))
    try:
        names = sorted(n for n in os.listdir(folder) if n.lower().endswith(".pak"))
    except OSError:
        return []
    found = []
    for n in names[:limit]:
        full = os.path.join(folder, n)
        if os.path.normcase(full) == me:
            continue
        try:
            pf = PakFile.open(full, key=key, oodle=oodle)
        except Exception:
            _swallowed()
            continue
        cnt = sum(1 for p in pf.entries if p.lower().endswith(".locres"))
        if cnt:
            found.append((n, cnt))
    return found


class UnrealPakHandler(FileHandler):
    """معالج حزم .pak من Unreal Engine (يستخرج ويعيد بناء ملفات .locres)."""

    SUPPORTED_EXTENSIONS = [".pak"]

    def __init__(self):
        super().__init__()
        self.encoding = "utf-8"
        self.has_bom = False
        self.assets: list[dict] = []          # ملفات locres داخل الحزمة (للّوحة اليسارية)
        self.type_counts: Counter = Counter() # باقي ملفات الحزمة حسب الامتداد
        self.generic_mono = False             # (غير مستخدم هنا — للتوافق مع اللوحة)
        self.aes_key: bytes | None = None
        self.oodle_path: str | None = None
        self.pak: PakFile | None = None
        self._subs: dict[int, LocresHandler] = {}
        self.last_save_note = ""
        self.fonts: list[dict] = []                  # خطوط Unreal داخل الحزمة (.ufont / .ttf / .otf / .uexp)
        self.font_replacements: dict = {}            # pak_path → مسار ملف الخط البديل
        self._font_src = None
        self.uasset_source_column = 0                # أعمدة DataTable (uasset): قراءة/كتابة
        self.uasset_target_column = None
        self.read_written = False                    # المدقّق بعد الحفظ: اقرأ من عمود الهدف

    @property
    def writes_elsewhere(self) -> bool:
        t = self.uasset_target_column
        return t is not None and t != self.uasset_source_column and any(
            a.get("kind") == "uasset" for a in self.assets)

    def set_uasset_columns(self, source_column=0, target_column=None):
        """عمودا القراءة/الكتابة في جداول DataTable داخل الحزمة (target None = نفس المصدر)."""
        self.uasset_source_column = int(source_column or 0)
        self.uasset_target_column = None if target_column is None else int(target_column)
        return self

    # ── المفتاح ──────────────────────────────────────────────
    def set_key(self, text):
        """يضبط مفتاح AES من نص hex/base64. يرفع PakEncryptedError إن كان غير صالح."""
        self.aes_key = parse_aes_key(text) if text else None

    # ── الكشف ────────────────────────────────────────────────
    @classmethod
    def can_handle(cls, file_path: str) -> bool:
        return os.path.splitext(file_path)[1].lower() in cls.SUPPORTED_EXTENSIONS

    @classmethod
    def can_handle_content(cls, file_path: str) -> bool:
        """هل الملف يحمل توقيع Unreal Pak فعلياً؟"""
        return cls.can_handle(file_path) and PakFile.looks_like_unreal_pak(file_path)

    # ── القراءة ──────────────────────────────────────────────
    @staticmethod
    def _short_name(path: str) -> str:
        parts = path.replace("\\", "/").split("/")
        return "/".join(parts[-3:])            # Game/en/Game.locres (الثقافة ظاهرة في اللوحة)

    def load(self, file_path: str) -> list:
        self.file_path = file_path
        self.original_bytes = b""
        self.original_content = ""
        self.entries, self.assets, self._subs = [], [], {}
        self.type_counts = Counter()
        self.fonts = []
        if self._font_src != file_path:
            self.font_replacements = {}
            self._font_src = file_path

        self.pak = PakFile.open(file_path, key=self.aes_key, oodle=self.oodle_path)
        pak = self.pak

        loc_paths = []
        font_candidates = []
        dt_pairs = self._find_uasset_pairs(pak)
        for p in pak.entries:
            low = p.lower()
            if low.endswith(".locres"):
                loc_paths.append(p)
            else:
                ext = os.path.splitext(p)[1].lower() or "(بلا امتداد)"
                self.type_counts[ext] += 1
                if ext in (".ufont", ".ttf", ".otf", ".ttc"):
                    font_candidates.append((p, ext, False))
                elif ext == ".uexp" and ("font" in low or "slate" in low):
                    font_candidates.append((p, ext, True))
        loc_paths.sort(key=str.lower)
        font_candidates.sort(key=lambda x: x[0].lower())

        if not loc_paths and not dt_pairs:
            top = ", ".join(f"{e} ×{n}" for e, n in self.type_counts.most_common(5))
            msg = f"لا توجد ملفات locres داخل هذه الحزمة ({len(pak.entries)} ملف: {top}).\n"
            others = find_locres_paks(file_path, key=self.aes_key, oodle=self.oodle_path)
            if others:
                lst = "\n".join(f"   • {n}  ({c} ملف locres)" for n, c in others[:8])
                msg += "ملفات الترجمة موجودة في حزمة أخرى بنفس المجلد — افتحها بدلاً من هذه:\n" + lst
            elif is_iostore_pak(file_path):
                msg += ("هذه لعبة Unreal Engine 5 بنظام IoStore، ولم يُعثر على ملفات locres في أي حزمة مجاورة.\n"
                        "يبدو أن اللعبة تحفظ نصوصها داخل الأصول نفسها (StringTable / DataTable داخل حاوية UCAS)، "
                        "وهذا النوع غير مدعوم بعد.")
            else:
                msg += ("غالباً نصوص اللعبة في حزمة أخرى (جرّب pakchunk0 أو الحزمة الأكبر)، "
                        "أو أن اللعبة لا تستخدم نظام Localization القياسي.")
            raise ValueError(msg)

        enc_error = None
        with open(file_path, "rb") as f:
            for path in loc_paths:
                a = {"id": len(self.assets), "name": self._short_name(path), "type": "locres",
                     "path_id": len(self.assets), "file": path, "kind": "locres",
                     "fmt": "", "count": 0, "status": ""}
                self.assets.append(a)
                try:
                    data = pak.read_entry(f, pak.entries[path])
                    sub = LocresHandler()
                    ents = sub.load_bytes(data, path_prefix=f'{a["id"]}:')
                except PakEncryptedError as exc:
                    enc_error = enc_error or exc
                    a["status"] = "مشفّر — مفتاح AES مطلوب"
                    continue
                except Exception as exc:
                    _swallowed()
                    a["status"] = str(exc)[:80]
                    continue
                a["fmt"] = sub.get_file_info()["format"].replace("Unreal Engine .locres - ", "")
                a["count"] = len(ents)
                self._subs[a["id"]] = sub
                for e in ents:
                    e["asset"] = a["id"]
                    e["unity_kind"] = "locres"      # للتوافق مع اللوحة اليسارية المشتركة
                    self.entries.append(e)

            # ── جداول DataTable (uasset + uexp) ──
            enc_error = self._load_datatables(f, pak, dt_pairs) or enc_error

            # ── فحص خطوط Unreal داخل الحزمة (.ufont / .ttf / .otf / .uexp) ──
            self._scan_unreal_fonts(f, pak, font_candidates)

        if not self._subs and enc_error:
            raise enc_error
        if not self._subs:
            bad = "; ".join(f'{a["name"]}: {a["status"]}' for a in self.assets[:3])
            raise ValueError(f"تعذّر قراءة أي ملف نصوص (locres / DataTable) من الحزمة. {bad}")
        return self.entries

    # ── جداول DataTable المطبوخة (.uasset + .uexp) داخل الحزمة ───
    @staticmethod
    def _find_uasset_pairs(pak: PakFile) -> list:
        """[(مسار uasset, مسار uexp)] المرشّحة للفحص. الحزم الكبيرة (آلاف الأصول) تُفحص بالاسم فقط."""
        from utils.pak_explorer import is_translation_candidate
        lower = {p.lower(): p for p in pak.entries}
        pairs = []
        for p in pak.entries:
            if p.lower().endswith(".uasset"):
                ux = lower.get(p[:-7].lower() + ".uexp")
                if ux:
                    pairs.append((p, ux))
        if len(pairs) > 400:
            pairs = [pr for pr in pairs if is_translation_candidate(pr[0])]
        pairs.sort(key=lambda x: x[0].lower())
        return pairs

    def _load_datatables(self, f_handle, pak: PakFile, pairs: list):
        """يقرأ جداول DataTable ويضيفها للأصول والنصوص. يرجع PakEncryptedError إن صادفه."""
        from utils.pak_explorer import is_translation_candidate
        enc_error = None
        consumed = []
        for ua_path, ux_path in pairs:
            cand = is_translation_candidate(ua_path)
            aid = len(self.assets)
            a = {"id": aid, "name": self._short_name(ua_path), "type": "DataTable",
                 "path_id": aid, "file": ua_path, "file_uexp": ux_path, "kind": "uasset",
                 "fmt": "", "count": 0, "status": ""}
            try:
                ua = pak.read_entry(f_handle, pak.entries[ua_path])
                if ua[:4] != PACKAGE_TAG_BYTES:
                    continue
                ux = pak.read_entry(f_handle, pak.entries[ux_path])
                sub = UassetHandler().configure(self.uasset_source_column, self.uasset_target_column)
                sub.read_written = self.read_written
                ents = sub.load_bytes(ua, ux, path_prefix=f"{aid}:")
            except PakEncryptedError as exc:
                enc_error = enc_error or exc
                if cand:
                    a["status"] = "مشفّر — مفتاح AES مطلوب"
                    self.assets.append(a)
                continue
            except Exception as exc:                 # ليس DataTable نصياً (Blueprint…): يُتجاوز بصمت
                _swallowed()
                if cand:
                    a["status"] = str(exc)[:80]
                    self.assets.append(a)
                continue
            if not ents:
                continue
            a["count"] = len(ents)
            a["fmt"] = f"{sub.get_file_info()['columns']} عموداً"
            self.assets.append(a)
            self._subs[aid] = sub
            consumed.append((ua_path, ux_path))
            for e in ents:
                e["asset"] = aid
                e["unity_kind"] = "uasset"
                self.entries.append(e)
        for ua_path, ux_path in consumed:            # لا تُعدّ ضمن «كائنات أخرى» في اللوحة
            for p in (ua_path, ux_path):
                ext = os.path.splitext(p)[1].lower()
                if self.type_counts.get(ext):
                    self.type_counts[ext] -= 1
                    if self.type_counts[ext] <= 0:
                        del self.type_counts[ext]
        return enc_error

    # ── خطوط Unreal داخل الحزمة (.ufont / .ttf / .otf / .uexp) ───
    def _scan_unreal_fonts(self, f_handle, pak: PakFile, candidates: list):
        from utils.font_bytes import detect_font_kind, extract_unreal_uexp_font_bytes
        for path, ext, is_uexp in candidates:
            entry = pak.entries.get(path)
            if entry is None:
                continue
            try:
                raw = pak.read_entry(f_handle, entry)
            except Exception:
                _swallowed()
                continue
            if is_uexp:
                found = extract_unreal_uexp_font_bytes(raw)
                if found is None:
                    continue
                font_bytes, _off, _flen, _w = found
                fkind = detect_font_kind(font_bytes) or "TTF"
                self.fonts.append({
                    "id": len(self.fonts),
                    "name": os.path.splitext(os.path.basename(path))[0] + " (.uexp)",
                    "key": path,
                    "path_id": len(self.fonts),
                    "size": len(font_bytes),
                    "kind": f"UFontFace ({fkind})",
                    "baked": False,
                    "is_tmp": False,
                    "is_unreal": True,
                    "uexp_inline": True,
                    "pak_path": path,
                })
            else:
                fkind = detect_font_kind(raw) or ext.lstrip(".").upper()
                self.fonts.append({
                    "id": len(self.fonts),
                    "name": os.path.basename(path),
                    "key": path,
                    "path_id": len(self.fonts),
                    "size": len(raw),
                    "kind": f"ufont ({fkind})" if ext == ".ufont" else fkind,
                    "baked": False,
                    "is_tmp": False,
                    "is_unreal": True,
                    "uexp_inline": False,
                    "pak_path": path,
                })

    def set_font_replacement(self, font_id: int, font_path: str) -> str:
        """يخصّص ملف خط (TTF/OTF/TTC) بديلاً لخط Unreal داخل الحزمة."""
        from utils.font_bytes import detect_font_kind
        if not (0 <= font_id < len(self.fonts)):
            raise ValueError("رقم الخط غير موجود في هذه الحزمة.")
        size = os.path.getsize(font_path)
        if size <= 0 or size > (64 << 20):
            raise ValueError("حجم ملف الخط غير معقول (فارغ أو أكبر من 64 ميغابايت).")
        kind = detect_font_kind(font_path)
        if not kind:
            raise ValueError("الملف ليس خط TTF/OTF/TTC صالحاً.")
        self.font_replacements[self.fonts[font_id]["key"]] = font_path
        return kind

    def clear_font_replacement(self, font_id: int):
        if 0 <= font_id < len(self.fonts):
            k = self.fonts[font_id]["key"]
            self.font_replacements.pop(k, None)

    def font_replacement_for(self, font_id: int) -> str:
        if 0 <= font_id < len(self.fonts):
            k = self.fonts[font_id]["key"]
            return self.font_replacements.get(k, "")
        return ""

    def extract_fonts(self, font_ids, out_dir: str):
        """يستخرج الخطوط الأصلية (.ufont / .ttf / .otf / .uexp) من حزمة Unreal إلى ملفات TTF/OTF."""
        from utils.font_bytes import detect_font_kind, extract_unreal_uexp_font_bytes
        from file_handlers.unity_bundle_handler import safe_font_filename
        if self.pak is None or not self.file_path:
            return [], []
        ids = [i for i in font_ids if 0 <= i < len(self.fonts)]
        if not ids:
            return [], []
        os.makedirs(out_dir, exist_ok=True)
        ext_map = {"TTF": ".ttf", "OTF": ".otf", "TTC": ".ttc"}
        saved, skipped, used = [], [], set()
        with open(self.file_path, "rb") as fh:
            for i in ids:
                f = self.fonts[i]
                pak_path = f["pak_path"]
                entry = self.pak.entries.get(pak_path)
                if entry is None:
                    skipped.append((f["name"], "لم يُعثر عليه في الحزمة"))
                    continue
                try:
                    raw = self.pak.read_entry(fh, entry)
                    if f.get("uexp_inline"):
                        found = extract_unreal_uexp_font_bytes(raw)
                        data = found[0] if found else b""
                    else:
                        data = raw
                except Exception as exc:
                    _swallowed()
                    skipped.append((f["name"], f"تعذّرت قراءته: {exc}"))
                    continue
                if not data:
                    skipped.append((f["name"], "لا بيانات خط قابلة للاستخراج"))
                    continue
                kind = detect_font_kind(data)
                ext = ext_map.get(kind, ".ttf")
                stem = os.path.splitext(f["name"].replace(" (.uexp)", ""))[0]
                base = safe_font_filename(stem)
                out_p, n = os.path.join(out_dir, base + ext), 1
                while out_p.lower() in used or os.path.exists(out_p):
                    if os.path.exists(out_p) and out_p.lower() not in used:
                        with open(out_p, "rb") as cur_f:
                            if cur_f.read() == data:
                                break
                    n += 1
                    out_p = os.path.join(out_dir, f"{base}_{n}{ext}")
                used.add(out_p.lower())
                with open(out_p, "wb") as out_f:
                    out_f.write(data)
                saved.append((f["name"], out_p))
        return saved, skipped

    # ── الحفظ ────────────────────────────────────────────────
    def build_replacements(self, entries) -> dict:
        """{مسار داخل الحزمة: bytes جديدة} لملفات locres والخطوط المستبدلة."""
        from utils.font_bytes import patch_unreal_uexp_font_bytes
        repl = {}
        for a in self.assets:
            sub = self._subs.get(a["id"])
            if sub is None:
                continue
            mine = [e for e in (entries or []) if e.get("asset") == a["id"]]
            if a.get("kind") == "uasset":
                new_ua, new_ux = sub.build_bytes(mine)
                if new_ua != sub.uasset_bytes:
                    repl[a["file"]] = new_ua
                if new_ux != sub.uexp_bytes:
                    repl[a["file_uexp"]] = new_ux
                continue
            new = sub.build_bytes(mine)
            if new != sub.original_bytes:
                repl[a["file"]] = new

        if self.font_replacements and self.pak is not None and self.file_path:
            with open(self.file_path, "rb") as fh:
                for f in self.fonts:
                    k = f["key"]
                    new_font_bytes = b""
                    if k in self.font_replacements:
                        fpath = self.font_replacements[k]
                        try:
                            with open(fpath, "rb") as rfh:
                                new_font_bytes = rfh.read()
                        except OSError:
                            _swallowed()
                            continue
                    if not new_font_bytes:
                        continue
                    if f.get("uexp_inline"):
                        entry = self.pak.entries.get(k)
                        if entry is not None:
                            try:
                                orig_uexp = self.pak.read_entry(fh, entry)
                                repl[k] = patch_unreal_uexp_font_bytes(orig_uexp, new_font_bytes)
                            except Exception:
                                _swallowed()
                    else:
                        repl[k] = bytes(new_font_bytes)
        return repl

    def save(self, file_path: str, entries: list, encoding: str = "utf-8"):
        if self.pak is None:
            raise ValueError("لم يتم تحميل أي حزمة.")
        repl = self.build_replacements(entries)
        if not repl:                              # لا تعديل → نسخة مطابقة
            shutil.copyfile(self.file_path, file_path)
            return True
        self.pak.rebuild(file_path, repl)
        return True

    # ── ربط مع الواجهة: اسم المخرَج + الملفات المرافقة ─────────
    def output_path(self, source: str, lang: str) -> str:
        """‎<الاسم>_translated_<lang>_P.pak‎ بجانب الأصل: لاحقة ‎_P‎ تعطيه أولوية الترقيع فيطغى على الأصل."""
        base = os.path.splitext(source)[0]
        return f"{base}_translated_{lang}_P.pak"

    def write_side_files(self, out_path: str):
        """ألعاب IoStore: نسخة من global.utoc/global.ucas باسم المخرَج — بدونها لا يركّب UE 5.6+ الحزمة."""
        self.last_save_note = ""
        src = self.file_path or ""
        if not src or not is_iostore_pak(src):
            return
        sdir = os.path.dirname(os.path.abspath(src))
        g_toc, g_cas = os.path.join(sdir, "global.utoc"), os.path.join(sdir, "global.ucas")
        out_base = os.path.splitext(out_path)[0]
        if not (os.path.isfile(g_toc) and os.path.isfile(g_cas)):
            self.last_save_note = (
                "لعبة IoStore: لم يُعثر على global.utoc/global.ucas بجانب الحزمة الأصلية، "
                "فقد لا تقرأ اللعبة الحزمة الجديدة إلا إذا وُضع بجانبها ملفا UTOC و UCAS بنفس الاسم.")
            return
        for g, ext in ((g_toc, ".utoc"), (g_cas, ".ucas")):
            dst = out_base + ext
            tmp = dst + ".tmp"
            shutil.copyfile(g, tmp)
            os.replace(tmp, dst)
        self.last_save_note = (
            "لعبة IoStore (UE5): أُنشئ بجانب الحزمة ملفا "
            "UTOC و UCAS بنفس اسمها (نسخة من global) لأن المحرك لا يقرأ الحزمة بدونهما.")

    def companion_paths(self, out_path: str) -> list:
        base = os.path.splitext(out_path)[0]
        return [base + e for e in (".utoc", ".ucas") if os.path.isfile(base + e)]

    # ── معلومات ──────────────────────────────────────────────
    def get_file_info(self) -> dict:
        p = self.pak
        ver = p.version if p else "?"
        extra = " 🔒" if (p and p.encrypted_index) else ""
        if self.file_path and is_iostore_pak(self.file_path):
            extra += " · UE5 IoStore"
        return {
            "format":        f"Unreal Pak ({ver}){extra}",
            "encoding":      self.encoding,
            "total_entries": len(self.entries),
            "assets":        len(self.assets),
            "files_in_pak":  len(p.entries) if p else 0,
            "file_size":     os.path.getsize(self.file_path) if self.file_path else 0,
        }

    @staticmethod
    def get_supported_extensions() -> list:
        return list(UnrealPakHandler.SUPPORTED_EXTENSIONS)
