"""SQLite storage: every result is kept as a sample (this is also the cache and the baseline data)."""
import sqlite3
import threading
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,                 -- UTC ISO time
    direction TEXT NOT NULL,          -- lakewood | monsey
    locals_s REAL NOT NULL,
    locals_static_s REAL NOT NULL,
    express_s REAL NOT NULL,
    express_static_s REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS samples_dir_ts ON samples(direction, ts);
CREATE TABLE IF NOT EXISTS api_calls (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,                 -- UTC ISO time
    local_date TEXT NOT NULL,         -- YYYY-MM-DD in the line's time zone
    count INTEGER NOT NULL,
    source TEXT NOT NULL              -- call | tool
);
CREATE INDEX IF NOT EXISTS api_calls_date ON api_calls(local_date);
CREATE TABLE IF NOT EXISTS phone_calls (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,                 -- UTC ISO time
    month TEXT NOT NULL,              -- YYYY-MM in the line's time zone
    caller TEXT NOT NULL,             -- digits of the caller's number
    answered INTEGER NOT NULL         -- 0 = hung up at once (over a limit)
);
CREATE INDEX IF NOT EXISTS phone_calls_month ON phone_calls(month);
CREATE INDEX IF NOT EXISTS phone_calls_caller_ts ON phone_calls(caller, ts);
CREATE TABLE IF NOT EXISTS baselines (
    direction TEXT PRIMARY KEY,
    threshold_min REAL NOT NULL,
    samples INTEGER NOT NULL,
    computed_at TEXT NOT NULL
);
"""


def _iso(dt):
    return dt.astimezone(timezone.utc).isoformat()


def _parse(s):
    return datetime.fromisoformat(s)


class Store:
    def __init__(self, path):
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(SCHEMA)

    def _q(self, sql, args=()):
        with self._lock:
            cur = self._conn.execute(sql, args)
            self._conn.commit()
            return cur.fetchall()

    # Samples
    def add_sample(self, ts, direction, locals_r, express_r):
        self._q(
            "INSERT INTO samples (ts, direction, locals_s, locals_static_s, express_s, express_static_s)"
            " VALUES (?,?,?,?,?,?)",
            (_iso(ts), direction, locals_r.duration_s, locals_r.static_s,
             express_r.duration_s, express_r.static_s),
        )

    def latest_sample(self, direction):
        rows = self._q("SELECT * FROM samples WHERE direction=? ORDER BY ts DESC LIMIT 1", (direction,))
        if not rows:
            return None
        row = dict(rows[0])
        row["ts"] = _parse(row["ts"])
        return row

    def samples_since(self, direction, since):
        return [dict(r) for r in self._q(
            "SELECT * FROM samples WHERE direction=? AND ts>=?", (direction, _iso(since)))]

    # Budget
    def record_calls(self, ts, local_date, count, source="call"):
        self._q("INSERT INTO api_calls (ts, local_date, count, source) VALUES (?,?,?,?)",
                (_iso(ts), local_date.isoformat(), count, source))

    def calls_between(self, first_date, last_date):
        rows = self._q("SELECT COALESCE(SUM(count),0) AS n FROM api_calls WHERE local_date>=? AND local_date<=?",
                       (first_date.isoformat(), last_date.isoformat()))
        return int(rows[0]["n"])

    # Phone calls (provider cost limits)
    def add_phone_call(self, ts, month, caller, answered):
        self._q("INSERT INTO phone_calls (ts, month, caller, answered) VALUES (?,?,?,?)",
                (_iso(ts), month, caller, int(answered)))

    def answered_calls_in_month(self, month):
        return int(self._q("SELECT COUNT(*) AS n FROM phone_calls WHERE month=? AND answered=1", (month,))[0]["n"])

    def answered_calls_from_since(self, caller, since):
        return int(self._q("SELECT COUNT(*) AS n FROM phone_calls WHERE caller=? AND ts>=? AND answered=1",
                           (caller, _iso(since)))[0]["n"])

    # Baselines
    def get_baseline(self, direction):
        rows = self._q("SELECT * FROM baselines WHERE direction=?", (direction,))
        if not rows:
            return None
        row = dict(rows[0])
        row["computed_at"] = _parse(row["computed_at"])
        return row

    def set_baseline(self, direction, threshold_min, samples, computed_at):
        self._q("INSERT OR REPLACE INTO baselines (direction, threshold_min, samples, computed_at)"
                " VALUES (?,?,?,?)", (direction, threshold_min, samples, _iso(computed_at)))
