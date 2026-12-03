"""
SQLite persistence. Every personal table carries user_id with ON DELETE CASCADE, so deleting
an account removes all personal data. `init_db()` creates missing tables / indexes and adds
missing columns to databases created by older versions (simple forward-only migrations).
"""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  email TEXT NOT NULL UNIQUE,
  phone TEXT,
  password_hash TEXT NOT NULL,
  safe_phrase TEXT,
  share_precision TEXT NOT NULL DEFAULT 'exact',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS contacts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  phone TEXT,
  email TEXT,
  relation TEXT,
  can_view_location INTEGER NOT NULL DEFAULT 1,
  notify_on_sos INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS journeys (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  origin_lat REAL, origin_lon REAL, dest_lat REAL, dest_lon REAL, dest_name TEXT,
  mode TEXT, route_json TEXT, route_risk_json TEXT,
  status TEXT NOT NULL,
  started_at TEXT NOT NULL, ended_at TEXT, expected_end_at TEXT,
  checkin_interval_min REAL NOT NULL,
  next_checkin_due TEXT,
  missed_checkins INTEGER NOT NULL DEFAULT 0,
  escalation_level INTEGER NOT NULL DEFAULT 0,
  share_token TEXT UNIQUE, share_active INTEGER NOT NULL DEFAULT 1,
  last_lat REAL, last_lon REAL, last_seen_at TEXT,
  last_risk_level TEXT, deviation_m REAL, off_route_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS pings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  journey_id INTEGER NOT NULL REFERENCES journeys(id) ON DELETE CASCADE,
  lat REAL, lon REAL, at TEXT, risk_level TEXT, deviation_m REAL
);
CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  journey_id INTEGER,
  type TEXT NOT NULL, level INTEGER NOT NULL, message TEXT,
  lat REAL, lon REAL, created_at TEXT NOT NULL, resolved INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  contact_id INTEGER, contact_name TEXT, channel TEXT, message TEXT,
  status TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER, action TEXT, detail TEXT, created_at TEXT NOT NULL
);

