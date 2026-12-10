import sqlite3
from datetime import datetime

import clock
import db
from tests.helpers import TempEnv, device_user, punch

# The schema exactly as the ORIGINAL project created it (before versioned migrations).
OLD_SCHEMA = '''
CREATE TABLE employees (device_uid INTEGER PRIMARY KEY, user_id TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL DEFAULT '', privilege INTEGER, group_id TEXT, card_number TEXT,
    synced_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE attendance (id INTEGER PRIMARY KEY AUTOINCREMENT, device_uid INTEGER NOT NULL DEFAULT -1,
    user_id TEXT NOT NULL, timestamp TEXT NOT NULL, status INTEGER, punch INTEGER,
    synced_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE (device_uid, user_id, timestamp, status, punch));
CREATE TABLE punch_corrections (id INTEGER PRIMARY KEY AUTOINCREMENT, attendance_id INTEGER NOT NULL REFERENCES attendance(id),
    corrected_timestamp TEXT NOT NULL, reason TEXT NOT NULL, edited_by TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE shifts (id INTEGER PRIMARY KEY, name TEXT NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL,
    grace_minutes INTEGER NOT NULL DEFAULT 10, thursday_end_time TEXT NOT NULL DEFAULT '13:15');
CREATE TABLE employee_shifts (user_id TEXT PRIMARY KEY, shift_id INTEGER NOT NULL REFERENCES shifts(id));
CREATE TABLE app_users (id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE attendance_documents (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL REFERENCES employees(user_id),
    category TEXT NOT NULL CHECK(category IN ('sick_leave','official_letter','official_duty')),
    document_number TEXT NOT NULL DEFAULT '', start_date TEXT NOT NULL, end_date TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '', file_name TEXT NOT NULL, stored_name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected')),
    created_by TEXT NOT NULL, reviewed_by TEXT, reviewed_at TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
'''


