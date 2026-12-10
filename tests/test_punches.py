from datetime import datetime

import db
import punches
from tests.helpers import TempEnv, SAT


class PunchEditingTests(TempEnv):
    def setUp(self):
        super().setUp()
        self.seed()
        self.add_punches('100', f'{SAT} 08:00:00', f'{SAT} 16:00:00')
        with self.conn() as c:
            self.first = c.execute("SELECT id FROM attendance ORDER BY timestamp LIMIT 1").fetchone()[0]

    def effective(self, include_voided=False):
        with self.conn() as c:
            sql = "SELECT * FROM effective_attendance WHERE user_id='100'" + ('' if include_voided else ' AND voided=0')
            return [dict(r) for r in c.execute(sql + ' ORDER BY effective_timestamp')]

    # ---- edit
    def test_edit_changes_effective_time_but_never_the_original(self):
        with db.db_session(self.db_path) as c:
            punches.edit_punch(c, self.first, f'{SAT}T08:30', 'device clock was wrong', 'admin', self.now)
        row = self.effective()[0]
        self.assertEqual(row['effective_timestamp'], f'{SAT} 08:30:00')
        self.assertEqual(row['original_timestamp'], f'{SAT} 08:00:00')
        with self.conn() as c:
            self.assertEqual(c.execute('SELECT timestamp FROM attendance WHERE id=?', (self.first,)).fetchone()[0],
                             f'{SAT} 08:00:00')

    def test_second_edit_wins_and_history_keeps_both(self):
        with db.db_session(self.db_path) as c:
            punches.edit_punch(c, self.first, f'{SAT}T08:30', 'first fix', 'admin', self.now)
            punches.edit_punch(c, self.first, f'{SAT}T08:45', 'second fix', 'admin', self.now)
        self.assertEqual(self.effective()[0]['effective_timestamp'], f'{SAT} 08:45:00')
        with self.conn() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM punch_corrections').fetchone()[0], 2)

    def test_edit_needs_reason_and_valid_new_time(self):
        with db.db_session(self.db_path) as c:
            for ts, reason in ((f'{SAT}T09:00', ''), (f'{SAT}T09:00', 'ab'), ('garbage', 'valid reason'),
                               (f'{SAT}T08:00', 'same time'), ('2026-12-06T09:00', 'in the future'),
                               ('1999-01-01T09:00', 'too old')):
                with self.assertRaises(punches.PunchError, msg=(ts, reason)):
                    punches.edit_punch(c, self.first, ts, reason, 'admin', self.now)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM punch_corrections').fetchone()[0], 0)

    def test_edit_cannot_collide_with_another_punch_of_same_employee(self):
        with db.db_session(self.db_path) as c:
            with self.assertRaises(punches.PunchError):
                punches.edit_punch(c, self.first, f'{SAT}T16:00', 'collide', 'admin', self.now)

    def test_timezone_suffix_is_ignored_not_crashing(self):
        with db.db_session(self.db_path) as c:
            punches.edit_punch(c, self.first, f'{SAT}T08:20+00:00', 'tz string', 'admin', self.now)
        self.assertEqual(self.effective()[0]['effective_timestamp'], f'{SAT} 08:20:00')

    def test_unknown_punch_is_reported(self):
        with db.db_session(self.db_path) as c:
            with self.assertRaises(punches.PunchError):
                punches.edit_punch(c, 9999, f'{SAT}T09:00', 'nothing there', 'admin', self.now)

    # ---- void / restore
    def test_void_hides_from_reports_but_keeps_row_and_original(self):
        with db.db_session(self.db_path) as c:
            punches.void_punch(c, self.first, 'accidental tap', 'admin', self.now)
        self.assertEqual(len(self.effective()), 1)
        voided = [r for r in self.effective(True) if r['voided']]
        self.assertEqual(voided[0]['original_timestamp'], f'{SAT} 08:00:00')
        self.assertEqual(voided[0]['correction_reason'], 'accidental tap')

    def test_cannot_void_twice_or_edit_a_voided_punch(self):
        with db.db_session(self.db_path) as c:
            punches.void_punch(c, self.first, 'accidental tap', 'admin', self.now)
            with self.assertRaises(punches.PunchError):
                punches.void_punch(c, self.first, 'again', 'admin', self.now)
            with self.assertRaises(punches.PunchError):
                punches.edit_punch(c, self.first, f'{SAT}T09:00', 'edit voided', 'admin', self.now)

    def test_restore_brings_the_punch_back_with_its_last_time(self):
        with db.db_session(self.db_path) as c:
            punches.edit_punch(c, self.first, f'{SAT}T08:30', 'fix', 'admin', self.now)
            punches.void_punch(c, self.first, 'oops', 'admin', self.now)
            punches.restore_punch(c, self.first, 'it was right', 'admin', self.now)
        rows = self.effective()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['effective_timestamp'], f'{SAT} 08:30:00')
        self.assertEqual(rows[0]['voided'], 0)

    def test_restore_of_active_punch_is_refused(self):
        with db.db_session(self.db_path) as c:
            with self.assertRaises(punches.PunchError):
                punches.restore_punch(c, self.first, 'not voided', 'admin', self.now)

    # ---- add missing punch
    def test_manual_punch_is_added_marked_and_counted(self):
        with db.db_session(self.db_path) as c:
            new_id = punches.add_manual_punch(c, '200', f'{SAT}T08:05', 'forgot to punch', 'admin', self.now)
            row = c.execute('SELECT * FROM effective_attendance WHERE id=?', (new_id,)).fetchone()
        self.assertEqual((row['source'], row['added_by'], row['add_reason']), ('manual', 'admin', 'forgot to punch'))
        self.assertEqual(row['effective_timestamp'], f'{SAT} 08:05:00')

    def test_manual_punch_validation(self):
        with db.db_session(self.db_path) as c:
            for user, ts, reason in (('999', f'{SAT}T08:05', 'unknown employee'), ('200', f'{SAT}T08:05', ''),
                                     ('200', '2026-12-08T08:00', 'future'), ('100', f'{SAT}T08:00', 'duplicate')):
                with self.assertRaises(punches.PunchError, msg=(user, ts, reason)):
                    punches.add_manual_punch(c, user, ts, reason, 'admin', self.now)

    def test_manual_punch_can_be_voided_like_any_other(self):
        with db.db_session(self.db_path) as c:
            new_id = punches.add_manual_punch(c, '200', f'{SAT}T08:05', 'forgot', 'admin', self.now)
            punches.void_punch(c, new_id, 'entered by mistake', 'admin', self.now)
            self.assertEqual(c.execute("SELECT voided FROM effective_attendance WHERE id=?", (new_id,)).fetchone()[0], 1)

    def test_correction_history_uses_local_time(self):
        with db.db_session(self.db_path) as c:
            punches.edit_punch(c, self.first, f'{SAT}T08:30', 'fix', 'admin', datetime(2026, 12, 5, 21, 15, 3))
            self.assertEqual(c.execute('SELECT created_at FROM punch_corrections').fetchone()[0], '2026-12-05 21:15:03')
