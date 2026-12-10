import threading
from datetime import datetime

import db
import sync
from tests.helpers import FakeDevice, TempEnv, device_user, punch


class SyncTests(TempEnv):
    def run_sync(self, device):
        return sync.synchronize(self.db_path, device, self.backup_dir)

    def device(self, **kw):
        users = [device_user('100', 'Ali'), device_user('200', 'Zia')]
        records = [punch('100', datetime(2026, 12, 5, 8, 0)), punch('100', datetime(2026, 12, 5, 16, 0)),
                   punch('200', datetime(2026, 12, 5, 8, 20))]
        return FakeDevice(kw.pop('users', users), kw.pop('records', records), **kw)

    def log_row(self):
        with self.conn() as c:
            return c.execute('SELECT * FROM sync_log ORDER BY id DESC LIMIT 1').fetchone()

    def test_successful_sync_stores_data_logs_and_disconnects(self):
        device = self.device()
        result = self.run_sync(device)
        self.assertEqual((result['employees'], result['new_punches'], result['received']), (2, 3, 3))
        self.assertTrue(device.conn.disconnected)
        row = self.log_row()
        self.assertEqual((row['ok'], row['new_punches'], row['message']), (1, 3, 'OK'))
        self.assertIsNotNone(row['finished_at'])

    def test_second_sync_adds_nothing(self):
        self.run_sync(self.device())
        self.assertEqual(self.run_sync(self.device())['new_punches'], 0)
        with self.conn() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM attendance').fetchone()[0], 3)

    def test_clock_drift_is_recorded(self):
        result = self.run_sync(self.device(device_time=datetime(2026, 12, 5, 19, 55)))   # 5 min behind
        self.assertEqual(result['drift_seconds'], -300)
        self.assertEqual(self.log_row()['drift_seconds'], -300)

    def test_sync_works_when_device_does_not_report_time(self):
        result = self.run_sync(self.device(fail_on='time'))
        self.assertIsNone(result['drift_seconds'])
        self.assertEqual(result['new_punches'], 3)

    def test_unreachable_device_fails_cleanly_and_is_logged(self):
        for stage in ('connect', 'users'):
            with self.assertRaises(sync.SyncFailed):
                self.run_sync(self.device(fail_on=stage))
            row = self.log_row()
            self.assertEqual(row['ok'], 0)
            self.assertTrue(row['message'])
        with self.conn() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM attendance').fetchone()[0], 0)

    def test_failed_sync_disconnects_the_device(self):
        device = self.device(fail_on='users')
        with self.assertRaises(sync.SyncFailed):
            self.run_sync(device)
        self.assertTrue(device.conn.disconnected)

    def test_lock_is_released_after_failure(self):
        with self.assertRaises(sync.SyncFailed):
            self.run_sync(self.device(fail_on='connect'))
        self.assertEqual(self.run_sync(self.device())['new_punches'], 3)

    def test_save_is_atomic_one_bad_record_stores_nothing(self):
        class Boom:
            user_id, uid, status, punch = '300', 3, 0, 0
            @property
            def timestamp(self):
                raise RuntimeError('corrupt record')
        good = punch('100', datetime(2026, 12, 5, 8, 0))
        with self.assertRaises(sync.SyncFailed):
            self.run_sync(self.device(records=[good, Boom()]))
        with self.conn() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM attendance').fetchone()[0], 0)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM employees').fetchone()[0], 0)

    def test_second_simultaneous_sync_is_refused(self):
        started, release = threading.Event(), threading.Event()

        class SlowDevice(FakeDevice):
            def connect(inner):
                started.set()
                release.wait(5)
                return super().connect()

        slow = SlowDevice([device_user('100', 'Ali')], [])
        worker = threading.Thread(target=lambda: self.run_sync(slow))
        worker.start()
        self.assertTrue(started.wait(5))
        with self.assertRaises(sync.SyncBusy):
            self.run_sync(self.device())
        release.set()
        worker.join(5)
        self.assertEqual(self.run_sync(self.device())['new_punches'], 3)      # lock free again

    def test_reenrolled_employee_does_not_break_sync(self):
        self.run_sync(self.device())
        again = self.device(users=[device_user('100', 'Ali', uid=50), device_user('200', 'Zia')])
        self.assertEqual(self.run_sync(again)['employees'], 2)

    def test_daily_backup_is_made_after_sync_and_not_repeated(self):
        self.run_sync(self.device())
        self.run_sync(self.device())
        self.assertEqual(len(list(self.backup_dir.glob('attendance-*.db'))), 1)

    def test_sync_never_calls_destructive_device_methods(self):
        device = self.device()
        called = []
        original = type(device.conn).__getattribute__

        def spy(obj, name):
            if not name.startswith('_') and callable(original(obj, name)):
                called.append(name)
            return original(obj, name)
        type(device.conn).__getattribute__ = spy
        try:
            self.run_sync(device)
        finally:
            type(device.conn).__getattribute__ = original
        self.assertTrue(set(called) <= {'get_time', 'get_users', 'get_attendance', 'disconnect'}, called)
