import csv
import io
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from unittest import mock

import calendar_af
import config
import db
from attendance_app import create_app
from tests.helpers import AppEnv, FakeDevice, SAT, device_user, punch

PROJECT = Path(__file__).resolve().parent.parent


class AuthAndSecurityTests(AppEnv):
    def test_first_visit_goes_to_setup_and_setup_creates_admin(self):
        self.assertIn('/setup', self.client.get('/').headers['Location'])
        self.html('/setup')
        bad = self.client.post('/setup', data={'username': 'admin', 'password': 'short', 'confirm_password': 'short'})
        self.assertEqual(bad.status_code, 400)                     # CSRF token missing
        with self.client.session_transaction() as s:
            s['_csrf'] = 'tok'
        self.post('/setup', {'username': 'admin', 'password': 'password123', 'confirm_password': 'password123'})
        self.assertEqual(self.client.get('/').status_code, 200)
        with self.conn() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM app_users').fetchone()[0], 1)

    def test_setup_is_closed_once_an_admin_exists(self):
        self.login()
        self.client.post('/logout', data={'csrf_token': 'tok'})
        anon = self.app.test_client()
        self.assertIn('/login', anon.get('/setup').headers['Location'])

    def test_pages_require_login(self):
        self.login()
        urls = ['/', '/attendance', '/attendance/new', '/documents', '/reports', '/employees', '/shifts', '/holidays']
        anon = self.app.test_client()
        for url in urls:
            self.assertEqual(anon.get(url).status_code, 302, url)
        for url in ('/sync', '/logout'):
            self.assertIn(anon.post(url).status_code, (302, 400), url)

    def test_all_pages_render_for_a_logged_in_admin(self):
        self.login()
        self.seed()
        for url in ('/', '/attendance', '/attendance?voided=1&q=%25_', '/attendance/new', '/documents',
                    '/documents?status=pending', '/reports', '/reports?mode=monthly', '/employees', '/shifts',
                    '/holidays'):
            self.html(url)

    def test_post_without_csrf_token_is_rejected_and_changes_nothing(self):
        self.login()
        response = self.client.post('/shifts', data={'name': 'Evil', 'start_time': '01:00', 'end_time': '02:00',
                                                     'thursday_end_time': '02:00', 'grace_minutes': '1'})
        self.assertEqual(response.status_code, 400)
        with self.conn() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM shifts').fetchone()[0], 0)
        wrong = self.client.post('/shifts', data={'csrf_token': 'wrong', 'name': 'x'})
        self.assertEqual(wrong.status_code, 400)

    def test_every_post_form_carries_a_csrf_field(self):
        self.login()
        self.seed()
        for url in ('/', '/attendance/new', '/documents', '/employees', '/shifts', '/holidays'):
            body = self.html(url)
            forms = re.findall(r'<form\b[^>]*method="post"[^>]*>(.*?)</form>', body, re.S)
            self.assertTrue(forms, url)
            for form in forms:
                self.assertIn('name="csrf_token"', form, url)

    def test_forged_session_with_the_old_published_secret_key_is_useless(self):
        self.login()
        from flask.sessions import SecureCookieSessionInterface
        old_key = 'zkteco-attendance-local-secret-change-me'      # the key that shipped in the zip's config.py
        forged_app = create_app({'DATABASE_PATH': self.db_path, 'BACKUP_DIR': self.backup_dir,
                                 'UPLOAD_DIR': self.upload_dir, 'SECRET_KEY': old_key})
        cookie = SecureCookieSessionInterface().get_signing_serializer(forged_app).dumps(
            {'user_id': 1, 'username': 'attacker'})
        attacker = self.app.test_client()
        attacker.set_cookie('attendance_session', cookie)
        self.assertEqual(attacker.get('/attendance').status_code, 302)

    def test_secret_key_is_random_persistent_and_not_in_source(self):
        with mock.patch.object(config, 'INSTANCE_DIR', self.tmp / 'inst'), mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('ATTENDANCE_SECRET_KEY', None)
            first = config.load_secret_key()
            second = config.load_secret_key()
        self.assertEqual(first, second)
        self.assertGreaterEqual(len(first), 64)
        source = (PROJECT / 'config.py').read_text(encoding='utf-8')
        self.assertNotIn('change-me', source)

    def test_session_cookie_flags(self):
        self.assertTrue(self.app.config['SESSION_COOKIE_HTTPONLY'])
        self.assertEqual(self.app.config['SESSION_COOKIE_SAMESITE'], 'Lax')

    def test_wrong_passwords_are_throttled_then_correct_login_still_works_after_reset(self):
        self.login()
        self.client.post('/logout', data={'csrf_token': 'tok'})
        client = self.app.test_client()
        for _ in range(5):
            with client.session_transaction() as s:
                s['_csrf'] = 'tok'
            r = client.post('/login', data={'csrf_token': 'tok', 'username': 'admin', 'password': 'bad-password'})
            self.assertEqual(r.status_code, 200)
        with client.session_transaction() as s:
            s['_csrf'] = 'tok'
        locked = client.post('/login', data={'csrf_token': 'tok', 'username': 'admin', 'password': 'password123'})
        self.assertEqual(locked.status_code, 429)                 # even the right password waits
        self.now = datetime(2026, 12, 5, 20, 10)                   # lock expires after 5 minutes
        with client.session_transaction() as s:
            s['_csrf'] = 'tok'
        ok = client.post('/login', data={'csrf_token': 'tok', 'username': 'admin', 'password': 'password123'})
        self.assertEqual(ok.status_code, 302)

    def test_logout_requires_post_and_clears_session(self):
        self.login()
        self.assertEqual(self.client.get('/logout').status_code, 405)
        self.post('/logout')
        self.assertEqual(self.client.get('/attendance').status_code, 302)

    def test_error_pages_do_not_leak_details(self):
        self.login()
        body = self.client.get('/no-such-page').get_data(as_text=True)
        self.assertIn('404', body)
        self.assertNotIn('Traceback', body)