-- ---------------------------------------------------------------- v2 entities
CREATE TABLE IF NOT EXISTS checkins (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  journey_id INTEGER REFERENCES journeys(id) ON DELETE SET NULL,
  label TEXT,
  status TEXT NOT NULL,                 -- active | overdue | escalated | completed | cancelled
  expected_at TEXT NOT NULL,
  reminder_min_before REAL NOT NULL DEFAULT 5,
  grace_min REAL NOT NULL DEFAULT 5,
  contact_ids TEXT,                     -- JSON list; NULL = all contacts with notify_on_checkin
  share_location INTEGER NOT NULL DEFAULT 1,
  reminder_sent_at TEXT, overdue_at TEXT, escalated_at TEXT, completed_at TEXT, cancelled_at TEXT,
  extended_count INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS emergency_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  journey_id INTEGER REFERENCES journeys(id) ON DELETE SET NULL,
  trigger TEXT NOT NULL,                -- button | silent | assistant | safe_phrase | checkin_missed | journey
  status TEXT NOT NULL,                 -- active | resolved
  lat REAL, lon REAL, accuracy_m REAL, location_at TEXT, location_source TEXT,
  share_token TEXT UNIQUE, share_expires_at TEXT,
  note TEXT, message TEXT,
  created_at TEXT NOT NULL, resolved_at TEXT
);
CREATE TABLE IF NOT EXISTS assistant_conversations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS assistant_messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  conversation_id INTEGER NOT NULL REFERENCES assistant_conversations(id) ON DELETE CASCADE,
  role TEXT NOT NULL, content TEXT NOT NULL, meta_json TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS risk_assessments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  lat REAL, lon REAL, label TEXT, source TEXT,      -- gps | manual | search | journey
  time_bucket TEXT, day_type TEXT,
  status TEXT NOT NULL,                             -- ok | insufficient_data
  level TEXT, score REAL, confidence REAL, coverage TEXT, model_version TEXT,
  factors_json TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS incident_reports (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  lat REAL NOT NULL, lon REAL NOT NULL,
  category TEXT NOT NULL, severity INTEGER NOT NULL, description TEXT,
  occurred_at TEXT NOT NULL,
  verification_status TEXT NOT NULL DEFAULT 'unverified',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS risk_alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  cell_key TEXT NOT NULL, level TEXT NOT NULL, score REAL,
  lat REAL, lon REAL, message TEXT, context TEXT,   -- monitor | journey
  acknowledged INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS password_resets (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  token_hash TEXT NOT NULL UNIQUE,
  expires_at TEXT NOT NULL, used_at TEXT, created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS push_subscriptions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  endpoint TEXT NOT NULL UNIQUE, p256dh TEXT NOT NULL, auth TEXT NOT NULL,
  user_agent TEXT, created_at TEXT NOT NULL, last_ok_at TEXT, failures INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS geocode_cache (
    key TEXT PRIMARY KEY, lat REAL NOT NULL, lon REAL NOT NULL, data TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_geocode_latlon ON geocode_cache(lat, lon);
CREATE TABLE IF NOT EXISTS push_outbox (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  alert_id INTEGER, title TEXT NOT NULL, body TEXT NOT NULL, url TEXT,
  status TEXT NOT NULL DEFAULT 'pending',      -- pending | sent | failed | no_subscription
  attempts INTEGER NOT NULL DEFAULT 0, error TEXT, created_at TEXT NOT NULL, sent_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_push_outbox_status ON push_outbox(status);
CREATE INDEX IF NOT EXISTS ix_contacts_user ON contacts(user_id);
CREATE INDEX IF NOT EXISTS ix_journeys_user_status ON journeys(user_id, status);
CREATE INDEX IF NOT EXISTS ix_pings_journey ON pings(journey_id);
CREATE INDEX IF NOT EXISTS ix_alerts_user ON alerts(user_id, created_at);
CREATE INDEX IF NOT EXISTS ix_alerts_journey ON alerts(journey_id);
CREATE INDEX IF NOT EXISTS ix_notifications_user ON notifications(user_id, created_at);
CREATE INDEX IF NOT EXISTS ix_checkins_user_status ON checkins(user_id, status);
CREATE INDEX IF NOT EXISTS ix_checkins_status_expected ON checkins(status, expected_at);
CREATE INDEX IF NOT EXISTS ix_emergency_user ON emergency_events(user_id, created_at);
CREATE INDEX IF NOT EXISTS ix_conv_user ON assistant_conversations(user_id, updated_at);
CREATE INDEX IF NOT EXISTS ix_msgs_conv ON assistant_messages(conversation_id);
CREATE INDEX IF NOT EXISTS ix_assess_user ON risk_assessments(user_id, created_at);
CREATE INDEX IF NOT EXISTS ix_reports_user ON incident_reports(user_id);
CREATE INDEX IF NOT EXISTS ix_riskalerts_user_cell ON risk_alerts(user_id, cell_key, created_at);
"""

# Columns added in v2 to tables that existed in v1: {table: {column: ddl}}
MIGRATIONS = {
    "users": {
        "token_version": "INTEGER NOT NULL DEFAULT 0",
        "onboarding_done": "INTEGER NOT NULL DEFAULT 0",
        "location_consent": "INTEGER NOT NULL DEFAULT 0",
        "notifications_consent": "INTEGER NOT NULL DEFAULT 0",
        "share_location_in_alerts": "INTEGER NOT NULL DEFAULT 1",
        "share_default_expiry_min": "INTEGER NOT NULL DEFAULT 120",
        "risk_alerts_enabled": "INTEGER NOT NULL DEFAULT 1",
        "risk_alert_min_level": "TEXT NOT NULL DEFAULT 'High'",
        "risk_alert_cooldown_min": "INTEGER NOT NULL DEFAULT 30",
        "risk_alert_notify_contacts": "INTEGER NOT NULL DEFAULT 0",
        "checkin_default_grace_min": "REAL NOT NULL DEFAULT 5",
        "checkin_default_reminder_min": "REAL NOT NULL DEFAULT 5",
        "retention_days": "INTEGER NOT NULL DEFAULT 30",
        "last_lat": "REAL", "last_lon": "REAL", "last_loc_at": "TEXT", "last_loc_accuracy_m": "REAL",
        "last_zone_key": "TEXT", "last_zone_level": "TEXT",
        "updated_at": "TEXT",
    },
    "contacts": {
        "notify_on_journey": "INTEGER NOT NULL DEFAULT 1",
        "notify_on_checkin": "INTEGER NOT NULL DEFAULT 1",
        "notify_on_risk": "INTEGER NOT NULL DEFAULT 0",
        "preferred_channel": "TEXT NOT NULL DEFAULT 'auto'",
        "updated_at": "TEXT",
    },
    "journeys": {
        "battery_level": "REAL",
        "battery_alert_at": "TEXT",
        "contact_ids": "TEXT",
        "share_expires_at": "TEXT",
        "eta_at": "TEXT",
        "total_distance_m": "REAL",
        "progress_pct": "REAL NOT NULL DEFAULT 0",
        "remaining_m": "REAL",
        "deviation_threshold_m": "REAL",
        "deviation_snooze_until": "TEXT",
        "last_accuracy_m": "REAL",
        "arrival_prompted_at": "TEXT",
        "last_source": "TEXT",
    },
    "pings": {
        "device_at": "TEXT",              # GPS fix timestamp reported by the device
        "accuracy_m": "REAL",
        "source": "TEXT NOT NULL DEFAULT 'gps'",   # gps | simulated - test positions are never mistaken for GPS
    },
    "alerts": {
        "seen": "INTEGER NOT NULL DEFAULT 0",
        "ref_type": "TEXT", "ref_id": "INTEGER",
    },
    "notifications": {
        "kind": "TEXT",                    # sos | journey | checkin | deviation | risk | test | system
        "ref_type": "TEXT", "ref_id": "INTEGER",
        "recipient": "TEXT", "provider": "TEXT", "error": "TEXT", "sent_at": "TEXT",
        "provider_ref": "TEXT", "attempts": "INTEGER NOT NULL DEFAULT 1", "next_retry_at": "TEXT",
        "subject": "TEXT", "status_updated_at": "TEXT", "delivered_at": "TEXT",
    },
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_iso(s: str) -> datetime:
    d = datetime.fromisoformat(s)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def connect():
    con = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


@contextmanager
def get_db():
    con = connect()
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def _migrate(con):
    for table, cols in MIGRATIONS.items():
        have = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
        for col, ddl in cols.items():
            if col not in have:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")


def init_db():
    with get_db() as con:
        con.execute("PRAGMA journal_mode = WAL")
        # create base tables first (indexes in SCHEMA may reference migrated columns later)
        con.executescript(SCHEMA)
        _migrate(con)


def row(r):
    return dict(r) if r is not None else None


def rows(rs):
    return [dict(r) for r in rs]


def jload(s, default=None):
    try:
        return json.loads(s) if s else default
    except (TypeError, ValueError):
        return default


def audit(con, user_id, action, detail=""):
    con.execute("INSERT INTO audit_log(user_id, action, detail, created_at) VALUES (?,?,?,?)",
                (user_id, action, detail, now_iso()))
