"""SQLite storage for settings, scan locations, shows and missing episodes."""
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta

DEFAULT_SETTINGS = {
    "tvdb_api_key": "",
    "tvdb_pin": "",
    "language": "eng",
    "season_type": "default",
    "include_specials": "0",
    "min_season": "1",
    "grace_days": "1",
    "video_extensions": "mkv,mp4,avi,m4v,ts,m2ts,wmv,mov,mpg,mpeg,webm,flv",
    "schedule_mode": "daily",
    "schedule_time": "03:00",
    "schedule_interval_hours": "24",
    "cache_hours": "12",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS scan_paths (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    path     TEXT UNIQUE NOT NULL,
    enabled  INTEGER NOT NULL DEFAULT 1,
    added_at TEXT
);
CREATE TABLE IF NOT EXISTS shows (
    tvdb_id          INTEGER PRIMARY KEY,
    folder_name      TEXT,
    name             TEXT,
    slug             TEXT,
    status           TEXT,
    folders          TEXT,
    episodes_on_disk INTEGER NOT NULL DEFAULT 0,
    missing_count    INTEGER NOT NULL DEFAULT 0,
    min_season       INTEGER,
    ignored          INTEGER NOT NULL DEFAULT 0,
    present          INTEGER NOT NULL DEFAULT 1,
    last_scanned     TEXT,
    last_error       TEXT
);
CREATE TABLE IF NOT EXISTS missing_episodes (
    episode_id     INTEGER PRIMARY KEY,
    tvdb_id        INTEGER NOT NULL,
    season         INTEGER,
    episode        INTEGER,
    name           TEXT,
    aired          TEXT,
    overview       TEXT,
    first_detected TEXT
);
CREATE INDEX IF NOT EXISTS ix_missing_show ON missing_episodes(tvdb_id);
CREATE INDEX IF NOT EXISTS ix_missing_aired ON missing_episodes(aired);
-- Kept separate from missing_episodes so a tick survives a show temporarily
-- dropping out of the list (e.g. a drive in the pool being offline).
CREATE TABLE IF NOT EXISTS retrieval_flags (
    episode_id INTEGER PRIMARY KEY,
    flagged_at TEXT
);
CREATE TABLE IF NOT EXISTS tvdb_cache (
    series_id     INTEGER NOT NULL,
    season_type   TEXT NOT NULL,
    language      TEXT NOT NULL,
    fetched_at    TEXT NOT NULL,
    series_json   TEXT NOT NULL,
    episodes_json TEXT NOT NULL,
    PRIMARY KEY (series_id, season_type, language)
);
-- Folders that look like shows but have no {tvdb-...} tag, so are never checked.
CREATE TABLE IF NOT EXISTS unmatched_folders (
    name           TEXT PRIMARY KEY,
    folders        TEXT,
    problem        TEXT,
    suggestion     TEXT,
    first_detected TEXT
);
-- Unmatched folders the user has chosen not to be told about (by folder name).
CREATE TABLE IF NOT EXISTS dismissed_folders (
    name         TEXT PRIMARY KEY,
    dismissed_at TEXT
);
-- One row per day: the headline counts, for the history charts on the Missing page.
CREATE TABLE IF NOT EXISTS daily_stats (
    day     TEXT PRIMARY KEY,
    missing INTEGER NOT NULL,
    queued  INTEGER NOT NULL,
    shows   INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS scan_runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at    TEXT,
    finished_at   TEXT,
    trigger       TEXT,
    status        TEXT,
    shows_scanned INTEGER DEFAULT 0,
    missing_found INTEGER DEFAULT 0,
    errors        INTEGER DEFAULT 0,
    message       TEXT
);
"""


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


class Database:
    def __init__(self, path):
        self.path = path
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with self.tx() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)

    def connect(self):
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    @contextmanager
    def tx(self):
        conn = self.connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def query(self, sql, params=()):
        with self.tx() as conn:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]

    def query_one(self, sql, params=()):
        rows = self.query(sql, params)
        return rows[0] if rows else None

    # -- settings -----------------------------------------------------------

    def get_settings(self):
        values = dict(DEFAULT_SETTINGS)
        for row in self.query("SELECT key, value FROM settings"):
            values[row["key"]] = row["value"]
        return values

    def set_settings(self, values):
        with self.tx() as conn:
            conn.executemany(
                "INSERT INTO settings(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                [(k, str(v)) for k, v in values.items()],
            )

    def secret_key(self):
        key = self.get_settings().get("secret_key")
        if not key:
            key = secrets.token_hex(32)
            self.set_settings({"secret_key": key})
        return key

    # -- scan locations -----------------------------------------------------

    def scan_paths(self, enabled_only=False):
        sql = "SELECT * FROM scan_paths"
        if enabled_only:
            sql += " WHERE enabled = 1"
        return self.query(sql + " ORDER BY path COLLATE NOCASE")

    # -- things needing attention -----------------------------------------

    def unmatched_folders(self):
        return self.query(
            "SELECT u.*, d.dismissed_at FROM unmatched_folders u "
            "LEFT JOIN dismissed_folders d ON d.name = u.name ORDER BY u.name COLLATE NOCASE"
        )

    def error_shows(self):
        return self.query(
            "SELECT * FROM shows WHERE present = 1 AND ignored = 0 "
            "AND COALESCE(last_error, '') != '' ORDER BY COALESCE(name, folder_name) COLLATE NOCASE"
        )

    def issue_counts(self):
        """Counts for the notification bar shown on every page."""
        unmatched = self.query_one(
            "SELECT COUNT(*) AS n FROM unmatched_folders u WHERE NOT EXISTS "
            "(SELECT 1 FROM dismissed_folders d WHERE d.name = u.name)"
        )["n"]
        errors = self.query_one(
            "SELECT COUNT(*) AS n FROM shows WHERE present = 1 AND ignored = 0 "
            "AND COALESCE(last_error, '') != ''"
        )["n"]
        offline = sum(1 for p in self.scan_paths(enabled_only=True) if not os.path.isdir(p["path"]))
        run = self.last_run()
        failed = run["message"] if run and run["status"] == "failed" else None
        return {"unmatched": unmatched, "errors": errors, "offline": offline, "scan_failed": failed}

    # -- daily history ----------------------------------------------------

    VISIBLE_MISSING = (
        "FROM missing_episodes m JOIN shows s ON s.tvdb_id = m.tvdb_id "
        "LEFT JOIN retrieval_flags f ON f.episode_id = m.episode_id "
        "WHERE s.ignored = 0 AND s.present = 1"
    )

    def record_stats(self):
        """Store today's counts (overwriting earlier ones from today)."""
        with self.tx() as conn:
            if not conn.execute("SELECT 1 FROM daily_stats LIMIT 1").fetchone():
                self._backfill_stats(conn)
            row = conn.execute(
                "SELECT COUNT(*), COUNT(f.episode_id), COUNT(DISTINCT m.tvdb_id) " + self.VISIBLE_MISSING
            ).fetchone()
            conn.execute(
                "INSERT INTO daily_stats(day, missing, queued, shows) VALUES(?, ?, ?, ?) "
                "ON CONFLICT(day) DO UPDATE SET missing = excluded.missing, "
                "queued = excluded.queued, shows = excluded.shows",
                (date.today().isoformat(), row[0], row[1], row[2]),
            )

    def _backfill_stats(self, conn, days=30):
        """First run only: estimate past days from detection/flag dates of what is
        missing now, so the charts are not empty. Episodes found since then are unknown."""
        if not conn.execute("SELECT 1 FROM scan_runs LIMIT 1").fetchone():
            return
        today = date.today()
        for back in range(days - 1, 0, -1):
            day = (today - timedelta(days=back)).isoformat()
            end = day + "T99"
            row = conn.execute(
                "SELECT COUNT(*), COUNT(CASE WHEN f.flagged_at <= ? THEN 1 END), "
                "COUNT(DISTINCT m.tvdb_id) " + self.VISIBLE_MISSING + " AND m.first_detected <= ?",
                (end, end),
            ).fetchone()
            if row[0]:
                conn.execute("INSERT OR IGNORE INTO daily_stats(day, missing, queued, shows) "
                             "VALUES(?, ?, ?, ?)", (day, row[0], row[1], row[2]))

    def stats_history(self, days=30):
        """Counts for each of the last `days` days, oldest first. A day with no
        record repeats the day before; days before the first record are None."""
        today = date.today()
        start = today - timedelta(days=days - 1)
        rows = {r["day"]: r for r in self.query(
            "SELECT * FROM daily_stats WHERE day >= ? ORDER BY day", (start.isoformat(),))}
        prev = self.query_one("SELECT * FROM daily_stats WHERE day < ? ORDER BY day DESC LIMIT 1",
                              (start.isoformat(),))
        out = []
        for i in range(days):
            day = (start + timedelta(days=i)).isoformat()
            prev = rows.get(day, prev)
            out.append({"day": day, **({k: prev[k] for k in ("missing", "queued", "shows")}
                                       if prev else {"missing": None, "queued": None, "shows": None})})
        return out

    # -- scan runs ----------------------------------------------------------

    def last_run(self):
        return self.query_one("SELECT * FROM scan_runs ORDER BY id DESC LIMIT 1")

    def recent_runs(self, limit=15):
        return self.query("SELECT * FROM scan_runs ORDER BY id DESC LIMIT ?", (limit,))
