import io
from datetime import date, datetime

from werkzeug.datastructures import FileStorage

import calendar_af
import db
import documents
import punches
import reporting
from tests.helpers import TempEnv, SAT, EVENING, NOON

PDF = b'%PDF-1.4 test'


def upload(name='letter.pdf', data=PDF):
    return FileStorage(stream=io.BytesIO(data), filename=name)


def solar(prefix, iso):
    jd = calendar_af.to_solar(iso)
    return {f'{prefix}_year': jd.year, f'{prefix}_month': jd.month, f'{prefix}_day': jd.day}


def doc_form(user_id='100', start=SAT, end=SAT, category='official_letter', **extra):
    form = {'user_id': user_id, 'category': category, 'document_number': '55/1405', **solar('start', start),
            **solar('end', end), **extra}
    return form


class DocumentTests(TempEnv):
    def setUp(self):
        super().setUp()
        self.seed()

    def create(self, form=None, file=None, approve=True):
        with db.db_session(self.db_path) as c:
            return documents.create_document(c, form or doc_form(), upload() if file is None else file, 'admin', approve,
                                             upload_dir=self.upload_dir)

    def day(self, user_id='100', day=SAT, now=EVENING):
        with self.conn() as c:
            rows = reporting.day_report(c, date.fromisoformat(day), now, user_id)
        return rows[0]

    # ---- the business rule
    def test_approved_document_makes_absent_employee_present_by_document(self):
        self.assertEqual(self.day()['status'], 'absent')
        self.create()
        row = self.day()
        self.assertEqual(row['status'], 'excused')
        self.assertEqual(row['document']['category'], 'official_letter')
        self.assertEqual(row['document']['document_number'], '55/1405')

    def test_pending_and_rejected_documents_do_not_count(self):
        doc_id = self.create(approve=False)
        self.assertEqual(self.day()['status'], 'absent')
        with db.db_session(self.db_path) as c:
            documents.set_decision(c, doc_id, 'rejected', 'admin')
        self.assertEqual(self.day()['status'], 'absent')
        with db.db_session(self.db_path) as c:
            documents.set_decision(c, doc_id, 'approved', 'admin')
        self.assertEqual(self.day()['status'], 'excused')
        with db.db_session(self.db_path) as c:
            documents.set_decision(c, doc_id, 'pending', 'admin')
        self.assertEqual(self.day()['status'], 'absent')

    def test_document_excuses_waiting_ongoing_and_incomplete_too(self):
        self.create()
        self.assertEqual(self.day(now=NOON)['status'], 'excused')                    # nothing yet, shift running
        self.add_punches('100', f'{SAT} 08:00:00')
        self.assertEqual(self.day(now=NOON)['status'], 'excused')                    # ongoing
        self.assertEqual(self.day()['status'], 'excused')                            # would be incomplete

    def test_real_complete_punches_are_not_overridden(self):
        self.add_punches('100', f'{SAT} 08:30:00', f'{SAT} 16:00:00')
        self.create()
        row = self.day()
        self.assertEqual(row['status'], 'late_present')       # punches are the stronger evidence
        self.assertIsNone(row['document'])

    def test_date_range_boundaries_and_other_employees(self):
        self.create(doc_form(start='2026-12-02', end=SAT))
        self.assertEqual(self.day(day='2026-12-01')['status'], 'absent')
        self.assertEqual(self.day(day='2026-12-02')['status'], 'excused')
        self.assertEqual(self.day(day=SAT)['status'], 'excused')
        self.assertEqual(self.day(day='2026-12-06', now=datetime(2026, 12, 6, 20))['status'], 'absent')
        self.assertEqual(self.day(user_id='200')['status'], 'absent')                # not his document

    def test_document_does_not_turn_friday_into_a_working_day(self):
        self.create(doc_form(start='2026-12-03', end='2026-12-05'))
        self.assertEqual(self.day(day='2026-12-04')['status'], 'day_off')

    def test_document_spanning_days_counts_in_monthly_summary(self):
        self.create(doc_form(start='2026-12-01', end='2026-12-03'))                  # Tue, Wed, Thu
        with self.conn() as c:
            report = reporting.month_report(c, 1405, 9, EVENING, '100')
        summary = report[0]['summary']
        self.assertEqual(summary['excused'], 3)
        self.assertEqual(summary['present_total'], 3)

    # ---- validation
    def assert_rejected(self, form=None, file=None):
        with self.assertRaises(documents.DocumentError):
            self.create(form, file)
        with self.conn() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM attendance_documents').fetchone()[0], 0)
        self.assertEqual(list(self.upload_dir.glob('*')) if self.upload_dir.exists() else [], [])

    def test_end_before_start_is_rejected(self):
        self.assert_rejected(doc_form(start=SAT, end='2026-12-01'))

    def test_impossible_solar_date_is_rejected(self):
        form = doc_form()
        form['start_month'], form['start_day'] = 7, 31          # Mizan has 30 days
        self.assert_rejected(form)

    def test_range_longer_than_a_year_is_rejected(self):
        self.assert_rejected(doc_form(start='2026-01-01', end='2027-12-31'))

    def test_unknown_employee_and_category_are_rejected(self):
        self.assert_rejected(doc_form(user_id='999'))
        self.assert_rejected(doc_form(category='vacation'))

    def test_only_real_pdf_jpg_png_files_are_accepted(self):
        self.assert_rejected(file=upload('virus.exe', b'MZ'))
        self.assert_rejected(file=upload('fake.pdf', b'<html>not a pdf</html>'))     # right name, wrong content
        self.assert_rejected(file=upload('empty.pdf', b''))
        self.assert_rejected(file=FileStorage(stream=io.BytesIO(PDF), filename=''))

    def test_oversized_file_is_rejected(self):
        self.assert_rejected(file=upload('big.pdf', PDF + b'0' * (10 * 1024 * 1024)))

    def test_valid_image_signatures_are_accepted_and_stored_under_random_names(self):
        self.create(file=upload('scan.PNG', b'\x89PNG\r\n\x1a\n' + b'0' * 20))
        self.create(file=upload('photo.jpeg', b'\xff\xd8\xff\xe0' + b'0' * 20))
        stored = sorted(p.name for p in self.upload_dir.glob('*'))
        self.assertEqual(len(stored), 2)
        self.assertTrue(all(len(n) > 30 and 'scan' not in n and 'photo' not in n for n in stored))

    def test_path_in_uploaded_filename_is_not_kept(self):
        self.create(file=upload('..\\..\\evil\\letter.pdf'))
        with self.conn() as c:
            self.assertEqual(c.execute('SELECT file_name FROM attendance_documents').fetchone()[0], 'letter.pdf')

    def test_unknown_decision_is_rejected(self):
        doc_id = self.create()
        with db.db_session(self.db_path) as c:
            with self.assertRaises(documents.DocumentError):
                documents.set_decision(c, doc_id, 'maybe', 'admin')
            with self.assertRaises(documents.DocumentError):
                documents.set_decision(c, 9999, 'approved', 'admin')


