import unittest
from datetime import datetime
from attendance_rules import classify_attendance, is_late_arrival


class AttendanceRuleTests(unittest.TestCase):
    def test_late_arrival_indicator_uses_grace_period(self):
        self.assertFalse(is_late_arrival('2026-12-05 08:10:00', '08:00', 10))
        self.assertTrue(is_late_arrival('2026-12-05 08:11:00', '08:00', 10))
        self.assertFalse(is_late_arrival(None, '08:00', 10))

    def test_no_punch_waits_until_shift_deadline(self):
        self.assertEqual(classify_attendance([], '08:00', '16:00', 15,
            '2026-12-05', datetime(2026, 12, 5, 15, 59)), 'waiting')
        self.assertEqual(classify_attendance([], '08:00', '16:00', 15,
            '2026-12-05', datetime(2026, 12, 5, 16, 16)), 'absent')

    def test_late_arrival_is_late_present_when_both_halves_exist(self):
        punches = ['2026-12-05 08:20:00', '2026-12-05 12:30:00']
        self.assertEqual(classify_attendance(punches, '08:00', '16:00', 15,
            '2026-12-05', datetime(2026, 12, 5, 16, 30)), 'late_present')

    def test_on_time_arrival(self):
        punches = ['2026-12-05 08:10:00', '2026-12-05 12:30:00']
        self.assertEqual(classify_attendance(punches, '08:00', '16:00', 15,
            '2026-12-05', datetime(2026, 12, 5, 16, 30)), 'present')

    def test_one_morning_punch_becomes_incomplete_after_shift(self):
        punches = ['2026-12-05 08:05:00']
        self.assertEqual(classify_attendance(punches, '08:00', '16:00', 15,
            '2026-12-05', datetime(2026, 12, 5, 10, 0)), 'ongoing')
        self.assertEqual(classify_attendance(punches, '08:00', '16:00', 15,
            '2026-12-05', datetime(2026, 12, 5, 16, 16)), 'incomplete')

    def test_thursday_uses_its_own_early_end_time(self):
        # 2026-12-03 is Thursday. With a 13:15 finish and 10-minute grace,
        # absence is not finalized before 13:25.
        self.assertEqual(classify_attendance([], '08:00', '16:00', 10,
            '2026-12-03', datetime(2026, 12, 3, 13, 24), thursday_end_time='13:15'), 'waiting')
        self.assertEqual(classify_attendance([], '08:00', '16:00', 10,
            '2026-12-03', datetime(2026, 12, 3, 13, 26), thursday_end_time='13:15'), 'absent')

    def test_normal_days_keep_the_normal_shift_end(self):
        # 2026-12-02 is Wednesday; the Thursday override must not apply.
        self.assertEqual(classify_attendance([], '08:00', '16:00', 10,
            '2026-12-02', datetime(2026, 12, 2, 13, 26), thursday_end_time='13:15'), 'waiting')

    def test_friday_is_weekly_day_off(self):
        self.assertEqual(classify_attendance([], '08:00', '16:00', 15,
            '2026-12-04', datetime(2026, 12, 4, 18, 0)), 'day_off')

    def test_unassigned_shift_is_not_automatically_absent(self):
        self.assertEqual(classify_attendance([], None, None, 15,
            '2026-12-05', datetime(2026, 12, 5, 18, 0)), 'no_shift')


if __name__ == '__main__':
    unittest.main(verbosity=2)