class MigrationTests(TempEnv):
    def test_fresh_database_is_at_current_version_with_all_objects(self):
        with db.db_session(self.db_path) as c:
            self.assertEqual(c.execute('PRAGMA user_version').fetchone()[0], db.SCHEMA_VERSION)
            names = {r['name'] for r in c.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
        for expected in ('employees', 'attendance', 'punch_corrections', 'shifts', 'employee_shifts', 'app_users',
                         'attendance_documents', 'holidays', 'sync_log', 'effective_attendance'):
            self.assertIn(expected, names)

    def test_init_is_idempotent(self):
        db.init_db(self.db_path)
        db.init_db(self.db_path)
        with db.db_session(self.db_path) as c:
            self.assertEqual(c.execute('PRAGMA user_version').fetchone()[0], db.SCHEMA_VERSION)

    def test_old_database_is_upgraded_without_losing_data_and_is_backed_up_first(self):
        old = self.tmp / 'old.db'
        raw = sqlite3.connect(old)
        raw.executescript(OLD_SCHEMA)
        raw.execute("INSERT INTO employees(device_uid,user_id,name) VALUES (5,'100','Ali'),(6,'200','Zia')")
        raw.execute("INSERT INTO shifts(id,name,start_time,end_time) VALUES (1,'Day','08:00','16:00')")
        raw.execute("INSERT INTO employee_shifts VALUES ('100',1)")
        raw.execute("INSERT INTO app_users(username,password_hash) VALUES ('admin','hash')")
        # two rows for the same employee+time (different record numbers/status) = duplicate punch
        raw.execute("INSERT INTO attendance(device_uid,user_id,timestamp,status,punch) VALUES (5,'100','2026-12-05 08:00:00',1,0)")
        raw.execute("INSERT INTO attendance(device_uid,user_id,timestamp,status,punch) VALUES (9,'100','2026-12-05 08:00:00',1,0)")
        raw.execute("INSERT INTO attendance(device_uid,user_id,timestamp,status,punch) VALUES (5,'100','2026-12-05 16:00:00',1,1)")
        raw.execute("INSERT INTO punch_corrections(attendance_id,corrected_timestamp,reason,edited_by) VALUES (2,'2026-12-05 08:05:00','x','admin')")
        raw.execute("INSERT INTO attendance_documents(user_id,category,start_date,end_date,file_name,stored_name,created_by) "
                    "VALUES ('200','sick_leave','2026-12-01','2026-12-02','a.pdf','b.pdf','admin')")
        raw.commit()
        raw.close()

        db.init_db(old, self.backup_dir)

        self.assertEqual(len(list(self.backup_dir.glob('before-upgrade-*.db'))), 1)
        with db.db_session(old) as c:
            self.assertEqual(c.execute('PRAGMA user_version').fetchone()[0], db.SCHEMA_VERSION)
            self.assertEqual([r['name'] for r in c.execute('SELECT name FROM employees ORDER BY user_id')], ['Ali', 'Zia'])
            self.assertEqual(c.execute("SELECT active FROM employees WHERE user_id='100'").fetchone()[0], 1)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM app_users").fetchone()[0], 1)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM attendance_documents").fetchone()[0], 1)
            # the duplicate was merged, and the correction followed the surviving row
            self.assertEqual(c.execute('SELECT COUNT(*) FROM attendance').fetchone()[0], 2)
            eff = c.execute("SELECT effective_timestamp FROM effective_attendance WHERE user_id='100' ORDER BY id").fetchall()
            self.assertEqual([r[0] for r in eff], ['2026-12-05 08:05:00', '2026-12-05 16:00:00'])
            self.assertEqual(c.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_database_from_a_newer_program_is_refused(self):
        raw = sqlite3.connect(self.db_path)
        raw.execute(f'PRAGMA user_version = {db.SCHEMA_VERSION + 1}')
        raw.close()
        with self.assertRaises(RuntimeError):
            db.init_db(self.db_path)


class ConnectionTests(TempEnv):
    def test_session_rolls_back_on_error(self):
        with self.assertRaises(ZeroDivisionError):
            with db.db_session(self.db_path) as c:
                c.execute("INSERT INTO shifts(name,start_time,end_time) VALUES ('X','08:00','16:00')")
                1 / 0
        with db.db_session(self.db_path) as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM shifts').fetchone()[0], 0)

    def test_session_closes_the_connection(self):
        holder = {}
        with db.db_session(self.db_path) as c:
            holder['c'] = c
        with self.assertRaises(sqlite3.ProgrammingError):
            holder['c'].execute('SELECT 1')


class ImportTests(TempEnv):
    def test_employee_reenrolled_with_new_device_uid_does_not_break_sync(self):
        # regression: UNIQUE(user_id) clash used to abort the whole synchronisation
        with db.db_session(self.db_path) as c:
            db.save_employees(c, [device_user('100', 'Ali', uid=1)])
            db.save_employees(c, [device_user('100', 'Ali', uid=9)])
            rows = c.execute('SELECT user_id, device_uid FROM employees').fetchall()
        self.assertEqual([(r[0], r[1]) for r in rows], [('100', 9)])

    def test_uid_reused_by_a_different_person_is_fine(self):
        with db.db_session(self.db_path) as c:
            db.save_employees(c, [device_user('100', 'Ali', uid=1)])
            db.save_employees(c, [device_user('300', 'New', uid=1)])
            self.assertEqual(c.execute('SELECT COUNT(*) FROM employees').fetchone()[0], 2)

    def test_sync_keeps_active_flag_and_local_name_when_device_name_is_blank(self):
        with db.db_session(self.db_path) as c:
            db.save_employees(c, [device_user('100', 'Ali')])
            c.execute("UPDATE employees SET active = 0 WHERE user_id = '100'")
            db.save_employees(c, [device_user('100', '')])
            row = c.execute("SELECT name, active FROM employees WHERE user_id='100'").fetchone()
        self.assertEqual((row['name'], row['active']), ('Ali', 0))

    def test_same_punch_is_stored_once_even_if_device_record_number_changes(self):
        ts = datetime(2026, 12, 5, 8, 0, 0)
        with db.db_session(self.db_path) as c:
            first = db.save_attendance(c, [punch('100', ts, uid=1)])
            second = db.save_attendance(c, [punch('100', ts, uid=77)])      # renumbered by the device
            again = db.save_attendance(c, [punch('100', ts, uid=1, status=4)])
            total = c.execute('SELECT COUNT(*) FROM attendance').fetchone()[0]
        self.assertEqual((first, second, again, total), (1, 0, 0, 1))

    def test_timestamps_are_stored_in_one_format(self):
        with db.db_session(self.db_path) as c:
            db.save_attendance(c, [punch('100', datetime(2026, 12, 5, 8, 0, 0, 123456))])
            self.assertEqual(c.execute('SELECT timestamp FROM attendance').fetchone()[0], '2026-12-05 08:00:00')

    def test_records_without_timestamp_are_skipped(self):
        with db.db_session(self.db_path) as c:
            self.assertEqual(db.save_attendance(c, [punch('100', None)]), 0)


class BackupTests(TempEnv):
    def test_backup_is_a_valid_database_and_old_ones_are_pruned(self):
        self.seed()
        times = [datetime(2026, 12, 1, 8, 0, n) for n in range(4)]
        for moment in times:
            self.now = moment
            db.backup_database(self.db_path, self.backup_dir, keep=2)
        files = sorted(self.backup_dir.glob('attendance-*.db'))
        self.assertEqual(len(files), 2)
        copy = sqlite3.connect(files[-1])
        self.assertEqual(copy.execute('SELECT COUNT(*) FROM employees').fetchone()[0], 2)
        copy.close()

    def test_backup_if_due_skips_when_recent(self):
        import os
        first = db.backup_if_due(self.db_path, self.backup_dir)
        self.assertIsNotNone(first)
        os.utime(first, (clock.now().timestamp(), clock.now().timestamp()))
        self.assertIsNone(db.backup_if_due(self.db_path, self.backup_dir))
