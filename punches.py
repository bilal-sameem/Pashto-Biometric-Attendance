"""Editing attendance safely.

Every change is APPENDED (never an UPDATE of a device row) and needs a reason:
  edit_punch       - move a punch to a different time
  void_punch       - cancel a wrong punch (it stays visible, struck through, and can be restored)
  restore_punch    - undo a void
  add_manual_punch - add a punch the employee forgot / the device missed (marked as manual)
"""
from datetime import datetime, timedelta

MIN_YEAR = 2000
MAX_FUTURE = timedelta(minutes=5)
REASON_MIN, REASON_MAX = 3, 500


class PunchError(ValueError):
    """Message is meant to be shown to the user (Pashto)."""


def _reason(text):
    text = (text or '').strip()
    if len(text) < REASON_MIN:
        raise PunchError('د سمون دلیل ولیکئ.')
    if len(text) > REASON_MAX:
        raise PunchError('دلیل ډېر اوږد دی.')
    return text


def _stamp(moment):
    return moment.strftime('%Y-%m-%d %H:%M:%S')


def parse_timestamp(raw, now):
    """'2026-12-05T08:30' (datetime-local) or '2026-12-05 08:30:15' -> 'YYYY-MM-DD HH:MM:SS'."""
    try:
        moment = datetime.fromisoformat((raw or '').strip())
    except ValueError:
        raise PunchError('سمه نېټه او وخت ولیکئ.') from None
    if moment.tzinfo is not None:
        moment = moment.replace(tzinfo=None)
    if moment.year < MIN_YEAR:
        raise PunchError('نېټه ډېره پخوانۍ ده.')
    if moment > now + MAX_FUTURE:
        raise PunchError('راتلونکی وخت نشي ثبتېدای.')
    return _stamp(moment)


def get_punch(conn, punch_id):
    return conn.execute('''SELECT e.*, emp.name FROM effective_attendance e
                           LEFT JOIN employees emp ON emp.user_id = e.user_id
                           WHERE e.id = ?''', (punch_id,)).fetchone()


def _same_time_exists(conn, user_id, timestamp, ignore_id=None):
    return conn.execute('''SELECT 1 FROM effective_attendance
        WHERE user_id = ? AND effective_timestamp = ? AND voided = 0 AND id <> ?''',
        (user_id, timestamp, ignore_id or -1)).fetchone() is not None


def _append(conn, punch_id, timestamp, reason, edited_by, action, now):
    conn.execute('''INSERT INTO punch_corrections
        (attendance_id, corrected_timestamp, reason, edited_by, action, created_at)
        VALUES (?, ?, ?, ?, ?, ?)''',
        (punch_id, timestamp, reason, edited_by, action, _stamp(now)))


def _require(conn, punch_id):
    punch = get_punch(conn, punch_id)
    if punch is None:
        raise PunchError('د حاضري ثبت ونه موندل شو.')
    return punch


def edit_punch(conn, punch_id, raw_timestamp, reason, edited_by, now):
    punch = _require(conn, punch_id)
    if punch['voided']:
        raise PunchError('دا ثبت لغوه شوی دی؛ لومړی یې بېرته فعال کړئ.')
    reason = _reason(reason)
    new_ts = parse_timestamp(raw_timestamp, now)
    if new_ts == punch['effective_timestamp']:
        raise PunchError('وخت نه دی بدل شوی.')
    if _same_time_exists(conn, punch['user_id'], new_ts, punch_id):
        raise PunchError('د دې کارکوونکي لپاره په همدې وخت بل ثبت شته.')
    _append(conn, punch_id, new_ts, reason, edited_by, 'edit', now)


def void_punch(conn, punch_id, reason, edited_by, now):
    punch = _require(conn, punch_id)
    if punch['voided']:
        raise PunchError('دا ثبت مخکې لغوه شوی دی.')
    _append(conn, punch_id, punch['effective_timestamp'], _reason(reason), edited_by, 'void', now)


def restore_punch(conn, punch_id, reason, edited_by, now):
    punch = _require(conn, punch_id)
    if not punch['voided']:
        raise PunchError('دا ثبت لغوه شوی نه دی.')
    reason = _reason(reason)
    if _same_time_exists(conn, punch['user_id'], punch['effective_timestamp'], punch_id):
        raise PunchError('د دې کارکوونکي لپاره په همدې وخت بل ثبت شته.')
    _append(conn, punch_id, punch['effective_timestamp'], reason, edited_by, 'edit', now)


def add_manual_punch(conn, user_id, raw_timestamp, reason, added_by, now):
    user_id = (user_id or '').strip()
    if not conn.execute('SELECT 1 FROM employees WHERE user_id = ?', (user_id,)).fetchone():
        raise PunchError('کارکوونکی ونه موندل شو.')
    reason = _reason(reason)
    timestamp = parse_timestamp(raw_timestamp, now)
    if _same_time_exists(conn, user_id, timestamp):
        raise PunchError('د دې کارکوونکي لپاره په همدې وخت ثبت شته.')
    cursor = conn.execute('''INSERT INTO attendance
        (device_uid, user_id, timestamp, status, punch, source, added_by, add_reason)
        VALUES (-1, ?, ?, NULL, NULL, 'manual', ?, ?)''',
        (user_id, timestamp, added_by, reason))
    return cursor.lastrowid
