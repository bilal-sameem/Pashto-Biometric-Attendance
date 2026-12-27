"""Daily / monthly / dashboard numbers. One place, one set of rules.

All data for a period is loaded with a handful of queries (not one query per employee/day),
then every (employee, day) is evaluated in memory by `evaluate_day`.

Statuses are mutually exclusive, so the dashboard categories always add up to the number
of active employees.
"""
from datetime import date, timedelta

import attendance_rules
import calendar_af
import config

# A day with one of these statuses becomes 'excused' when an APPROVED document covers it.
EXCUSABLE = ('waiting', 'ongoing', 'incomplete', 'absent')

# Sort order on the dashboard / daily report: problems first.
STATUS_ORDER = {'absent': 0, 'incomplete': 1, 'late_present': 2, 'ongoing': 3, 'waiting': 4,
                'excused': 5, 'present': 6, 'no_shift': 7, 'day_off': 8, 'future': 9}

DOC_CATEGORIES = {
    'sick_leave': 'ناروغۍ رخصتي',
    'official_letter': 'رسمي مکتوب / استعلام',
    'official_duty': 'د رسمي دندې اجرا',
}


# --------------------------------------------------------------------------- loading
def load_employees(conn, user_id=None, include_inactive=False):
    sql = '''SELECT e.user_id, e.name, e.active,
                    s.id AS shift_id, s.name AS shift_name, s.start_time, s.end_time,
                    s.thursday_end_time, COALESCE(s.grace_minutes, 10) AS grace_minutes
             FROM employees e
             LEFT JOIN employee_shifts es ON es.user_id = e.user_id
             LEFT JOIN shifts s ON s.id = es.shift_id'''
    where, params = [], []
    if not include_inactive:
        where.append('e.active = 1')
    if user_id is not None:
        where.append('e.user_id = ?')
        params.append(str(user_id))
    if where:
        sql += ' WHERE ' + ' AND '.join(where)
    sql += ' ORDER BY e.name COLLATE NOCASE, e.user_id'
    return [dict(row) for row in conn.execute(sql, params)]


def load_punches(conn, start_iso, end_iso, user_id=None):
    """{(user_id, 'YYYY-MM-DD'): [punch dicts sorted by time]} excluding voided punches."""
    sql = '''SELECT id, user_id, effective_timestamp AS timestamp, source
             FROM effective_attendance
             WHERE voided = 0 AND substr(effective_timestamp, 1, 10) BETWEEN ? AND ?'''
    params = [start_iso, end_iso]
    if user_id is not None:
        sql += ' AND user_id = ?'
        params.append(str(user_id))
    sql += ' ORDER BY effective_timestamp'
    grouped = {}
    for row in conn.execute(sql, params):
        grouped.setdefault((row['user_id'], row['timestamp'][:10]), []).append(dict(row))
    return grouped


def load_documents(conn, start_iso, end_iso, user_id=None):
    """{user_id: [approved documents overlapping the period]}"""
    sql = '''SELECT id, user_id, category, document_number, start_date, end_date
             FROM attendance_documents
             WHERE status = 'approved' AND start_date <= ? AND end_date >= ?'''
    params = [end_iso, start_iso]
    if user_id is not None:
        sql += ' AND user_id = ?'
        params.append(str(user_id))
    grouped = {}
    for row in conn.execute(sql + ' ORDER BY id', params):
        grouped.setdefault(row['user_id'], []).append(dict(row))
    return grouped


def load_holidays(conn, start_iso, end_iso):
    return {row['date']: row['name'] for row in conn.execute(
        'SELECT date, name FROM holidays WHERE date BETWEEN ? AND ?', (start_iso, end_iso))}

# now here comes the evaluation and intresting part 
# --------------------------------------------------------------------------- evaluation
def document_for_day(documents, day_iso):
    for doc in documents or ():
        if doc['start_date'] <= day_iso <= doc['end_date']:
            return doc
    return None


def evaluate_day(emp, day, punch_rows, documents, holiday_name, now):
    """Full result for one employee on one date (a `datetime.date`)."""
    day_iso = day.isoformat()
    stamps = [p['timestamp'] for p in punch_rows]
    try:
        result = attendance_rules.analyze_day(
            stamps, emp.get('start_time'), emp.get('end_time'), emp.get('grace_minutes'),
            day_iso, now, emp.get('thursday_end_time'),
            weekly_off=config.WEEKLY_OFF_DAYS, is_holiday=holiday_name is not None)
    except ValueError:  # an impossible shift definition must not break the whole report
        result = {'status': 'no_shift', 'late': False, 'arrival': None, 'first_in': None, 'last_out': None}

    # An approved document excuses a day that would otherwise look like a problem.
    # Real punches that already make the day complete (present/late) are left as they are.
    doc = document_for_day(documents, day_iso)
    if doc and result['status'] in EXCUSABLE:
        result['status'] = 'excused'
    else:
        doc = None
    result.update(
        date=day_iso,
        weekday=calendar_af.weekday_name(day),
        punches=[stamp[11:19] for stamp in stamps],
        punch_rows=punch_rows,
        first_time=result['first_in'].strftime('%H:%M:%S') if result['first_in'] else None,
        last_time=result['last_out'].strftime('%H:%M:%S') if result['last_out'] else None,
        document=doc,
        holiday=holiday_name,
    )
    return result