class ConfigTests(AppEnv):
    def test_database_path_is_absolute_so_start_folder_does_not_matter(self):
        self.assertTrue(config.DATABASE_PATH.is_absolute())
        self.assertTrue(config.UPLOAD_DIR.is_absolute())
        self.assertTrue(config.BACKUP_DIR.is_absolute())

    def test_importing_the_app_from_another_folder_creates_nothing_there(self):
        # regression: DATABASE_PATH was relative, so a new empty database appeared in the cwd
        other = self.tmp / 'elsewhere'
        other.mkdir()
        code = ('import sys; sys.path[:0] = sys.argv[1:]; import config; '
                'print(config.DATABASE_PATH); import attendance_app')
        result = subprocess.run([sys.executable, '-I', '-c', code, str(PROJECT), *[p for p in sys.path if p]],
                                cwd=other, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(list(other.iterdir()), [])
        self.assertTrue(result.stdout.strip().startswith(str(PROJECT)))

    def test_no_orphan_template_or_leftover_external_font(self):
        self.assertTrue((PROJECT / 'templates' / 'documents.html').exists())
        self.assertNotIn('googleapis', (PROJECT / 'static' / 'style.css').read_text(encoding='utf-8'))
        for template in (PROJECT / 'templates').glob('*.html'):
            self.assertNotIn('pashto_num', template.read_text(encoding='utf-8'))


class DashboardTests(AppEnv):
    def setUp(self):
        super().setUp()
        self.login()
        self.seed([('1', 'Present'), ('2', 'Late'), ('3', 'Absent')])
        self.add_punches('1', f'{SAT} 08:00:00', f'{SAT} 16:00:00')
        self.add_punches('2', f'{SAT} 09:00:00', f'{SAT} 16:00:00')

    def test_dashboard_numbers_are_correct(self):
        body = self.html('/')
        cards = dict(re.findall(r'<span>([^<]+)</span><span class="stat-icon[^"]*">[^<]*</span></div><strong>(\d+)</strong>', body))
        self.assertEqual(cards['ټول کارکوونکي'], '3')
        self.assertEqual(cards['ټول حاضر'], '2')
        self.assertEqual(cards['په وخت حاضر'], '1')
        self.assertEqual(cards['ناوخته حاضر'], '1')
        self.assertEqual(cards['غیر حاضر'], '1')

    def test_late_and_incomplete_cards_list_their_people(self):
        with db.db_session(self.db_path) as c:
            db.save_employees(c, [device_user('4', 'Half')])
            c.execute('INSERT INTO employee_shifts(user_id, shift_id) VALUES (?, 1)', ('4',))
        self.add_punches('4', f'{SAT} 15:00:00')                       # afternoon only -> incomplete
        body = self.html('/')
        late_card = re.search(r'<a class="stat-card amber[^>]*>(?:(?!</a>).)*ناوخته حاضر(?:(?!</a>).)*</a>', body, re.S).group(0)
        self.assertIn('<li>Late</li>', late_card)
        self.assertNotIn('Present', late_card)
        incomplete_card = re.search(r'<a class="stat-card amber[^>]*>(?:(?!</a>).)*نیمګړی(?:(?!</a>).)*</a>', body, re.S).group(0)
        self.assertIn('<li>Half</li>', incomplete_card)

    def test_clicking_a_card_filters_todays_table(self):
        body = self.html('/?status=late_present')
        table = body[body.index('id="today"'):]
        self.assertIn('Late', table)
        self.assertNotIn('Present', table.split('<tbody>')[1])
        self.assertIn('ټول ښودل', body)
        everyone = self.html('/?status=present_total').split('<tbody>')[1]
        self.assertIn('Present', everyone)
        self.assertIn('Late', everyone)
        self.assertNotIn('Absent', everyone)
        self.assertIn('هېڅوک نشته', self.html('/?status=incomplete'))

    def test_unknown_status_filter_is_ignored(self):
        for value in ('bogus', "'%3B--", '', 'future'):
            body = self.html('/?status=' + value)
            self.assertIn('Absent', body.split('<tbody>')[1])           # full table shown

    def test_dashboard_auto_refresh_marker_is_rendered(self):
        # regression: the old <script> sat outside {% block %} and never reached the page
        self.assertIn('data-autorefresh="60"', self.html('/'))
        self.assertIn('app.js', self.html('/'))

    def test_dashboard_shows_last_sync_failure_and_clock_drift_warning(self):
        self.assertIn('تر اوسه له دستګاه سره همغږي نه ده شوې', self.html('/'))
        self.device = FakeDevice([device_user('1', 'Present')], [], device_time=datetime(2026, 12, 5, 19, 50))
        self.post('/sync')
        body = self.html('/')
        self.assertIn('600 ثانیې', body)
        self.assertIn('notice error', body)

    def test_sync_detail_hidden_unless_elevated(self):
        self.device = FakeDevice(fail_on='connect')
        self.post('/sync')
        body = self.html('/')
        self.assertIn('ناکامه شوه.', body)
        self.assertNotIn('ConnectionError', body)
        self.elevate()
        self.assertIn('ConnectionError', self.html('/'))

    def test_no_shift_card_is_gone_from_the_dashboard(self):
        self.assertNotIn('شیفت نه لري', self.html('/'))


class NoPunchesTodayNoticeTests(AppEnv):
    def setUp(self):
        super().setUp()
        self.login()

    def test_notice_shows_with_no_punches_and_disappears_once_one_exists(self):
        self.seed()
        body = self.html('/')
        self.assertIn('تر اوسه نن د هېڅ کارکوونکي ثبت نه دی راغلی', body)
        self.add_punches('100', f'{SAT} 08:00:00')
        self.assertNotIn('تر اوسه نن د هېڅ کارکوونکي ثبت نه دی راغلی', self.html('/'))

    def test_no_notice_when_there_are_no_active_employees_at_all(self):
        self.assertNotIn('تر اوسه نن د هېڅ کارکوونکي ثبت نه دی راغلی', self.html('/'))

    def test_friday_dashboard_says_day_off_and_marks_nobody_absent(self):
        self.now = datetime(2026, 12, 4, 20, 0)
        body = self.html('/')
        self.assertIn('نن د اونۍ رخصتي ده', body)
        self.assertNotIn('badge absent', body)


class SyncRouteTests(AppEnv):
    def test_sync_button_success_and_failure_messages(self):
        self.login()
        self.device = FakeDevice([device_user('100', 'Ali')], [punch('100', datetime(2026, 12, 5, 8, 0))])
        response = self.post('/sync', follow_redirects=True)
        self.assertIn('نوي ثبتونه: 1', response.get_data(as_text=True))
        self.device = FakeDevice(fail_on='connect')
        body = self.post('/sync', follow_redirects=True).get_data(as_text=True)
        self.assertIn('ناکامه', body)
        self.assertNotIn('ConnectionError', body)            # raw exception text stays in the log
        self.assertIn('ناکامه', self.html('/'))


class ReportRouteTests(AppEnv):
    def setUp(self):
        super().setUp()
        self.login()
        self.seed()
        self.add_punches('100', f'{SAT} 08:00:00', f'{SAT} 16:00:00')

    def test_monthly_selection_survives_when_todays_day_does_not_exist_in_chosen_month(self):
        # regression: on Sunbula 31 choosing a 30-day month silently reset to the current month
        self.now = datetime.fromisoformat(calendar_af.to_gregorian(1405, 6, 31) + 'T20:00:00')
        body = self.html('/reports?mode=monthly&af_year=1405&af_month=7')
        self.assertIn('<option value="7" selected>', body)
        self.assertNotIn('سمه نه وه', body)

    def test_daily_day_31_in_a_30_day_month_is_clamped_not_reset(self):
        self.now = datetime(2026, 12, 7, 20, 0)
        body = self.html('/reports?mode=daily&af_year=1405&af_month=7&af_day=31')
        self.assertIn('30 میزان 1405', body)

    def test_garbage_parameters_never_crash(self):
        for query in ('mode=weird', 'af_year=abc', 'af_year=99999&af_month=1', 'af_month=0', 'af_month=13',
                      'af_year=-5', 'af_day=xx', 'employee_id=%27%3B--', 'mode=monthly&af_month=99',
                      'mode=monthly&employee_id=nobody'):
            self.html('/reports?' + query)

    def test_daily_report_lists_all_punch_times(self):
        body = self.html('/reports?mode=daily&af_year=1405&af_month=9&af_day=14')   # 5 Dec 2026
        self.assertIn('<span>08:00</span>', body)
        self.assertIn('<span>16:00</span>', body)

    def test_monthly_detail_lists_days_with_punch_times_and_links_to_edit(self):
        body = self.html('/reports?mode=monthly&af_year=1405&af_month=9&employee_id=100')
        self.assertIn('<span>08:00</span>', body)
        self.assertIn('user_id=100', body)

    # ---- monthly report per employee
    MONTH = '/reports?mode=monthly&af_year=1405&af_month=9'

    def test_monthly_summary_lists_every_employee_with_totals_and_links(self):
        body = self.html(self.MONTH)
        self.assertIn('Ali', body)
        self.assertIn('Zia', body)
        self.assertIn('totals-row', body)
        self.assertIn('/reports/monthly/sheets?af_year=1405&amp;af_month=9', body)
        self.assertIn('/reports/monthly.csv?af_year=1405&amp;af_month=9', body)

    def test_csv_has_bom_one_row_per_employee_and_correct_numbers(self):
        self.add_punches('100', '2026-12-02 08:00:00', '2026-12-02 16:00:00')
        response = self.client.get('/reports/monthly.csv?af_year=1405&af_month=9')
        self.assertEqual(response.status_code, 200)
        self.assertIn('text/csv', response.headers['Content-Type'])
        self.assertIn('attachment', response.headers['Content-Disposition'])
        text = response.get_data(as_text=True)
        self.assertTrue(text.startswith('\ufeff'))
        rows = list(csv.reader(io.StringIO(text.lstrip('\ufeff'))))
        self.assertEqual(len(rows), 3)                                  # header + Ali + Zia
        ali = next(r for r in rows if r[0] == 'Ali')
        self.assertEqual(ali[1], '100')
        self.assertEqual(ali[3], '12')                                  # working days 22 Nov .. 5 Dec, minus 2 Fridays
        self.assertEqual(ali[4], '2')                                   # 2 Dec and 5 Dec present
        self.assertEqual(ali[9], '10')                                  # absent
        self.assertEqual(ali[10], '2')                                  # two Fridays

    def test_csv_does_not_let_a_name_run_as_a_formula(self):
        with db.db_session(self.db_path) as c:
            c.execute("UPDATE employees SET name='=HYPERLINK(\"x\")' WHERE user_id='200'")
        text = self.client.get('/reports/monthly.csv?af_year=1405&af_month=9').get_data(as_text=True)
        self.assertNotIn('\n=HYPERLINK', text)
        self.assertIn("'=HYPERLINK", text)

    def test_csv_and_sheets_need_login_and_survive_garbage(self):
        anon = self.app.test_client()
        for url in ('/reports/monthly.csv', '/reports/monthly/sheets'):
            self.assertIn('/login', anon.get(url).headers['Location'])
        for url in ('/reports/monthly.csv?af_year=abc&af_month=99', '/reports/monthly/sheets?af_month=0&employee_id=%27',
                    '/reports/monthly/sheets?employee_id=nobody'):
            self.html(url)

    def test_sheets_have_one_page_per_employee_and_a_single_employee_filter(self):
        body = self.html('/reports/monthly/sheets?af_year=1405&af_month=9')
        self.assertEqual(body.count('class="panel sheet"'), 2)
        one = self.html('/reports/monthly/sheets?af_year=1405&af_month=9&employee_id=100')
        self.assertEqual(one.count('class="panel sheet"'), 1)
        self.assertIn('Ali', one)
        self.assertNotIn('Zia', one)

    # ---- whole-month grid
    GRID = '/reports/monthly/grid?af_year=1405&af_month=9'

    def test_grid_page_has_every_employee_every_day_and_print_and_download(self):
        body = self.html(self.GRID)
        self.assertIn('data-print', body)
        self.assertIn('/reports/monthly/grid.csv?af_year=1405&amp;af_month=9', body)
        header = body[body.index('<thead>'):body.index('</thead>')]
        self.assertEqual(header.count('<th class="'), 1 + 30 + 7)                    # name + 30 days + 7 totals
        self.assertIn('Ali', body)
        self.assertIn('Zia', body)
        self.assertIn('/reports/monthly/grid?af_year=1405&amp;af_month=9', self.html(self.MONTH))   # linked from the report

    def test_grid_cells_show_the_right_code_per_day(self):
        body = self.html(self.GRID)
        ali = body[body.index('Ali'):body.index('Zia')]
        self.assertEqual(ali.count('class="g present"'), 1)                  # 5 Dec (setUp: both punches)
        self.assertEqual(ali.count('class="g day_off"'), 2)                  # two Fridays
        self.assertIn('class="g absent"', ali)
        self.assertIn('class="g blank"', ali)                                # future days stay empty

    def test_grid_csv_has_bom_all_days_and_matching_totals(self):
        self.add_punches('100', '2026-12-02 08:00:00', '2026-12-02 16:00:00')
        response = self.client.get('/reports/monthly/grid.csv?af_year=1405&af_month=9')
        self.assertEqual(response.status_code, 200)
        self.assertIn('attachment', response.headers['Content-Disposition'])
        text = response.get_data(as_text=True)
        self.assertTrue(text.startswith('\ufeff'))
        rows = list(csv.reader(io.StringIO(text.lstrip('\ufeff'))))
        self.assertEqual(len(rows[0]), 3 + 30 + 7)                           # name, id, shift, 30 days, 7 totals
        ali = next(r for r in rows if r[:1] == ['Ali'])
        self.assertEqual(ali[3:33].count('ح'), 2)
        self.assertEqual(ali[3:33].count('ر'), 2)
        self.assertEqual(ali[33], '12')                                      # working days
        self.assertEqual(ali[34], '2')                                       # total present
        self.assertEqual(ali[3:33].count('غ'), int(ali[38]))                 # absent column == absent cells

    def test_grid_needs_login_and_survives_garbage_and_future_month(self):
        anon = self.app.test_client()
        for url in ('/reports/monthly/grid', '/reports/monthly/grid.csv'):
            self.assertIn('/login', anon.get(url).headers['Location'])
        for url in ('/reports/monthly/grid?af_year=abc&af_month=99', '/reports/monthly/grid.csv?af_month=0',
                    '/reports/monthly/grid?af_year=1406&af_month=1'):
            self.client.get(url).get_data()
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_future_month_prints_without_error_and_without_days(self):
        body = self.html('/reports/monthly/sheets?af_year=1406&af_month=1')
        self.assertNotIn('class="panel sheet"', body)

    def test_unknown_day_filter_on_attendance_is_ignored(self):
        self.html('/attendance?day=not-a-date&page=zzz')


class AttendanceRouteTests(AppEnv):
    def setUp(self):
        super().setUp()
        self.login()
        self.seed()
        self.add_punches('100', f'{SAT} 08:00:00', f'{SAT} 16:00:00')
        with self.conn() as c:
            self.pid = c.execute("SELECT id FROM attendance ORDER BY timestamp LIMIT 1").fetchone()[0]
        self.elevate()               # these tests exercise editing itself; the gate has its own test module

    def test_edit_page_shows_the_original_punch(self):
        # regression: the original device time was never visible after a correction
        self.post(f'/attendance/{self.pid}/edit', {'corrected_timestamp': f'{SAT}T08:30', 'reason': 'wrong clock'})
        page = self.html(f'/attendance/{self.pid}/edit')
        self.assertIn('08:00:00', page)
        self.assertIn('08:30:00', page)
        self.assertIn('wrong clock', page)
        listing = self.html('/attendance')
        self.assertIn('سم شوی', listing)

    def test_edit_validation_message_is_shown_and_nothing_saved(self):
        response = self.post(f'/attendance/{self.pid}/edit', {'corrected_timestamp': f'{SAT}T09:00', 'reason': ''})
        self.assertEqual(response.status_code, 200)
        self.assertIn('notice error', response.get_data(as_text=True))
        with self.conn() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM punch_corrections').fetchone()[0], 0)

    def test_void_then_restore_through_the_web_forms(self):
        self.post(f'/attendance/{self.pid}/void', {'reason': 'accidental tap'})
        self.assertNotIn('08:00:00', self.html('/attendance'))
        self.assertIn('08:00:00', self.html('/attendance?voided=1'))
        self.assertIn(f'/attendance/{self.pid}/restore', self.html(f'/attendance/{self.pid}/edit'))
        self.post(f'/attendance/{self.pid}/restore', {'reason': 'it was valid'})
        self.assertIn('08:00:00', self.html('/attendance'))

    def test_add_missing_punch_flow(self):
        self.assertEqual(self.post('/attendance/new', {'user_id': '200', 'timestamp': f'{SAT}T08:10', 'reason': ''}).status_code, 200)
        r = self.post('/attendance/new', {'user_id': '200', 'timestamp': f'{SAT}T08:10', 'reason': 'forgot to punch'})
        self.assertEqual(r.status_code, 302)
        self.assertIn('لاسي ثبت', self.html('/attendance?user_id=200'))

    def test_search_treats_percent_and_underscore_literally(self):
        body = self.html('/attendance?q=%25')
        self.assertNotIn('Ali', body)

    def test_unknown_punch_id_redirects_instead_of_crashing(self):
        self.assertEqual(self.client.get('/attendance/99999/edit').status_code, 302)
        self.assertEqual(self.post('/attendance/99999/void', {'reason': 'nothing'}).status_code, 302)

    def test_pagination(self):
        with db.db_session(self.db_path) as c:
            db.save_attendance(c, [punch('200', datetime(2026, 11, 1, 8, 0, 0) .replace(minute=m % 60, hour=m // 60))
                                   for m in range(0, 230)])
        page1 = self.html('/attendance')
        self.assertEqual(page1.count('<td><a class="text-link" href="/attendance/'), 100)
        self.assertIn('1 / 3', page1)
        self.assertEqual(self.html('/attendance?page=3').count('<td><a class="text-link" href="/attendance/'), 32)


class EmployeesShiftsHolidaysRouteTests(AppEnv):
    def setUp(self):
        super().setUp()
        self.login()
        self.seed(shift=False)

    def create_shift(self, **kw):
        data = {'name': 'Day', 'start_time': '08:00', 'end_time': '16:00', 'thursday_end_time': '13:15', 'grace_minutes': '10'}
        data.update(kw)
        return self.post('/shifts', data, follow_redirects=True).get_data(as_text=True)

    def test_shift_validation(self):
        self.assertIn('شپنی', self.create_shift(start_time='20:00', end_time='04:00', thursday_end_time='04:00'))
        self.assertIn('شپنی', self.create_shift(end_time='08:00'))
        self.assertIn('سم ولیکئ', self.create_shift(start_time='25:99'))
        self.assertIn('۲۴۰', self.create_shift(grace_minutes='999'))
        self.assertIn('نوم', self.create_shift(name='  '))
        with self.conn() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM shifts').fetchone()[0], 0)
        self.assertIn('شیفت جوړ شو', self.create_shift())

    def test_shift_can_be_edited_and_used_shift_cannot_be_deleted(self):
        self.create_shift()
        self.post('/shifts/1/update', {'name': 'Early', 'start_time': '07:00', 'end_time': '15:00',
                                       'thursday_end_time': '12:00', 'grace_minutes': '5'})
        with self.conn() as c:
            row = c.execute('SELECT * FROM shifts WHERE id=1').fetchone()
        self.assertEqual((row['name'], row['start_time'], row['grace_minutes']), ('Early', '07:00', 5))
        self.post('/employees', {'action': 'assign', 'user_id': '100', 'shift_id': '1'})
        self.assertIn('کارکوونکو ته ټاکل', self.post('/shifts/1/delete', follow_redirects=True).get_data(as_text=True))
        self.post('/employees', {'action': 'assign', 'user_id': '100', 'shift_id': ''})
        self.post('/shifts/1/delete')
        with self.conn() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM shifts').fetchone()[0], 0)

    def test_bad_form_input_never_causes_a_server_error(self):
        # regression: shift_id=abc and shift_id=999 used to return HTTP 500
        self.create_shift()
        for data in ({'user_id': '100', 'shift_id': 'abc'}, {'user_id': '100', 'shift_id': '999'},
                     {'user_id': 'nobody', 'shift_id': '1'}, {'action': 'assign_all', 'shift_id': 'x'},
                     {'action': 'set_active', 'user_id': 'nobody', 'active': '0'}, {}):
            self.assertEqual(self.post('/employees', data).status_code, 302, data)
        self.assertEqual(self.post('/shifts/999/update', {'name': 'x', 'start_time': '08:00', 'end_time': '16:00',
                                                          'thursday_end_time': '13:00', 'grace_minutes': '1'}).status_code, 302)
        self.assertEqual(self.post('/shifts/999/delete').status_code, 302)

    def test_assign_all_only_touches_active_employees_and_deactivate_works(self):
        self.create_shift()
        self.post('/employees', {'action': 'set_active', 'user_id': '200', 'active': '0'})
        self.post('/employees', {'action': 'assign_all', 'shift_id': '1'})
        with self.conn() as c:
            assigned = [r[0] for r in c.execute('SELECT user_id FROM employee_shifts')]
        self.assertEqual(assigned, ['100'])
        self.assertNotIn('Zia', self.html('/reports?mode=daily'))

    def test_holidays_can_be_added_updated_and_deleted(self):
        add = {'action': 'add', 'name': 'Independence', 'h_year': 1405, 'h_month': 6, 'h_day': 28}
        self.post('/holidays', add)
        self.post('/holidays', {**add, 'name': 'Independence Day'})              # same date -> rename, no crash
        with self.conn() as c:
            rows = c.execute('SELECT * FROM holidays').fetchall()
        self.assertEqual([r['name'] for r in rows], ['Independence Day'])
        self.assertIn('سمه نېټه', self.post('/holidays', {**add, 'h_month': 7, 'h_day': 31}, follow_redirects=True).get_data(as_text=True))
        self.post('/holidays', {'action': 'delete', 'date': rows[0]['date']})
        with self.conn() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM holidays').fetchone()[0], 0)


class DocumentRouteTests(AppEnv):
    def setUp(self):
        super().setUp()
        self.login()
        self.seed()

    def submit(self, data=None, file=(b'%PDF-1.4 x', 'letter.pdf')):
        jd = calendar_af.to_solar(SAT)
        form = {'user_id': '100', 'category': 'official_letter', 'document_number': '7',
                'start_year': jd.year, 'start_month': jd.month, 'start_day': jd.day,
                'end_year': jd.year, 'end_month': jd.month, 'end_day': jd.day, 'approve_now': '1'}
        form.update(data or {})
        if file is not None:
            form['document_file'] = (io.BytesIO(file[0]), file[1])
        return self.post('/documents', form, content_type='multipart/form-data', follow_redirects=True)

    def test_letter_makes_absent_employee_present_in_dashboard_and_reports(self):
        self.assertIn('badge absent', self.html('/reports?mode=daily&af_year=1405&af_month=9&af_day=14'))
        self.assertIn('سند ثبت شو', self.submit().get_data(as_text=True))
        daily = self.html('/reports?mode=daily&af_year=1405&af_month=9&af_day=14')
        self.assertIn('badge excused', daily)
        self.assertIn('رسمي مکتوب / استعلام', daily)
        monthly = self.html('/reports?mode=monthly&af_year=1405&af_month=9&employee_id=100')
        self.assertIn('badge excused', monthly)

    def test_document_can_be_reviewed_from_the_page(self):
        self.submit({'approve_now': ''})
        with self.conn() as c:
            doc_id = c.execute('SELECT id FROM attendance_documents').fetchone()[0]
        self.assertNotIn('badge excused', self.html('/reports?mode=daily&af_year=1405&af_month=9&af_day=14'))
        self.post(f'/documents/{doc_id}/decision', {'decision': 'approved'})
        self.assertIn('badge excused', self.html('/reports?mode=daily&af_year=1405&af_month=9&af_day=14'))

    def test_bad_uploads_show_a_message_not_an_error(self):
        for file in ((b'MZ', 'virus.exe'), (b'<html>', 'fake.pdf'), None):
            body = self.submit(file=file).get_data(as_text=True)
            self.assertIn('notice error', body)
        with self.conn() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM attendance_documents').fetchone()[0], 0)

    def test_file_download_requires_login_and_has_nosniff(self):
        self.submit()
        with self.conn() as c:
            doc_id = c.execute('SELECT id FROM attendance_documents').fetchone()[0]
        response = self.client.get(f'/documents/{doc_id}/file')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b'%PDF-1.4 x')
        self.assertEqual(response.headers['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(self.app.test_client().get(f'/documents/{doc_id}/file').status_code, 302)
        self.assertEqual(self.client.get('/documents/9999/file').status_code, 404)

    def test_oversized_request_is_refused_politely(self):
        big = (b'%PDF' + b'0' * (11 * 1024 * 1024), 'big.pdf')
        self.assertEqual(self.submit(file=big).status_code, 413)
