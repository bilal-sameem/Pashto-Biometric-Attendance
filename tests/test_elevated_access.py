"""The extra code that gates attendance editing: hidden from an ordinary login, nothing
lost or logged differently underneath it, and the editing features themselves still work
correctly once it is entered."""
from datetime import timedelta

import db
from tests.helpers import AppEnv, EVENING, SAT


class HiddenFromOrdinaryLoginTests(AppEnv):
    """No elevated code has been set / entered: attendance must look untouched."""

    def setUp(self):
        super().setUp()
        self.login()
        self.seed()
        self.add_punches('100', f'{SAT} 07:55:00', f'{SAT} 16:05:00')
        with db.db_session(self.db_path) as c:
            pid = c.execute("SELECT id FROM attendance WHERE user_id='100' LIMIT 1").fetchone()['id']
            c.execute('''INSERT INTO punch_corrections(attendance_id, corrected_timestamp, reason, edited_by, action)
                         VALUES (?, ?, 'x', 'admin', 'edit')''', (pid, f'{SAT} 08:00:00'))
        self.punch_id = pid

    def test_attendance_list_shows_no_edit_link_no_add_button_no_badges(self):
        body = self.html('/attendance')
        self.assertNotIn('سمول', body)
        self.assertNotIn('هېر شوی ثبت زیاتول', body)
        self.assertNotIn('سم شوی', body)
        self.assertNotIn('لاسي ثبت', body)
        self.assertNotIn('لغوه شوي هم وښيه', body)                 # the "show voided too" checkbox itself

    def test_voided_punches_never_appear_even_if_the_query_string_asks(self):
        with db.db_session(self.db_path) as c:
            c.execute('''INSERT INTO punch_corrections(attendance_id, corrected_timestamp, reason, edited_by, action)
                         VALUES (?, ?, 'x', 'admin', 'void')''', (self.punch_id, f'{SAT} 08:00:00'))
        self.assertNotIn('لغوه شوی', self.html('/attendance?voided=1'))

    def test_edit_add_void_restore_all_show_a_bare_code_prompt_not_the_real_page(self):
        for response, body in [
            (None, self.html(f'/attendance/{self.punch_id}/edit')),
            (None, self.html('/attendance/new')),
        ]:
            self.assertIn('name="elevate_code"', body)
            self.assertNotIn('اصلي ثبت', body)
            self.assertNotIn('د سمون تاریخچه', body)
        for url in (f'/attendance/{self.punch_id}/void', f'/attendance/{self.punch_id}/restore'):
            body = self.post(url, {'reason': 'quietly fixing it'}).get_data(as_text=True)
            self.assertIn('name="elevate_code"', body)
        with db.db_session(self.db_path) as c:
            still = c.execute('SELECT COUNT(*) FROM punch_corrections WHERE attendance_id = ?',
                              (self.punch_id,)).fetchone()[0]
        self.assertEqual(still, 1)                                 # the void/restore attempts above did nothing

    def test_wrong_code_also_gets_only_the_prompt_and_changes_nothing(self):
        import set_elevated_password
        set_elevated_password.set_elevated_password(self.db_path, 'admin', 'the-real-code')
        body = self.post(f'/attendance/{self.punch_id}/edit', {'elevate_code': 'guessed'}).get_data(as_text=True)
        self.assertIn('name="elevate_code"', body)
        self.assertNotIn('اصلي ثبت', body)

    def test_no_trace_anywhere_in_the_page_that_this_feature_exists(self):
        # Nothing on an ordinary page should name or hint at the mechanism.
        for url in ('/', '/attendance', '/reports'):
            body = self.html(url)
            self.assertNotIn('elevate', body.lower())
            self.assertNotIn('کوډ', body)


class UnlockedEditingTests(AppEnv):
    """Once the right code is entered, every editing feature behaves exactly as before."""

    def setUp(self):
        super().setUp()
        self.login()
        self.seed()
        self.add_punches('100', f'{SAT} 07:55:00', f'{SAT} 16:05:00')
        with db.db_session(self.db_path) as c:
            self.punch_id = c.execute("SELECT id FROM attendance WHERE user_id='100' LIMIT 1").fetchone()['id']
        self.elevate()

    def test_attendance_list_now_shows_the_edit_link_and_add_button(self):
        body = self.html('/attendance')
        self.assertIn('سمول', body)
        self.assertIn('هېر شوی ثبت زیاتول', body)

    def test_edit_shows_the_real_page_with_original_and_history(self):
        body = self.html(f'/attendance/{self.punch_id}/edit')
        self.assertIn('اصلي ثبت', body)
        self.assertIn('سمه نېټه او وخت', body)

    def test_editing_voiding_restoring_and_adding_a_punch_all_still_work(self):
        self.post(f'/attendance/{self.punch_id}/edit', {'corrected_timestamp': '2026-12-05T08:10', 'reason': 'late sync'})
        with db.db_session(self.db_path) as c:
            row = c.execute('SELECT effective_timestamp FROM effective_attendance WHERE id = ?',
                            (self.punch_id,)).fetchone()
        self.assertEqual(row['effective_timestamp'], '2026-12-05 08:10:00')
        self.post(f'/attendance/{self.punch_id}/void', {'reason': 'duplicate'})
        self.assertIn('لغوه شوی', self.html('/attendance?voided=1'))
        self.post(f'/attendance/{self.punch_id}/restore', {'reason': 'was fine after all'})
        self.assertNotIn('voided-row', self.html('/attendance'))
        self.post('/attendance/new', {'user_id': '100', 'timestamp': '2026-12-05T08:05', 'reason': 'forgot to punch'})
        self.assertIn('لاسي ثبت', self.html('/attendance'))

    def test_lock_link_immediately_re_locks_the_session(self):
        self.html(f'/attendance/{self.punch_id}/edit')             # still unlocked
        self.post('/attendance/lock')
        body = self.html(f'/attendance/{self.punch_id}/edit')
        self.assertIn('name="elevate_code"', body)


class ExpiryAndThrottleTests(AppEnv):
    def setUp(self):
        super().setUp()
        self.login()
        self.seed()

    def test_elevation_expires_and_then_needs_the_code_again(self):
        import set_elevated_password
        set_elevated_password.set_elevated_password(self.db_path, 'admin', 'the-real-code')
        self.post('/attendance/new', {'elevate_code': 'the-real-code'})
        self.assertIn('کارکوونکی وټاکئ', self.html('/attendance/new'))      # unlocked
        with self.client.session_transaction() as s:
            s['elevated_until'] = (EVENING - timedelta(seconds=1)).timestamp()    # force expiry
        body = self.html('/attendance/new')
        self.assertIn('name="elevate_code"', body)
        self.assertNotIn('کارکوونکی وټاکئ', body)

    def test_repeated_wrong_codes_get_throttled_like_login(self):
        import set_elevated_password
        set_elevated_password.set_elevated_password(self.db_path, 'admin', 'the-real-code')
        for _ in range(5):
            self.post('/attendance/new', {'elevate_code': 'nope'})
        response = self.post('/attendance/new', {'elevate_code': 'the-real-code'})
        self.assertEqual(response.status_code, 429)
        self.assertNotIn('کارکوونکی وټاکئ', self.html('/attendance/new'))