def day_report(conn, day, now, user_id=None):
    """One row per active employee for `day` (a `datetime.date`)."""
    day_iso = day.isoformat()
    punches = load_punches(conn, day_iso, day_iso, user_id)
    docs = load_documents(conn, day_iso, day_iso, user_id)
    holiday = load_holidays(conn, day_iso, day_iso).get(day_iso)
    rows = []
    for emp in load_employees(conn, user_id):
        rows.append({'employee': emp, **evaluate_day(
            emp, day, punches.get((emp['user_id'], day_iso), []),
            docs.get(emp['user_id']), holiday, now)})
    rows.sort(key=lambda r: (STATUS_ORDER.get(r['status'], 99),
                             r['employee']['name'] or '', r['employee']['user_id']))
    return rows


def dashboard_counts(rows):
    """Exclusive categories. `total == sum(of the exclusive keys)` always holds."""
    counts = {key: 0 for key in STATUS_ORDER}
    for row in rows:
        counts[row['status']] += 1
    counts['total'] = len(rows)
    counts['pending'] = counts['waiting'] + counts['ongoing']
    # Derived (overlapping) figure shown on its own card.
    counts['present_total'] = counts['present'] + counts['late_present'] + counts['excused']
    return counts


def summarize(days):
    """Counts for a list of evaluated days of ONE employee."""
    summary = {key: 0 for key in ('present', 'late_present', 'excused', 'incomplete',
                                  'absent', 'pending', 'day_off')}
    for day in days:
        status = day['status']
        if status in ('waiting', 'ongoing'):
            summary['pending'] += 1
        elif status in summary:
            summary[status] += 1
    summary['working_days'] = (summary['present'] + summary['late_present'] + summary['excused']
                               + summary['incomplete'] + summary['absent'])
    summary['present_total'] = summary['present'] + summary['late_present'] + summary['excused']
    # Share of counted working days on which the person was present (None when nothing is counted yet).
    summary['percent'] = (round(100 * summary['present_total'] / summary['working_days'])
                          if summary['working_days'] else None)
    return summary


SUMMARY_KEYS = ('working_days', 'present_total', 'present', 'late_present', 'excused',
                'incomplete', 'absent', 'pending', 'day_off')


def month_totals(report):
    """Column totals of a month report (employees without a shift add nothing)."""
    totals = {key: 0 for key in SUMMARY_KEYS}
    for row in report:
        if row['employee'].get('shift_id'):
            for key in SUMMARY_KEYS:
                totals[key] += row['summary'][key]
    totals['percent'] = (round(100 * totals['present_total'] / totals['working_days'])
                         if totals['working_days'] else None)
    return totals


def month_report(conn, year, month, now, user_id=None):
    """[{'employee', 'days', 'summary'}] for every active employee (or one `user_id`).

    Days after today are not included, so future days are never counted as absent.
    """
    first_iso, next_iso = calendar_af.month_range(year, month)
    first = date.fromisoformat(first_iso)
    last = min(date.fromisoformat(next_iso) - timedelta(days=1), now.date())
    if last < first:
        return []
    last_iso = last.isoformat()
    punches = load_punches(conn, first_iso, last_iso, user_id)
    docs = load_documents(conn, first_iso, last_iso, user_id)
    holidays = load_holidays(conn, first_iso, last_iso)
    employees = load_employees(conn, user_id, include_inactive=user_id is not None)
    report = []
    for emp in employees:
        days = []
        day = first
        while day <= last:
            key = day.isoformat()
            days.append(evaluate_day(emp, day, punches.get((emp['user_id'], key), []),
                                     docs.get(emp['user_id']), holidays.get(key), now))
            day += timedelta(days=1)
        report.append({'employee': emp, 'days': days, 'summary': summarize(days)})
    return report


# --------------------------------------------------------------------------- whole-month grid
# One short letter per day, so a whole month fits on one printed page.
STATUS_CODES = {'present': 'ح', 'late_present': 'ن', 'excused': 'م', 'incomplete': 'ی', 'absent': 'غ',
                'day_off': 'ر', 'waiting': '…', 'ongoing': '…', 'no_shift': '—'}
CODE_LEGEND = [('ح', 'present'), ('ن', 'late_present'), ('م', 'excused'), ('ی', 'incomplete'),
               ('غ', 'absent'), ('ر', 'day_off'), ('…', 'waiting')]


def month_grid(report, year, month):
    """Every employee x every day of the Solar Hijri month, from a `month_report`.

    Days after today (not in the report) are empty cells (None).
    -> {'days': [{'date', 'number', 'weekday', 'off'}], 'rows': [{'employee', 'cells', 'summary'}]}
    """
    first_iso, next_iso = calendar_af.month_range(year, month)
    first, nxt = date.fromisoformat(first_iso), date.fromisoformat(next_iso)
    days, day = [], first
    while day < nxt:
        days.append({'date': day.isoformat(), 'number': calendar_af.to_solar(day).day,
                     'weekday': calendar_af.weekday_name(day), 'off': day.weekday() in config.WEEKLY_OFF_DAYS})
        day += timedelta(days=1)
    rows = []
    for item in report:
        by_date = {d['date']: d for d in item['days']}
        cells = []
        for d in days:
            ev = by_date.get(d['date'])
            cells.append(None if ev is None else {'status': ev['status'], 'code': STATUS_CODES[ev['status']],
                                                  'document': ev.get('document')})
        rows.append({'employee': item['employee'], 'cells': cells, 'summary': item['summary']})
    return {'days': days, 'rows': rows}
