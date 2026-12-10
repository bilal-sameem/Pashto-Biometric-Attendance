import unittest
from datetime import date, datetime

from attendance_rules import analyze_day, classify_attendance, is_late_arrival, shift_bounds

D = '2026-12-05'                      # Saturday
AFTER = datetime(2026, 12, 5, 20, 0)  # shift is over
DURING = datetime(2026, 12, 5, 10, 0)


def status(punches, now=AFTER, day=D, **kw):
    args = dict(shift_start='08:00', shift_end='16:00', grace_minutes=10, work_date=day, now=now)
    args.update(kw)
    return analyze_day(punches, **args)


def at(t, day=D):
    return f'{day} {t}'


class ClassificationTests(unittest.TestCase):
    def test_present_with_both_halves(self):
        self.assertEqual(status([at('07:55:00'), at('16:02:00')])['status'], 'present')

    def test_four_punches_with_lunch_break_is_present(self):
        self.assertEqual(status([at('08:00:00'), at('12:01:00'), at('13:00:00'), at('16:00:00')])['status'], 'present')

    def test_late_present_after_grace(self):
        result = status([at('08:11:00'), at('16:00:00')])
        self.assertEqual(result['status'], 'late_present')
        self.assertTrue(result['late'])
        self.assertEqual(result['arrival'], 'late')

    def test_exactly_at_grace_limit_is_on_time(self):
        self.assertEqual(status([at('08:10:00'), at('16:00:00')])['status'], 'present')

    def test_only_first_half_is_ongoing_then_incomplete(self):
        self.assertEqual(status([at('08:00:00')], now=DURING)['status'], 'ongoing')
        self.assertEqual(status([at('08:00:00')], now=AFTER)['status'], 'incomplete')

    def test_only_second_half_is_incomplete_and_not_marked_late(self):
        result = status([at('14:00:00')])
        self.assertEqual(result['status'], 'incomplete')
        self.assertIsNone(result['arrival'])       # regression: used to be flagged "late arrival"

    def test_no_punch_waiting_then_absent(self):
        self.assertEqual(status([], now=DURING)['status'], 'waiting')
        self.assertEqual(status([], now=AFTER)['status'], 'absent')

    def test_absent_only_after_end_plus_grace(self):
        self.assertEqual(status([], now=datetime(2026, 12, 5, 16, 9))['status'], 'waiting')
        self.assertEqual(status([], now=datetime(2026, 12, 5, 16, 10))['status'], 'absent')

    def test_no_punch_of_the_day_is_ignored_early_or_late(self):
        # regression: punches earlier than start-2h or later than end+2h used to be dropped
        self.assertEqual(status([at('05:30:00'), at('19:30:00')])['status'], 'present')

    def test_double_tap_is_not_an_extra_half(self):
        self.assertEqual(status([at('08:00:05'), at('08:00:20')])['status'], 'incomplete')

    def test_midpoint_punch_belongs_to_first_half(self):
        self.assertEqual(status([at('08:00:00'), at('12:00:00')])['status'], 'incomplete')
        self.assertEqual(status([at('08:00:00'), at('12:00:01')])['status'], 'present')

    def test_punches_of_other_days_are_ignored(self):
        self.assertEqual(status(['2026-12-04 08:00:00', '2026-12-04 16:00:00'], now=AFTER)['status'], 'absent')

    def test_garbage_timestamps_are_skipped(self):
        self.assertEqual(status(['not a date', None, at('08:00:00'), at('16:00:00')])['status'], 'present')

    def test_first_and_last_punch_reported(self):
        result = status([at('16:00:00'), at('08:05:00'), at('12:30:00')])
        self.assertEqual(result['first_in'], datetime(2026, 12, 5, 8, 5))
        self.assertEqual(result['last_out'], datetime(2026, 12, 5, 16, 0))


class CalendarRuleTests(unittest.TestCase):
    def test_friday_is_day_off_even_with_punches(self):
        self.assertEqual(status([at('09:00:00', '2026-12-04')], day='2026-12-04')['status'], 'day_off')

    def test_holiday_is_day_off(self):
        self.assertEqual(status([], is_holiday=True)['status'], 'day_off')

    def test_thursday_uses_thursday_end_time(self):
        thursday = '2026-12-03'
        punches = [at('08:00:00', thursday), at('13:15:00', thursday)]
        result = analyze_day(punches, '08:00', '16:00', 10, thursday, datetime(2026, 12, 3, 18, 0), '13:15')
        self.assertEqual(result['status'], 'present')

    def test_thursday_absent_after_short_day_ends(self):
        thursday = '2026-12-03'
        result = analyze_day([], '08:00', '16:00', 10, thursday, datetime(2026, 12, 3, 13, 30), '13:15')
        self.assertEqual(result['status'], 'absent')

    def test_future_day_is_not_judged(self):
        self.assertEqual(status([], day='2026-12-07', now=AFTER)['status'], 'future')

    def test_no_shift(self):
        self.assertEqual(analyze_day([], None, None, 10, D, AFTER)['status'], 'no_shift')

    def test_overnight_shift_is_rejected_explicitly(self):
        with self.assertRaises(ValueError):
            analyze_day([], '20:00', '04:00', 10, D, AFTER)
        with self.assertRaises(ValueError):
            shift_bounds(date(2026, 12, 5), '08:00', '08:00')


class CompatibilityTests(unittest.TestCase):
    def test_classify_attendance_returns_status_string(self):
        self.assertEqual(classify_attendance([at('08:00:00'), at('16:00:00')], '08:00', '16:00', 10, D, AFTER), 'present')

    def test_is_late_arrival(self):
        self.assertTrue(is_late_arrival(at('08:11:00'), '08:00', 10))
        self.assertFalse(is_late_arrival(at('08:10:00'), '08:00', 10))
        self.assertFalse(is_late_arrival(None, '08:00', 10))


if __name__ == '__main__':
    unittest.main()