class ReportingTests(TempEnv):
    def setUp(self):
        super().setUp()
        self.seed([('1', 'Present'), ('2', 'Late'), ('3', 'Incomplete'), ('4', 'Absent'), ('5', 'Letter')])
        self.add_punches('1', f'{SAT} 07:58:00', f'{SAT} 16:01:00')
        self.add_punches('2', f'{SAT} 08:40:00', f'{SAT} 16:00:00')
        self.add_punches('3', f'{SAT} 08:00:00')
        with db.db_session(self.db_path) as c:
            documents.create_document(c, doc_form('5'), upload(), 'admin', True, upload_dir=self.upload_dir)

    def rows(self, day=SAT, now=EVENING):
        with self.conn() as c:
            return reporting.day_report(c, date.fromisoformat(day), now)

    def test_each_employee_gets_exactly_one_status(self):
        got = {r['employee']['name']: r['status'] for r in self.rows()}
        self.assertEqual(got, {'Present': 'present', 'Late': 'late_present', 'Incomplete': 'incomplete',
                               'Absent': 'absent', 'Letter': 'excused'})

    def test_dashboard_counts_add_up_to_the_total(self):
        counts = reporting.dashboard_counts(self.rows())
        self.assertEqual((counts['total'], counts['present'], counts['late_present'], counts['excused'],
                          counts['incomplete'], counts['absent']), (5, 1, 1, 1, 1, 1))
        self.assertEqual(counts['present_total'], 3)
        exclusive = ('present', 'late_present', 'excused', 'incomplete', 'absent', 'ongoing', 'waiting',
                     'no_shift', 'day_off', 'future')
        self.assertEqual(sum(counts[k] for k in exclusive), counts['total'])

    def test_counts_add_up_in_every_situation(self):
        for day, now in ((SAT, NOON), (SAT, EVENING), ('2026-12-04', EVENING), ('2026-12-07', EVENING)):
            counts = reporting.dashboard_counts(self.rows(day, now))
            exclusive = ('present', 'late_present', 'excused', 'incomplete', 'absent', 'ongoing', 'waiting',
                         'no_shift', 'day_off', 'future')
            self.assertEqual(sum(counts[k] for k in exclusive), counts['total'], (day, now))

    def test_midday_unfinished_people_are_pending_not_absent(self):
        counts = reporting.dashboard_counts(self.rows(now=NOON))
        self.assertEqual(counts['absent'], 0)
        self.assertEqual(counts['pending'], counts['waiting'] + counts['ongoing'])
        self.assertGreater(counts['pending'], 0)

    def test_friday_everybody_is_day_off(self):
        counts = reporting.dashboard_counts(self.rows('2026-12-04'))
        self.assertEqual((counts['day_off'], counts['absent']), (5, 0))

    def test_public_holiday_counts_as_day_off_not_absent(self):
        with db.db_session(self.db_path) as c:
            c.execute("INSERT INTO holidays(date, name) VALUES (?, 'Test holiday')", (SAT,))
        rows = self.rows()
        self.assertTrue(all(r['status'] == 'day_off' and r['holiday'] == 'Test holiday' for r in rows))

    def test_inactive_employees_are_left_out(self):
        with db.db_session(self.db_path) as c:
            c.execute("UPDATE employees SET active = 0 WHERE user_id = '4'")
        self.assertEqual(reporting.dashboard_counts(self.rows())['total'], 4)

    def test_employee_without_shift_is_no_shift_not_absent(self):
        with db.db_session(self.db_path) as c:
            c.execute("DELETE FROM employee_shifts WHERE user_id = '4'")
        counts = reporting.dashboard_counts(self.rows())
        self.assertEqual((counts['no_shift'], counts['absent']), (1, 0))

    def test_broken_shift_definition_does_not_break_the_report(self):
        with db.db_session(self.db_path) as c:
            c.execute("UPDATE shifts SET start_time='20:00', end_time='04:00'")
        self.assertTrue(all(r['status'] == 'no_shift' for r in self.rows()))

    def test_voided_punch_is_not_counted_and_added_punch_is(self):
        with db.db_session(self.db_path) as c:
            third = c.execute("SELECT id FROM attendance WHERE user_id='3'").fetchone()[0]
            punches.void_punch(c, third, 'wrong person', 'admin', EVENING)
            punches.add_manual_punch(c, '4', f'{SAT}T08:00', 'forgot', 'admin', EVENING)
            punches.add_manual_punch(c, '4', f'{SAT}T16:00', 'forgot', 'admin', EVENING)
        got = {r['employee']['name']: r['status'] for r in self.rows()}
        self.assertEqual(got['Incomplete'], 'absent')
        self.assertEqual(got['Absent'], 'present')

    def test_corrected_time_changes_lateness(self):
        with db.db_session(self.db_path) as c:
            late = c.execute("SELECT id FROM attendance WHERE user_id='2' ORDER BY timestamp").fetchone()[0]
            punches.edit_punch(c, late, f'{SAT}T08:05', 'device was slow', 'admin', EVENING)
        self.assertEqual({r['employee']['name']: r['status'] for r in self.rows()}['Late'], 'present')

    # ---- month report
    def month(self, now=EVENING, user_id=None):
        with self.conn() as c:
            return reporting.month_report(c, 1405, 9, now, user_id)     # 1405/09 = 22 Nov .. 21 Dec 2026

    def test_future_days_are_never_counted(self):
        report = {r['employee']['name']: r for r in self.month()}
        days = report['Present']['days']
        self.assertEqual(days[-1]['date'], SAT)
        self.assertEqual(len(days), 14)                                 # 22 Nov .. 5 Dec
        self.assertEqual(report['Present']['summary']['working_days'], 12)   # minus two Fridays

    def test_monthly_matches_daily_for_the_same_day(self):
        monthly = {r['employee']['name']: r['days'][-1]['status'] for r in self.month()}
        daily = {r['employee']['name']: r['status'] for r in self.rows()}
        self.assertEqual(monthly, daily)

    def test_today_in_progress_is_pending_and_excluded_from_working_days(self):
        report = {r['employee']['name']: r for r in self.month(now=NOON)}
        self.assertEqual(report['Absent']['days'][-1]['status'], 'waiting')
        self.assertEqual(report['Absent']['summary']['pending'], 1)
        self.assertEqual(report['Absent']['summary']['absent'], 11)     # 12 earlier working days... minus none
        self.assertEqual(report['Absent']['summary']['working_days'], 11)

    def test_summary_parts_add_up(self):
        for r in self.month():
            s = r['summary']
            self.assertEqual(s['working_days'], s['present'] + s['late_present'] + s['excused'] + s['incomplete'] + s['absent'])

    def test_month_in_the_future_is_empty_and_invalid_month_raises(self):
        with self.conn() as c:
            self.assertEqual(reporting.month_report(c, 1406, 1, EVENING), [])
            with self.assertRaises(ValueError):
                reporting.month_report(c, 1405, 13, EVENING)

    def test_single_employee_report_includes_inactive_employee(self):
        with db.db_session(self.db_path) as c:
            c.execute("UPDATE employees SET active = 0 WHERE user_id = '4'")
        self.assertEqual(len(self.month(user_id='4')), 1)
        self.assertEqual(len(self.month()), 4)


class MonthTotalsTests(TempEnv):
    def test_percent_and_totals(self):
        self.seed()
        self.add_punches('100', '2026-12-02 08:00:00', '2026-12-02 16:00:00')       # one present day
        with self.conn() as c:
            report = reporting.month_report(c, 1405, 9, EVENING)
        ali = next(r for r in report if r['employee']['name'] == 'Ali')['summary']
        self.assertEqual(ali['present_total'], 1)
        self.assertEqual(ali['percent'], round(100 * 1 / ali['working_days']))
        totals = reporting.month_totals(report)
        for key in ('working_days', 'present_total', 'absent', 'day_off'):
            self.assertEqual(totals[key], sum(r['summary'][key] for r in report))
        self.assertEqual(totals['present_total'] + totals['incomplete'] + totals['absent'], totals['working_days'])

    def test_no_working_days_gives_no_percent_and_no_shift_adds_nothing(self):
        self.seed(shift=False)
        with self.conn() as c:
            report = reporting.month_report(c, 1405, 9, EVENING)
        self.assertIsNone(report[0]['summary']['percent'])
        totals = reporting.month_totals(report)
        self.assertEqual((totals['working_days'], totals['percent']), (0, None))
