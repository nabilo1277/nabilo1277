"""
Translation Memory (TM) — قاعدة بيانات الترجمات السابقة
=========================================================
- تحفظ كل جملة مُترجمة مع لغتها ومصدرها
- تبحث عن تطابق 100% (فوري) أو Fuzzy (تشابه)
- SQLite محلي — لا يحتاج إنترنت أو سيرفر
"""

from utils.errors import swallowed as _swallowed

import sqlite3
import difflib
import os
import threading
from datetime import datetime


class TranslationMemory:
    """
    TM يدعم:
      - exact_match  : تطابق 100% — فوري
      - fuzzy_match  : تشابه > threshold — مع نسبة التطابق
      - add          : إضافة ترجمة جديدة
      - batch_add    : إضافة دفعة
      - stats        : إحصائيات
    """

    #: يمكن تغيير المسار بمتغيّر البيئة GTP_TM_DB (للاختبارات والنسخ المحمولة)،
    #: وإلا فبجانب البرنامج كما كان — كي لا تُفقد ذاكرة المستخدم الحالية.
    DEFAULT_DB = os.environ.get("GTP_TM_DB", "").strip() or None   # None ⇒ مجلد بيانات المستخدم

    @staticmethod
    def default_db_path() -> str:
        env = os.environ.get("GTP_TM_DB", "").strip()
        if env:
            return env
        from utils.app_paths import user_file
        return user_file("translation_memory.db", companions=("-wal", "-shm"))
    FUZZY_THRESHOLD = 0.75   # 75% حد أدنى للـ Fuzzy

    def __init__(self, db_path: str = None):
        self.db_path = db_path or self.DEFAULT_DB or self.default_db_path()
        self.current_game: str = ""
        self._lock   = threading.Lock()
        self._conn   = None
        self._init_db()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    # ── تهيئة قاعدة البيانات ─────────────────────────────────────
    def _init_db(self):
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")   # سرعة كتابة
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS tm (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                source      TEXT    NOT NULL,
                target      TEXT    NOT NULL,
                source_lang TEXT    NOT NULL DEFAULT 'en',
                target_lang TEXT    NOT NULL DEFAULT 'ar',
                game        TEXT    DEFAULT '',
                origin      TEXT    DEFAULT 'auto',
                hits        INTEGER DEFAULT 0,
                created_at  TEXT    DEFAULT (datetime('now')),
                updated_at  TEXT    DEFAULT (datetime('now')),
                UNIQUE(source, source_lang, target_lang)
            )
        """)
        try:
            self._conn.execute("ALTER TABLE tm ADD COLUMN origin TEXT DEFAULT 'auto'")
        except sqlite3.OperationalError:
            pass
        # جدول ذاكرة المشروع المعزولة (63-03: نطاق مشروع + ثقة بشري/آلي)
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS tm_project (
                source      TEXT    NOT NULL,
                target      TEXT    NOT NULL,
                source_lang TEXT    NOT NULL DEFAULT 'en',
                target_lang TEXT    NOT NULL DEFAULT 'ar',
                game        TEXT    NOT NULL,
                origin      TEXT    NOT NULL DEFAULT 'auto',
                updated_at  TEXT    DEFAULT (datetime('now')),
                PRIMARY KEY (source, source_lang, target_lang, game)
            )
        """)
        # فهرس للبحث السريع
        self._conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_tm_source
            ON tm(source, source_lang, target_lang)
        """)
        self._conn.commit()

    # ── بحث تطابق 100% ───────────────────────────────────────────
    def exact_match(self, source: str, source_lang: str = "en",
                    target_lang: str = "ar", game: str = "") -> str | None:
        """يُرجع الترجمة إذا وُجدت بتطابق كامل (مع أولوية نطاق المشروع 63-03)، وإلا None."""
        source = source.strip()
        if not source:
            return None
        active_game = (game or self.current_game or "").strip()
        with self._lock:
            if active_game:
                p_row = self._conn.execute(
                    "SELECT target FROM tm_project WHERE source=? AND source_lang=? AND target_lang=? AND game=?",
                    (source, source_lang, target_lang, active_game)
                ).fetchone()
                if p_row:
                    self._conn.execute(
                        "UPDATE tm SET hits=hits+1, updated_at=? WHERE source=? AND source_lang=? AND target_lang=?",
                        (datetime.now().isoformat(), source, source_lang, target_lang)
                    )
                    self._conn.commit()
                    return p_row[0]
            cur = self._conn.execute(
                "SELECT target FROM tm WHERE source=? AND source_lang=? AND target_lang=?",
                (source, source_lang, target_lang)
            )
            row = cur.fetchone()
            if row:
                # نزيد عداد الاستخدام
                self._conn.execute(
                    "UPDATE tm SET hits=hits+1, updated_at=? WHERE source=? AND source_lang=? AND target_lang=?",
                    (datetime.now().isoformat(), source, source_lang, target_lang)
                )
                self._conn.commit()
                return row[0]
        return None

    # ── بحث Fuzzy ────────────────────────────────────────────────
    def fuzzy_match(self, source: str, source_lang: str = "en",
                    target_lang: str = "ar",
                    threshold: float = None) -> list[dict]:
        """
        يُرجع قائمة من أفضل التطابقات المشابهة.
        كل عنصر: {"source": ..., "target": ..., "ratio": 0.85}
        مرتبة تنازلياً بالنسبة.
        """
        threshold = threshold or self.FUZZY_THRESHOLD
        source    = source.strip()
        if not source or len(source) < 3:
            return []

        # ذاكرة كبيرة ⇒ فهرس الكلمات (utils/tm_service) بدل مقارنة كل المدخلات مع كل سطر.
        # نفس المقياس (difflib على الأحرف بلا حساسية لحالة الأحرف) ونفس شكل النتائج.
        try:
            from utils.tm_service import get_cache, SMALL_TM
            cache = get_cache(self, source_lang, target_lang)
            if cache is not None and len(cache) > SMALL_TM:
                with cache.lock:
                    hits = cache._fuzzy(source.lower(), threshold, 5)
                    return [{"source": cache.rows[rid][0], "target": cache.rows[rid][2], "ratio": r}
                            for r, rid in hits]
        except Exception:
            _swallowed()

        with self._lock:
            # نجلب كل السجلات لنفس زوج اللغتين
            cur = self._conn.execute(
                "SELECT source, target FROM tm WHERE source_lang=? AND target_lang=?",
                (source_lang, target_lang)
            )
            rows = cur.fetchall()

        if not rows:
            return []

        src_lower = source.lower()
        results   = []
        for db_src, db_tgt in rows:
            ratio = difflib.SequenceMatcher(
                None, src_lower, db_src.lower(), autojunk=False
            ).ratio()
            if ratio >= threshold:
                results.append({
                    "source": db_src,
                    "target": db_tgt,
                    "ratio":  ratio,
                })

        results.sort(key=lambda x: x["ratio"], reverse=True)
        return results[:5]   # أفضل 5 نتائج فقط

    # ── إضافة ترجمة ──────────────────────────────────────────────
    def add(self, source: str, target: str,
            source_lang: str = "en", target_lang: str = "ar",
            game: str = "", origin: str = "auto") -> bool:
        """يضيف أو يُحدّث ترجمة (مع حماية الترجمة البشرية ونطاق المشروع 63-03). يُرجع True عند النجاح."""
        source = source.strip()
        target = target.strip()
        if not source or not target:
            return False
        active_game = (game or self.current_game or "").strip()
        orig = "human" if origin == "human" else "auto"
        now = datetime.now().isoformat()
        with self._lock:
            try:
                if active_game:
                    self._conn.execute("""
                        INSERT INTO tm_project (source, target, source_lang, target_lang, game, origin, updated_at)
                        VALUES (?,?,?,?,?,?,?)
                        ON CONFLICT(source, source_lang, target_lang, game)
                        DO UPDATE SET
                            target = CASE
                                WHEN tm_project.origin = 'human' AND excluded.origin != 'human'
                                THEN tm_project.target
                                ELSE excluded.target
                            END,
                            origin = CASE
                                WHEN tm_project.origin = 'human' OR excluded.origin = 'human'
                                THEN 'human'
                                ELSE excluded.origin
                            END,
                            updated_at = excluded.updated_at
                    """, (source, target, source_lang, target_lang, active_game, orig, now))
                self._conn.execute("""
                    INSERT INTO tm (source, target, source_lang, target_lang, game, origin, updated_at)
                    VALUES (?,?,?,?,?,?,?)
                    ON CONFLICT(source, source_lang, target_lang)
                    DO UPDATE SET
                        target = CASE
                            WHEN tm.origin = 'human' AND excluded.origin != 'human'
                            THEN tm.target
                            ELSE excluded.target
                        END,
                        game = CASE
                            WHEN tm.origin = 'human' AND excluded.origin != 'human'
                            THEN tm.game
                            ELSE excluded.game
                        END,
                        origin = CASE
                            WHEN tm.origin = 'human' OR excluded.origin = 'human'
                            THEN 'human'
                            ELSE excluded.origin
                        END,
                        updated_at = excluded.updated_at
                """, (source, target, source_lang, target_lang, active_game, orig, now))
                self._conn.commit()
            except Exception as exc:
                _swallowed()
                err = exc
            else:
                err = None
        if err is not None:
            from utils import errors
            errors.save_failed("ذاكرة الترجمة", self.db_path, err)
            return False
        self._notify_upsert(source_lang, target_lang, [(source, target)])
        return True

    def _notify_upsert(self, source_lang, target_lang, pairs):
        """يُبقي فهرس لوحة الذاكرة (utils/tm_service) محدّثاً بلا إعادة قراءة."""
        if getattr(self, "_svc_caches", None):
            try:
                from utils.tm_service import notify_upsert
                notify_upsert(self, source_lang, target_lang, pairs)
            except Exception:
                _swallowed()

    def update_target(self, source: str, target: str,
                      source_lang: str = "en", target_lang: str = "ar") -> bool:
        """تعديل ترجمة مدخل موجود (من لوحة الذاكرة — يُعدّ تعديلاً بشرياً)."""
        return self.add(source, target, source_lang, target_lang,
                        game=self._game_of(source, source_lang, target_lang),
                        origin="human")

    def _game_of(self, source, source_lang, target_lang) -> str:
        with self._lock:
            row = self._conn.execute(
                "SELECT game FROM tm WHERE source=? AND source_lang=? AND target_lang=?",
                (source.strip(), source_lang, target_lang)).fetchone()
        return (row[0] or "") if row else ""

    # ── إضافة دفعة ───────────────────────────────────────────────
    def batch_add(self, entries: list[dict],
                  source_lang: str = "en", target_lang: str = "ar",
                  game: str = "", origin: str = "auto") -> int:
        """
        يضيف قائمة من {"source":..., "target":...}.
        يُرجع عدد السجلات المُضافة/المُحدَّثة.
        """
        now  = datetime.now().isoformat()
        active_game = (game or self.current_game or "").strip()
        data = [
            (
                e["source"].strip(),
                e["target"].strip(),
                source_lang,
                target_lang,
                (e.get("game") or active_game).strip(),
                "human" if (e.get("origin") or origin) == "human" else "auto",
                now,
            )
            for e in entries
            if e.get("source", "").strip() and e.get("target", "").strip()
        ]
        if not data:
            return 0
        proj_data = [d for d in data if d[4]]
        with self._lock:
            try:
                if proj_data:
                    self._conn.executemany("""
                        INSERT INTO tm_project (source, target, source_lang, target_lang, game, origin, updated_at)
                        VALUES (?,?,?,?,?,?,?)
                        ON CONFLICT(source, source_lang, target_lang, game)
                        DO UPDATE SET
                            target = CASE
                                WHEN tm_project.origin = 'human' AND excluded.origin != 'human'
                                THEN tm_project.target
                                ELSE excluded.target
                            END,
                            origin = CASE
                                WHEN tm_project.origin = 'human' OR excluded.origin = 'human'
                                THEN 'human'
                                ELSE excluded.origin
                            END,
                            updated_at = excluded.updated_at
                    """, proj_data)
                self._conn.executemany("""
                    INSERT INTO tm (source, target, source_lang, target_lang, game, origin, updated_at)
                    VALUES (?,?,?,?,?,?,?)
                    ON CONFLICT(source, source_lang, target_lang)
                    DO UPDATE SET
                        target = CASE
                            WHEN tm.origin = 'human' AND excluded.origin != 'human'
                            THEN tm.target
                            ELSE excluded.target
                        END,
                        game = CASE
                            WHEN tm.origin = 'human' AND excluded.origin != 'human'
                            THEN tm.game
                            ELSE excluded.game
                        END,
                        origin = CASE
                            WHEN tm.origin = 'human' OR excluded.origin = 'human'
                            THEN 'human'
                            ELSE excluded.origin
                        END,
                        updated_at = excluded.updated_at
                """, data)
                self._conn.commit()
            except Exception as exc:
                _swallowed()
                err = exc
            else:
                err = None
        if err is not None:
            from utils import errors
            errors.save_failed("ذاكرة الترجمة", self.db_path, err)
            return 0
        self._notify_upsert(source_lang, target_lang, [(d[0], d[1]) for d in data])
        return len(data)

    # ── حذف سجل ──────────────────────────────────────────────────
    def delete(self, source: str, source_lang: str = "en",
               target_lang: str = "ar") -> bool:
        with self._lock:
            self._conn.execute(
                "DELETE FROM tm_project WHERE source=? AND source_lang=? AND target_lang=?",
                (source, source_lang, target_lang)
            )
            self._conn.execute(
                "DELETE FROM tm WHERE source=? AND source_lang=? AND target_lang=?",
                (source, source_lang, target_lang)
            )
            self._conn.commit()
        if getattr(self, "_svc_caches", None):
            try:
                from utils.tm_service import notify_delete
                notify_delete(self, source_lang, target_lang, source)
            except Exception:
                _swallowed()
        return True

    # ── إحصائيات ─────────────────────────────────────────────────
    def stats(self) -> dict:
        with self._lock:
            total = self._conn.execute("SELECT COUNT(*) FROM tm").fetchone()[0]
            langs = self._conn.execute(
                "SELECT source_lang, target_lang, COUNT(*) FROM tm GROUP BY source_lang, target_lang"
            ).fetchall()
            top   = self._conn.execute(
                "SELECT game, COUNT(*) FROM tm WHERE game!='' GROUP BY game ORDER BY 2 DESC LIMIT 5"
            ).fetchall()
            hits  = self._conn.execute("SELECT SUM(hits) FROM tm").fetchone()[0] or 0
        return {
            "total":  total,
            "hits":   hits,
            "langs":  [{"src": r[0], "tgt": r[1], "count": r[2]} for r in langs],
            "top_games": [{"game": r[0], "count": r[1]} for r in top],
        }

    # ── تصدير ────────────────────────────────────────────────────
    def export_tmx(self, path: str, source_lang: str = "en",
                   target_lang: str = "ar"):
        """تصدير بصيغة TMX (معيار صناعي يقرأه Trados وغيره)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT source, target FROM tm WHERE source_lang=? AND target_lang=?",
                (source_lang, target_lang)
            ).fetchall()

        lines = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<tmx version="1.4">',
            f'  <header creationtool="GTP3" srclang="{source_lang}"/>',
            '  <body>',
        ]
        for src, tgt in rows:
            src = src.replace("&","&amp;").replace("<","&lt;").replace(">","&gt;")
            tgt = tgt.replace("&","&amp;").replace("<","&lt;").replace(">","&gt;")
            lines += [
                '    <tu>',
                f'      <tuv xml:lang="{source_lang}"><seg>{src}</seg></tuv>',
                f'      <tuv xml:lang="{target_lang}"><seg>{tgt}</seg></tuv>',
                '    </tu>',
            ]
        lines += ['  </body>', '</tmx>']
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        return len(rows)

    def close(self):
        """إغلاق الاتصال مرة واحدة بأمان (ويفصل فهارس الخدمة عنه)."""
        with self._lock:
            conn, self._conn = self._conn, None
            # TmCache يحتفظ بمرجع عكسي إلى الذاكرة؛ فصل القاموس يمنع إبقاء
            # دورة tm → cache → tm حتى نهاية العملية إذا نُسي close صراحة.
            self._svc_caches = None
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    _swallowed()

    def __del__(self):
        """شبكة أمان أخيرة للخيوط/الاختبارات التي تنشئ TM مؤقتاً ولا تملك مالكه."""
        try:
            self.close()
        except Exception:
            # لا نُصدر تحذيراً جديداً أثناء إغلاق المفسّر.
            return
