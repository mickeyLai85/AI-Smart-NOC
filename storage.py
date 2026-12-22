"""SQLite persistence. Each operation has its own connection; WAL permits concurrent reads."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timezone, timedelta

def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

class Storage:
    def __init__(self, path):
        self.path = str(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript("""
            CREATE TABLE IF NOT EXISTS samples (
                id INTEGER PRIMARY KEY, at TEXT NOT NULL, temp REAL, cpu REAL,
                ram REAL, disk REAL, ping REAL
            );
            CREATE TABLE IF NOT EXISTS targets (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL, host TEXT NOT NULL UNIQUE
            );
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY, key TEXT NOT NULL, source TEXT NOT NULL,
                severity TEXT NOT NULL, name TEXT NOT NULL, detail TEXT NOT NULL,
                started TEXT NOT NULL, ended TEXT, ending_reason TEXT
            );
            CREATE UNIQUE INDEX IF NOT EXISTS active_alarm ON events(key, source) WHERE ended IS NULL;
            CREATE INDEX IF NOT EXISTS samples_at ON samples(at);
            CREATE INDEX IF NOT EXISTS events_started ON events(started);
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT OR IGNORE INTO settings VALUES ('initialized', 'false');
            """)
            if c.execute("SELECT value FROM settings WHERE key='initialized'").fetchone()[0] == 'false':
                c.execute("INSERT OR IGNORE INTO targets(name,host) VALUES (?,?)", ("本機 Loopback", "127.0.0.1"))
                c.execute("UPDATE settings SET value='true' WHERE key='initialized'")
            # A demo must not remain active after the process exits.
            c.execute("UPDATE events SET ended=?, ending_reason='系統重新啟動' WHERE source='demo' AND ended IS NULL", (stamp(),))

    @contextmanager
    def connection(self):
        c = sqlite3.connect(self.path, timeout=8)
        c.row_factory = sqlite3.Row
        try:
            with c:
                yield c
        finally:
            c.close()

    def targets(self):
        with self.connection() as c:
            return [dict(r) for r in c.execute("SELECT * FROM targets ORDER BY id")]

    def add_target(self, name, host):
        with self.connection() as c:
            if c.execute("SELECT count(*) FROM targets").fetchone()[0] >= 8:
                raise ValueError("最多設定 8 個監控目標")
            try:
                cur = c.execute("INSERT INTO targets(name,host) VALUES (?,?)", (name,host))
            except sqlite3.IntegrityError:
                raise ValueError("此 IP 已經存在") from None
            return cur.lastrowid

    def remove_target(self, target_id):
        with self.connection() as c:
            cur = c.execute("DELETE FROM targets WHERE id=?", (target_id,))
            if cur.rowcount == 0:
                return False
            c.execute("UPDATE events SET ended=?, ending_reason='移除監控目標' WHERE key=? AND source='live' AND ended IS NULL",
                      (stamp(), f"net:{target_id}"))
            return True

    def record(self, metrics, ping):
        with self.connection() as c:
            c.execute("INSERT INTO samples(at,temp,cpu,ram,disk,ping) VALUES (?,?,?,?,?,?)",
                      (stamp(), metrics['temp'],metrics['cpu'],metrics['ram'],metrics['disk'],ping))

    def history(self, limit=120):
        with self.connection() as c:
            rows = c.execute("SELECT at,temp,cpu,ram,disk,ping FROM samples ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in reversed(rows)]

    def reconcile(self, desired, source='live', preserve=()):
        """Insert one event per transition; close when recovered or severity changes.
        Unknown measurements preserve prior alarms, not falsely mark recovery.
        """
        now = stamp()
        keep = set(preserve)
        with self.connection() as c:
            active = {r['key']:dict(r) for r in c.execute("SELECT * FROM events WHERE source=? AND ended IS NULL", (source,))}
            for key, row in active.items():
                val = desired.get(key)
                if key in keep and val is None:
                    continue
                if val is None or val['severity'] != row['severity']:
                    reason = '告警等級改變' if val else ('展示結束' if source=='demo' else '恢復正常')
                    c.execute("UPDATE events SET ended=?,ending_reason=? WHERE id=?", (now,reason,row['id']))
                else:
                    # Update current details without creating repeated events.
                    c.execute("UPDATE events SET detail=? WHERE id=?", (val['detail'],row['id']))
            for key,val in desired.items():
                if key not in active or active[key]['severity'] != val['severity']:
                    c.execute("INSERT INTO events(key,source,severity,name,detail,started) VALUES (?,?,?,?,?,?)",
                              (key,source,val['severity'],val['name'],val['detail'],now))

    def events(self, limit=100, active_only=False):
        with self.connection() as c:
            where = "WHERE ended IS NULL" if active_only else ""
            return [dict(r) for r in c.execute(f"SELECT * FROM events {where} ORDER BY id DESC LIMIT ?", (limit,))]

    def prune(self):
        cutoff=(datetime.now(timezone.utc)-timedelta(days=7)).isoformat(timespec="seconds")
        with self.connection() as c:
            c.execute("DELETE FROM samples WHERE at < ?", (cutoff,))
            c.execute("DELETE FROM events WHERE ended IS NOT NULL AND ended < ?", (cutoff,))
