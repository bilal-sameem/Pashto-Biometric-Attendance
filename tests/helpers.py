"""Shared test helpers: temporary app/database, fake device, seed data."""
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import clock
import db
from attendance_app import create_app

# Fixed calendar used by many tests (Gregorian):
#   2026-12-03 Thursday | 12-04 Friday | 12-05 Saturday | 12-06 Sunday | 12-07 Monday
SAT = '2026-12-05'
EVENING = datetime(2026, 12, 5, 20, 0)      # after the shift ended
NOON = datetime(2026, 12, 5, 12, 30)        # shift still running


def punch(user_id, ts, uid=1, status=0, kind=0):
    return SimpleNamespace(uid=uid, user_id=user_id, timestamp=ts, status=status, punch=kind)


def device_user(user_id, name, uid=None):
    return SimpleNamespace(uid=uid or int(user_id), user_id=str(user_id), name=name,
                           privilege=0, group_id='', card=0)


class FakeConnection:
    def __init__(self, users, records, device_time, fail_on=None):
        self._users, self._records, self._time, self.fail_on = users, records, device_time, fail_on
        self.disconnected = False

    def get_time(self):
        if self.fail_on == 'time':
            raise RuntimeError('no time')
        return self._time

    def get_users(self):
        if self.fail_on == 'users':
            raise TimeoutError('device unreachable')
        return self._users

    def get_attendance(self):
        return self._records

    def disconnect(self):
        self.disconnected = True


class FakeDevice:
    def __init__(self, users=(), records=(), device_time=None, fail_on=None):
        self.conn = FakeConnection(list(users), list(records), device_time or datetime(2026, 12, 5, 20, 0), fail_on)

    def connect(self):
        if self.conn.fail_on == 'connect':
            raise ConnectionError('cannot connect')
        return self.conn

    def __call__(self):          # usable directly as a device_factory
        return self


class TempEnv(unittest.TestCase):
    """Fresh database + folders per test; the system clock is frozen to EVENING."""

    now = EVENING

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='attendance_test_'))
        self.db_path = self.tmp / 'test.db'
        self.backup_dir = self.tmp / 'backups'
        self.upload_dir = self.tmp / 'uploads'
        db.init_db(self.db_path)
        patcher = mock.patch.object(clock, 'now', lambda: self.now)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def conn(self):
        return db.get_connection(self.db_path)

    def seed(self, employees=(('100', 'Ali'), ('200', 'Zia')), shift=True):
        """Employees + one 08:00-16:00 shift (grace 10, Thursday end 13:15) assigned to everyone."""
        with db.db_session(self.db_path) as c:
            db.save_employees(c, [device_user(uid, name) for uid, name in employees])
            if shift:
                c.execute("INSERT INTO shifts(name,start_time,end_time,grace_minutes,thursday_end_time) "
                          "VALUES ('Day','08:00','16:00',10,'13:15')")
                c.execute('INSERT INTO employee_shifts(user_id, shift_id) SELECT user_id, 1 FROM employees')

    def add_punches(self, user_id, *timestamps):
        with db.db_session(self.db_path) as c:
            db.save_attendance(c, [punch(user_id, datetime.fromisoformat(t)) for t in timestamps])


class AppEnv(TempEnv):
    def setUp(self):
        super().setUp()
        self.device = FakeDevice()
        self.app = create_app({
            'DATABASE_PATH': self.db_path, 'BACKUP_DIR': self.backup_dir, 'UPLOAD_DIR': self.upload_dir,
            'SECRET_KEY': 'test-secret', 'DEVICE_FACTORY': lambda: self.device, 'PROPAGATE_EXCEPTIONS': True,
        })
        self.client = self.app.test_client()

    def login(self, client=None):
        """Create the admin directly and put a logged-in session + CSRF token in the client."""
        from werkzeug.security import generate_password_hash
        client = client or self.client
        with db.db_session(self.db_path) as c:
            row = c.execute("SELECT id FROM app_users WHERE username='admin'").fetchone()
            uid = row['id'] if row else c.execute(
                "INSERT INTO app_users(username,password_hash) VALUES('admin',?)",
                (generate_password_hash('password123'),)).lastrowid
        with client.session_transaction() as s:
            s['user_id'], s['username'], s['_csrf'] = uid, 'admin', 'tok'
        return client

    def elevate(self, code='secret-code', client=None):
        """Set the logged-in admin's extra code and unlock the session for it (shortcut for tests
        that need elevated access without exercising the code-entry form itself)."""
        from werkzeug.security import generate_password_hash
        client = client or self.client
        with db.db_session(self.db_path) as c:
            c.execute("UPDATE app_users SET elevated_password_hash = ? WHERE username='admin'",
                     (generate_password_hash(code),))
        with client.session_transaction() as s:
            s['elevated_until'] = (self.now + timedelta(minutes=20)).timestamp()
        return code

    def post(self, url, data=None, **kw):
        data = dict(data or {})
        data.setdefault('csrf_token', 'tok')
        return self.client.post(url, data=data, **kw)

    def html(self, url, status=200):
        response = self.client.get(url)
        self.assertEqual(response.status_code, status, url)
        return response.get_data(as_text=True)
