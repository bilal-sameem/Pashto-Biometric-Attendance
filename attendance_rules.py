"""Shift-based classification of ONE employee on ONE day. No Flask, no database.

Rules (documented in README):
- The shift runs start..end on the same calendar day (overnight shifts are not supported).
  On Thursday `thursday_end_time` replaces the end time.
- Punches are split at the midpoint of the shift: a punch at or before the midpoint belongs
  to the first half, a later punch to the second half. No punch of the day is ignored.
- Both halves have a punch  -> present (late_present if the first punch is after start+grace).
- Only first half           -> ongoing while the shift runs, incomplete after end+grace.
- Only second half          -> incomplete.
- No punch                  -> waiting until end+grace, then absent.
- Weekly off days and public holidays -> day_off. No shift assigned -> no_shift.
- A day after today -> future.
"""
from datetime import date, datetime, timedelta

import config

STATUSES = ('present', 'late_present', 'ongoing', 'incomplete', 'waiting',
            'absent', 'no_shift', 'day_off', 'future')


def _hhmm(value):
    hour, minute = str(value)[:5].split(':')
    hour, minute = int(hour), int(minute)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f'invalid time {value!r}')
    return hour, minute


def shift_bounds(day, start_time, end_time, thursday_end_time=None):
    """Return (start, end) datetimes for `day`. Raises ValueError if end <= start."""
    end_value = thursday_end_time if (day.weekday() == 3 and thursday_end_time) else end_time
    sh, sm = _hhmm(start_time)
    eh, em = _hhmm(end_value)
    start = datetime(day.year, day.month, day.day, sh, sm)
    end = datetime(day.year, day.month, day.day, eh, em)
    if end <= start:
        raise ValueError('shift must end after it starts (overnight shifts are not supported)')
    return start, end


def _result(status, late=False, first=None, last=None, arrival=None):
    return {'status': status, 'late': late, 'arrival': arrival, 'first_in': first, 'last_out': last}


def analyze_day(punch_timestamps, shift_start=None, shift_end=None, grace_minutes=10,
                work_date=None, now=None, thursday_end_time=None,
                weekly_off=None, is_holiday=False):
    """Classify one day. Returns {'status', 'late', 'first_in', 'last_out'}."""
    weekly_off = config.WEEKLY_OFF_DAYS if weekly_off is None else weekly_off
    now = now or datetime.now()
    if not shift_start or not shift_end:
        return _result('no_shift')
    day = date.fromisoformat(str(work_date)[:10]) if work_date else now.date()
    if is_holiday or day.weekday() in weekly_off:
        return _result('day_off')
    if day > now.date():
        return _result('future')

    start, end = shift_bounds(day, shift_start, shift_end, thursday_end_time)
    grace = timedelta(minutes=max(0, int(grace_minutes or 0)))
    midpoint = start + (end - start) / 2
    deadline = end + grace

    punches = []
    for value in punch_timestamps:
        try:
            moment = datetime.fromisoformat(str(value))
        except (TypeError, ValueError):
            continue
        if moment.date() == day:
            punches.append(moment)
    punches.sort()
    first, last = (punches[0], punches[-1]) if punches else (None, None)

    first_half = [p for p in punches if p <= midpoint]
    second_half = [p for p in punches if p > midpoint]
    late = bool(first_half) and first_half[0] > start + grace
    arrival = None if not first_half else ('late' if late else 'on_time')

    if first_half and second_half:
        return _result('late_present' if late else 'present', late, first, last, arrival)
    if first_half:
        return _result('incomplete' if now >= deadline else 'ongoing', late, first, last, arrival)
    if second_half:
        return _result('incomplete', False, first, last)
    return _result('absent' if now >= deadline else 'waiting')


def classify_attendance(punch_timestamps, shift_start=None, shift_end=None, grace_minutes=10,
                        work_date=None, now=None, thursday_end_time=None):
    """Status string only (kept for the original function signature)."""
    return analyze_day(punch_timestamps, shift_start, shift_end, grace_minutes,
                       work_date, now, thursday_end_time)['status']


def is_late_arrival(first_punch, shift_start, grace_minutes=10):
    """True if `first_punch` is later than shift start + grace on its own day."""
    if not first_punch or not shift_start:
        return False
    try:
        punch = datetime.fromisoformat(str(first_punch))
        hour, minute = _hhmm(shift_start)
    except (TypeError, ValueError):
        return False
    start = punch.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return punch > start + timedelta(minutes=max(0, int(grace_minutes or 0)))
