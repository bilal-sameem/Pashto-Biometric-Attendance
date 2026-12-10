"""SQLite access: connections, versioned migrations, backups, and device data import.

Design rules
- Original device punches are never edited. Corrections/voids are appended to
  `punch_corrections`; reports read the `effective_attendance` view.
- Schema changes are numbered migrations (PRAGMA user_version). A fresh database and an
  old database follow exactly the same path, and an existing database is backed up first.
"""
import contextlib
import logging
import sqlite3
from pathlib import Path

import clock

log = logging.getLogger(__name__)
SCHEMA_VERSION = 4


# --------------------------------------------------------------------------- connections
def get_connection(database_path, autocommit=False):
    """Open a connection. Callers must close it (use db_session for that)."""
    path = Path(database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # isolation_level=None -> we control BEGIN/COMMIT ourselves (used by migrations).
    conn = sqlite3.connect(str(path), timeout=10, isolation_level=None if autocommit else '')
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys = ON')
    conn.execute('PRAGMA busy_timeout = 10000')
    return conn


@contextlib.contextmanager
def db_session(database_path):
    """Commit on success, roll back on error, ALWAYS close.

    (`with sqlite3_connection:` alone only commits; it never closes the connection.)
    """
    conn = get_connection(database_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# --------------------------------------------------------------------------- migrations
def _columns(conn, table):
    return {row['name'] for row in conn.execute(f'PRAGMA table_info({table})')}


def _migrate_1_baseline(conn):
    """Tables that existed in the first versions of the project."""
    conn.execute('''CREATE TABLE IF NOT EXISTS employees (
        device_uid INTEGER PRIMARY KEY,
        user_id TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL DEFAULT '',
        privilege INTEGER, group_id TEXT, card_number TEXT,
        synced_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS attendance (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        device_uid INTEGER NOT NULL DEFAULT -1,
        user_id TEXT NOT NULL,
        timestamp TEXT NOT NULL,
        status INTEGER, punch INTEGER,
        synced_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (device_uid, user_id, timestamp, status, punch))''')
    conn.execute('''CREATE UNIQUE INDEX IF NOT EXISTS uq_attendance_complete_punch
        ON attendance(device_uid, user_id, timestamp, COALESCE(status, -1), COALESCE(punch, -1))''')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_attendance_user_id ON attendance(user_id)')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_attendance_timestamp ON attendance(timestamp)')
    conn.execute('''CREATE TABLE IF NOT EXISTS punch_corrections (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        attendance_id INTEGER NOT NULL REFERENCES attendance(id),
        corrected_timestamp TEXT NOT NULL,
        reason TEXT NOT NULL,
        edited_by TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')
    conn.execute('''CREATE INDEX IF NOT EXISTS idx_punch_corrections_attendance
        ON punch_corrections(attendance_id, id)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS shifts (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL,
        start_time TEXT NOT NULL, end_time TEXT NOT NULL,
        grace_minutes INTEGER NOT NULL DEFAULT 10,
        thursday_end_time TEXT NOT NULL DEFAULT '13:15')''')
    if 'thursday_end_time' not in _columns(conn, 'shifts'):
        conn.execute("ALTER TABLE shifts ADD COLUMN thursday_end_time TEXT NOT NULL DEFAULT '13:15'")
    conn.execute('''CREATE TABLE IF NOT EXISTS employee_shifts (
        user_id TEXT PRIMARY KEY, shift_id INTEGER NOT NULL REFERENCES shifts(id))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS app_users (
        id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')


def _migrate_2_employees_by_user_id(conn):
    """Key employees by user_id (what attendance/shifts use), not by the device uid.

    The device uid can be reused or changed when someone is deleted and re-enrolled; with
    it as primary key a single such row made the whole synchronisation fail.
    Also adds `active` so former employees can be excluded from reports.
    """
    conn.execute('''CREATE TABLE employees_new (
        user_id TEXT PRIMARY KEY,
        device_uid INTEGER,
        name TEXT NOT NULL DEFAULT '',
        privilege INTEGER, group_id TEXT, card_number TEXT,
        active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
        synced_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')
    conn.execute('''INSERT INTO employees_new
        (user_id, device_uid, name, privilege, group_id, card_number, synced_at)
        SELECT user_id, device_uid, name, privilege, group_id, card_number, synced_at
        FROM employees''')
    conn.execute('DROP TABLE employees')
    conn.execute('ALTER TABLE employees_new RENAME TO employees')


def _migrate_3_editing_documents_holidays_sync(conn):
    # --- attendance: manual punches + natural-key de-duplication -------------------
    cols = _columns(conn, 'attendance')
    if 'source' not in cols:
        conn.execute("ALTER TABLE attendance ADD COLUMN source TEXT NOT NULL DEFAULT 'device'")
    if 'added_by' not in cols:
        conn.execute('ALTER TABLE attendance ADD COLUMN added_by TEXT')
    if 'add_reason' not in cols:
        conn.execute('ALTER TABLE attendance ADD COLUMN add_reason TEXT')
    # A device punch is identified by (employee, time). The old key also contained the
    # device's record number, which is firmware dependent and could create duplicates.
    duplicates = conn.execute('''SELECT COUNT(*) FROM attendance WHERE id NOT IN
        (SELECT MIN(id) FROM attendance GROUP BY user_id, timestamp)''').fetchone()[0]
    if duplicates:
        log.warning('Merging %d duplicate punches (same employee and time)', duplicates)
        conn.execute('''UPDATE punch_corrections SET attendance_id = (
              SELECT MIN(b.id) FROM attendance a JOIN attendance b
                ON b.user_id = a.user_id AND b.timestamp = a.timestamp
              WHERE a.id = punch_corrections.attendance_id)
            WHERE attendance_id IN (SELECT id FROM attendance WHERE id NOT IN
                (SELECT MIN(id) FROM attendance GROUP BY user_id, timestamp))''')
        conn.execute('''DELETE FROM attendance WHERE id NOT IN
            (SELECT MIN(id) FROM attendance GROUP BY user_id, timestamp)''')
    conn.execute('''CREATE UNIQUE INDEX IF NOT EXISTS uq_attendance_device_punch
        ON attendance(user_id, timestamp) WHERE source = 'device' ''')

    # --- corrections can now also void a punch --------------------------------------
    if 'action' not in _columns(conn, 'punch_corrections'):
        conn.execute("ALTER TABLE punch_corrections ADD COLUMN action TEXT NOT NULL DEFAULT 'edit'")

    # --- official letters / leave (same layout as the earlier, removed feature) -----
    conn.execute('''CREATE TABLE IF NOT EXISTS attendance_documents (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL REFERENCES employees(user_id),
        category TEXT NOT NULL CHECK(category IN ('sick_leave','official_letter','official_duty')),
        document_number TEXT NOT NULL DEFAULT '',
        start_date TEXT NOT NULL,
        end_date TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        file_name TEXT NOT NULL,
        stored_name TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected')),
        created_by TEXT NOT NULL,
        reviewed_by TEXT,
        reviewed_at TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')
    conn.execute('''CREATE INDEX IF NOT EXISTS idx_attendance_documents_dates
        ON attendance_documents(user_id, start_date, end_date, status)''')

    # --- public holidays, synchronisation log -----------------------------------------
    conn.execute('''CREATE TABLE IF NOT EXISTS holidays (
        date TEXT PRIMARY KEY, name TEXT NOT NULL,
        created_by TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS sync_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        ok INTEGER NOT NULL DEFAULT 0,
        employees INTEGER, new_punches INTEGER, received INTEGER,
        device_time TEXT, drift_seconds INTEGER,
        message TEXT NOT NULL DEFAULT '')''')


def _migrate_4_elevated_access(conn):
    """A second, separate code that gates editing/voiding/adding punches and seeing the
    original record and correction history. An ordinary login never sees any of this; the
    code is set from the terminal only (`python set_elevated_password.py`), never the web UI.
    """
    if 'elevated_password_hash' not in _columns(conn, 'app_users'):
        conn.execute('ALTER TABLE app_users ADD COLUMN elevated_password_hash TEXT')


MIGRATIONS = {
    1: _migrate_1_baseline,
    2: _migrate_2_employees_by_user_id,
    3: _migrate_3_editing_documents_holidays_sync,
    4: _migrate_4_elevated_access,
}

EFFECTIVE_VIEW = '''
CREATE VIEW effective_attendance AS
SELECT a.id, a.user_id, a.source, a.added_by, a.add_reason,
       a.timestamp AS original_timestamp,
       COALESCE(c.corrected_timestamp, a.timestamp) AS effective_timestamp,
       CASE WHEN c.action = 'void' THEN 1 ELSE 0 END AS voided,
       c.id AS correction_id, c.reason AS correction_reason,
       c.edited_by AS corrected_by, c.created_at AS corrected_at
FROM attendance a
LEFT JOIN punch_corrections c
       ON c.id = (SELECT MAX(id) FROM punch_corrections WHERE attendance_id = a.id)
'''


def init_db(database_path, backup_dir=None):
    """Create or upgrade the database. Safe to call on every start."""
    path = Path(database_path)
    existed = path.exists() and path.stat().st_size > 0
    conn = get_connection(path, autocommit=True)
    try:
        current = conn.execute('PRAGMA user_version').fetchone()[0]
        if current > SCHEMA_VERSION:
            raise RuntimeError(f'Database version {current} is newer than this program '
                               f'({SCHEMA_VERSION}). Please update the program.')
        if current < SCHEMA_VERSION:
            if existed and backup_dir:
                backup_database(path, backup_dir, prefix='before-upgrade', keep=10)
            conn.execute('PRAGMA foreign_keys = OFF')  # needed to rebuild a parent table
            for version in range(current + 1, SCHEMA_VERSION + 1):
                conn.execute('BEGIN IMMEDIATE')
                try:
                    MIGRATIONS[version](conn)
                    conn.execute(f'PRAGMA user_version = {version}')
                    problems = conn.execute('PRAGMA foreign_key_check').fetchall()
                    if problems:  # report, but never lock the user out of their own data
                        log.warning('foreign_key_check found %d orphan rows after v%d',
                                    len(problems), version)
                    conn.execute('COMMIT')
                except Exception:
                    conn.execute('ROLLBACK')
                    raise
            conn.execute('PRAGMA foreign_keys = ON')
        conn.execute('DROP VIEW IF EXISTS effective_attendance')
        conn.execute(EFFECTIVE_VIEW)
    finally:
        conn.close()


# --------------------------------------------------------------------------- backups
def backup_database(database_path, backup_dir, prefix='attendance', keep=30):
    """Consistent copy using SQLite's backup API (safe while the app is running)."""
    backup_dir = Path(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / f'{prefix}-{clock.now():%Y%m%d-%H%M%S}.db'
    src = sqlite3.connect(str(database_path))
    dst = sqlite3.connect(str(target))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    old = sorted(backup_dir.glob(f'{prefix}-*.db'))[:-keep] if keep else []
    for stale in old:
        with contextlib.suppress(OSError):
            stale.unlink()
    return target


def backup_if_due(database_path, backup_dir, max_age_hours=24, keep=30):
    """Make a backup unless one newer than max_age_hours already exists."""
    backup_dir = Path(backup_dir)
    existing = sorted(backup_dir.glob('attendance-*.db')) if backup_dir.exists() else []
    if existing:
        age = clock.now().timestamp() - existing[-1].stat().st_mtime
        if age < max_age_hours * 3600:
            return None
    return backup_database(database_path, backup_dir, keep=keep)


# --------------------------------------------------------------------------- device import
def _clean_timestamp(value):
    if hasattr(value, 'isoformat'):
        return value.isoformat(sep=' ', timespec='seconds')
    return str(value)


def save_employees(conn, device_users):
    """Insert/update employees, keyed by user_id. Never touches `active` or passwords."""
    saved = 0
    for user in device_users:
        device_uid = getattr(user, 'uid', None)
        user_id = str(getattr(user, 'user_id', '') or device_uid or '').strip()
        if not user_id:
            continue
        name = str(getattr(user, 'name', '') or '').strip()
        group_id = getattr(user, 'group_id', None)
        card = getattr(user, 'card', None)
        conn.execute('''
            INSERT INTO employees (user_id, device_uid, name, privilege, group_id, card_number, synced_at)
            VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(user_id) DO UPDATE SET
                device_uid = excluded.device_uid,
                name = CASE WHEN excluded.name <> '' THEN excluded.name ELSE employees.name END,
                privilege = excluded.privilege,
                group_id = excluded.group_id,
                card_number = excluded.card_number,
                synced_at = CURRENT_TIMESTAMP''',
            (user_id, None if device_uid is None else int(device_uid), name,
             getattr(user, 'privilege', None),
             None if group_id is None else str(group_id),
             None if card is None else str(card)))
        saved += 1
    return saved


def save_attendance(conn, records):
    """Insert device punches; a punch already stored for (employee, time) is skipped."""
    inserted = 0
    for record in records:
        raw = getattr(record, 'timestamp', None)
        if raw is None:
            continue
        device_uid = getattr(record, 'uid', None)
        device_uid = -1 if device_uid is None else int(device_uid)
        user_id = str(getattr(record, 'user_id', '') or device_uid).strip()
        cursor = conn.execute('''
            INSERT OR IGNORE INTO attendance (device_uid, user_id, timestamp, status, punch, source)
            VALUES (?, ?, ?, ?, ?, 'device')''',
            (device_uid, user_id, _clean_timestamp(raw),
             getattr(record, 'status', None), getattr(record, 'punch', None)))
        inserted += cursor.rowcount
    return inserted
