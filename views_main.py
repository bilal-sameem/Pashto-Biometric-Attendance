"""Dashboard, employees, shifts, reports, holidays and device synchronisation."""
import csv
import io
from datetime import date

from flask import Response, current_app, flash, redirect, render_template, request, session, url_for

import calendar_af
import clock
import config
import reporting
import sync
from web_utils import database, login_required

MAX_SHIFT_GRACE = 240


def _int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _valid_time(value):
    try:
        hour, minute = (int(part) for part in str(value).split(':')[:2])
        return f'{hour:02d}:{minute:02d}' if 0 <= hour <= 23 and 0 <= minute <= 59 else None
    except (TypeError, ValueError):
        return None


# Dashboard cards that can be clicked to filter today's table: key -> statuses shown.
DASHBOARD_FILTERS = {
    'present_total': ('present', 'late_present', 'excused'), 'present': ('present',),
    'late_present': ('late_present',), 'excused': ('excused',), 'incomplete': ('incomplete',),
    'absent': ('absent',), 'pending': ('waiting', 'ongoing'), 'no_shift': ('no_shift',),
    'day_off': ('day_off',),
}
# Cards that also list the people inside the card itself.
DASHBOARD_NAME_CARDS = ('late_present', 'incomplete')
NAMES_ON_CARD = 6


def register(app):
    # ------------------------------------------------------------------ dashboard
    @app.route('/')
    @login_required
    def dashboard():
        now = clock.now()
        with database() as conn:
            rows = reporting.day_report(conn, now.date(), now)
            last = sync.last_sync(conn)
            holiday = reporting.load_holidays(conn, now.date().isoformat(), now.date().isoformat())
        counts = reporting.dashboard_counts(rows)
        names = {key: [r['employee']['name'] or 'بې نومه' for r in rows if r['status'] in DASHBOARD_FILTERS[key]]
                 for key in DASHBOARD_NAME_CARDS}
        chosen = request.args.get('status', '')
        if chosen in DASHBOARD_FILTERS:
            shown = [r for r in rows if r['status'] in DASHBOARD_FILTERS[chosen]]
        else:
            chosen, shown = '', rows
        drift_warning = bool(last and last['ok'] and last['drift_seconds'] is not None
                             and abs(last['drift_seconds']) > config.CLOCK_DRIFT_WARN_SECONDS)
        no_punches_today = bool(rows) and not any(r['punches'] for r in rows)
        return render_template('dashboard.html', rows=shown, counts=counts, now=now, chosen=chosen,
                               names=names, names_limit=NAMES_ON_CARD,
                               last_sync=last, drift_warning=drift_warning,
                               no_punches_today=no_punches_today,
                               holiday_name=next(iter(holiday.values()), None),
                               weekly_off=now.weekday() in config.WEEKLY_OFF_DAYS)

    @app.post('/sync')
    @login_required
    def sync_now():
        try:
            result = sync.synchronize(current_app.config['DATABASE_PATH'],
                                      current_app.config['DEVICE_FACTORY'],
                                      current_app.config['BACKUP_DIR'])
            flash(f"همغږي بشپړه شوه. نوي ثبتونه: {result['new_punches']} | کارکوونکي: {result['employees']}",
                  'success')
        except sync.SyncBusy:
            flash('همغږي لا روانه ده؛ لږ انتظار وکړئ.', 'error')
        except sync.SyncFailed:
            # Details are in the log and in the sync history; keep the screen message short.
            flash('له دستګاه سره همغږي ناکامه شوه. د دستګاه IP، کیبل او کمپیوټر شبکه وګورئ.', 'error')
        return redirect(url_for('dashboard'))

    # ------------------------------------------------------------------ employees
    @app.route('/employees', methods=['GET', 'POST'])
    @login_required
    def employees():
        if request.method == 'POST':
            action = request.form.get('action', 'assign')
            with database() as conn:
                if action == 'assign_all':
                    shift_id = _int(request.form.get('shift_id'))
                    if shift_id is None or not conn.execute('SELECT 1 FROM shifts WHERE id=?', (shift_id,)).fetchone():
                        flash('شیفت وټاکئ.', 'error')
                    else:
                        conn.execute('''INSERT INTO employee_shifts(user_id, shift_id)
                            SELECT user_id, ? FROM employees WHERE active = 1
                            ON CONFLICT(user_id) DO UPDATE SET shift_id = excluded.shift_id''', (shift_id,))
                        total = conn.execute('SELECT COUNT(*) FROM employees WHERE active = 1').fetchone()[0]
                        flash(f'ټاکل شوی شیفت ټولو {total} فعالو کارکوونکو ته وټاکل شو.', 'success')
                elif action == 'set_active':
                    user_id = request.form.get('user_id', '')
                    active = 1 if request.form.get('active') == '1' else 0
                    cur = conn.execute('UPDATE employees SET active=? WHERE user_id=?', (active, user_id))
                    flash('د کارکوونکي حالت بدل شو.' if cur.rowcount else 'کارکوونکی ونه موندل شو.',
                          'success' if cur.rowcount else 'error')
                else:  # assign one
                    user_id = request.form.get('user_id', '')
                    shift_raw = request.form.get('shift_id', '')
                    if not conn.execute('SELECT 1 FROM employees WHERE user_id=?', (user_id,)).fetchone():
                        flash('کارکوونکی ونه موندل شو.', 'error')
                    elif shift_raw == '':
                        conn.execute('DELETE FROM employee_shifts WHERE user_id=?', (user_id,))
                        flash('د کارکوونکي شیفت لرې شو.', 'success')
                    else:
                        shift_id = _int(shift_raw)
                        if shift_id is None or not conn.execute('SELECT 1 FROM shifts WHERE id=?', (shift_id,)).fetchone():
                            flash('شیفت سم نه دی.', 'error')
                        else:
                            conn.execute('''INSERT INTO employee_shifts(user_id, shift_id) VALUES (?, ?)
                                ON CONFLICT(user_id) DO UPDATE SET shift_id = excluded.shift_id''',
                                         (user_id, shift_id))
                            flash('د کارکوونکي شیفت بدل شو.', 'success')
            return redirect(url_for('employees'))
        with database() as conn:
            emps = reporting.load_employees(conn, include_inactive=True)
            shifts = conn.execute('SELECT * FROM shifts ORDER BY name').fetchall()
        return render_template('employees.html', employees=emps, shifts=shifts)

    # ------------------------------------------------------------------ shifts
    def _read_shift_form(form):
        name = form.get('name', '').strip()
        start, end = _valid_time(form.get('start_time')), _valid_time(form.get('end_time'))
        thursday = _valid_time(form.get('thursday_end_time')) or end
        grace = _int(form.get('grace_minutes'), 10)
        if not name or len(name) > 60:
            return None, 'د شیفت نوم ولیکئ.'
        if not start or not end:
            return None, 'د پیل او پای وخت سم ولیکئ.'
        if end <= start or (thursday and thursday <= start):
            return None, 'د پای وخت باید د پیل وخت وروسته وي (شپنی شیفت نه منل کېږي).'
        if not 0 <= grace <= MAX_SHIFT_GRACE:
            return None, 'د ځنډ اجازه باید ۰ تر ۲۴۰ دقیقو وي.'
        return (name, start, end, grace, thursday), None

    @app.route('/shifts', methods=['GET', 'POST'])
    @login_required
    def shifts():
        if request.method == 'POST':
            values, error = _read_shift_form(request.form)
            if error:
                flash(error, 'error')
            else:
                with database() as conn:
                    conn.execute('''INSERT INTO shifts(name, start_time, end_time, grace_minutes, thursday_end_time)
                                    VALUES (?, ?, ?, ?, ?)''', values)
                flash('شیفت جوړ شو.', 'success')
            return redirect(url_for('shifts'))
        with database() as conn:
            rows = conn.execute('''SELECT s.*, (SELECT COUNT(*) FROM employee_shifts es WHERE es.shift_id = s.id) AS used
                                   FROM shifts s ORDER BY s.name''').fetchall()
        return render_template('shifts.html', shifts=rows)

    @app.post('/shifts/<int:shift_id>/update')
    @login_required
    def shift_update(shift_id):
        values, error = _read_shift_form(request.form)
        if error:
            flash(error, 'error')
        else:
            with database() as conn:
                cur = conn.execute('''UPDATE shifts SET name=?, start_time=?, end_time=?, grace_minutes=?,
                                      thursday_end_time=? WHERE id=?''', (*values, shift_id))
            flash('شیفت بدل شو.' if cur.rowcount else 'شیفت ونه موندل شو.',
                  'success' if cur.rowcount else 'error')
        return redirect(url_for('shifts'))

    @app.post('/shifts/<int:shift_id>/delete')
    @login_required
    def shift_delete(shift_id):
        with database() as conn:
            used = conn.execute('SELECT COUNT(*) FROM employee_shifts WHERE shift_id=?', (shift_id,)).fetchone()[0]
            if used:
                flash('دا شیفت کارکوونکو ته ټاکل شوی دی؛ لومړی یې له کارکوونکو لرې کړئ.', 'error')
            else:
                conn.execute('DELETE FROM shifts WHERE id=?', (shift_id,))
                flash('شیفت ړنګ شو.', 'success')
        return redirect(url_for('shifts'))

    # ------------------------------------------------------------------ reports
    def _read_period(args, need_day):
        """Solar year/month(/day) from the query string. A day that does not exist in the
        chosen month is clamped (31 -> 30) instead of silently resetting the whole selection."""
        today_af = calendar_af.today()
        error = False
        year = _int(args.get('af_year'), today_af.year)
        month = _int(args.get('af_month'), today_af.month)
        try:
            days = calendar_af.month_days(year, month)
            calendar_af.to_gregorian(year, month, 1)
        except ValueError:
            year, month, error = today_af.year, today_af.month, True
            days = calendar_af.month_days(year, month)
        default_day = today_af.day if (year, month) == (today_af.year, today_af.month) else 1
        day = min(max(_int(args.get('af_day'), default_day), 1), days) if need_day else 1
        return year, month, day, error

    @app.route('/reports')
    @login_required
    def reports():
        mode = request.args.get('mode', 'daily')
        if mode not in ('daily', 'monthly'):
            mode = 'daily'
        year, month, day, bad_period = _read_period(request.args, need_day=(mode == 'daily'))
        if bad_period:
            flash('ټاکل شوې نېټه سمه نه وه؛ د نن ورځې نېټه وکارول شوه.', 'error')
        now = clock.now()
        selected = request.args.get('employee_id', '').strip()
        context = dict(mode=mode, af_year=year, af_month=month, af_day=day,
                       selected_employee=selected, now=now)
        with database() as conn:
            context['employees'] = reporting.load_employees(conn)
            if mode == 'daily':
                chosen = date.fromisoformat(calendar_af.to_gregorian(year, month, day))
                context.update(chosen=chosen, rows=reporting.day_report(conn, chosen, now))
                context['counts'] = reporting.dashboard_counts(context['rows'])
            else:
                report = reporting.month_report(conn, year, month, now, selected or None)
                context.update(report=report, detail=report[0] if (selected and report) else None,
                               totals=reporting.month_totals(report))
        return render_template('reports.html', **context)

    @app.route('/reports/monthly/sheets')
    @login_required
    def month_sheets():
        """Printable monthly sheets: one page per employee (or just one employee)."""
        year, month, _day, _bad = _read_period(request.args, need_day=False)
        selected = request.args.get('employee_id', '').strip()
        with database() as conn:
            report = reporting.month_report(conn, year, month, clock.now(), selected or None)
        return render_template('month_sheets.html', report=report, af_year=year, af_month=month,
                               now=clock.now(), selected_employee=selected)

    @app.route('/reports/monthly/grid')
    @login_required
    def month_grid():
        """The whole month on one page: every employee, every day, with totals. Print or download."""
        year, month, _day, _bad = _read_period(request.args, need_day=False)
        now = clock.now()
        with database() as conn:
            report = reporting.month_report(conn, year, month, now)
        return render_template('month_grid.html', grid=reporting.month_grid(report, year, month),
                               totals=reporting.month_totals(report), af_year=year, af_month=month,
                               now=now, legend=reporting.CODE_LEGEND)

    @app.route('/reports/monthly/grid.csv')
    @login_required
    def month_grid_csv():
        """Same grid for Excel (UTF-8 with BOM)."""
        year, month, _day, _bad = _read_period(request.args, need_day=False)
        with database() as conn:
            report = reporting.month_report(conn, year, month, clock.now())
        grid = reporting.month_grid(report, year, month)
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(['نوم', 'پېژند شمېره', 'شیفت'] + [d['number'] for d in grid['days']]
                        + ['کاري ورځې', 'ټول حاضر', 'ناوخته', 'د مکتوب له مخې', 'نیمګړی', 'غیر حاضر', 'رخصتۍ'])
        for row in grid['rows']:
            emp, sm = row['employee'], row['summary']
            has_shift = bool(emp['shift_id'])
            writer.writerow([_csv_safe(emp['name']), _csv_safe(emp['user_id']),
                             _csv_safe(emp['shift_name']) if has_shift else 'شیفت نه لري']
                            + [(c['code'] if c and has_shift else '') for c in row['cells']]
                            + ([sm['working_days'], sm['present_total'], sm['late_present'], sm['excused'],
                                sm['incomplete'], sm['absent'], sm['day_off']] if has_shift else [''] * 7))
        writer.writerow([])
        writer.writerow(['ح = حاضر', 'ن = ناوخته حاضر', 'م = د مکتوب له مخې', 'ی = نیمګړی', 'غ = غیر حاضر',
                         'ر = رخصتي', '… = انتظار / روان'])
        filename = f'attendance-grid-{year}-{month:02d}.csv'
        return Response('\ufeff' + out.getvalue(), mimetype='text/csv',
                        headers={'Content-Disposition': f'attachment; filename={filename}'})

    def _csv_safe(value):
        """Stop spreadsheet programs from running a name such as '=1+1' as a formula."""
        text = '' if value is None else str(value)
        return "'" + text if text[:1] in ('=', '+', '-', '@', '\t', '\r') else text

    @app.route('/reports/monthly.csv')
    @login_required
    def month_csv():
        """The monthly summary (one row per employee) for Excel. UTF-8 with BOM so Pashto opens correctly."""
        year, month, _day, _bad = _read_period(request.args, need_day=False)
        with database() as conn:
            report = reporting.month_report(conn, year, month, clock.now())
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(['نوم', 'پېژند شمېره', 'شیفت', 'کاري ورځې', 'ټول حاضر', 'په وخت', 'ناوخته',
                         'د مکتوب له مخې', 'نیمګړی', 'غیر حاضر', 'رخصتۍ', 'حاضري %'])
        for row in report:
            emp, sm = row['employee'], row['summary']
            if not emp['shift_id']:
                writer.writerow([_csv_safe(emp['name']), _csv_safe(emp['user_id']), 'شیفت نه لري'])
                continue
            writer.writerow([_csv_safe(emp['name']), _csv_safe(emp['user_id']), _csv_safe(emp['shift_name']),
                             sm['working_days'], sm['present_total'], sm['present'], sm['late_present'],
                             sm['excused'], sm['incomplete'], sm['absent'], sm['day_off'],
                             '' if sm['percent'] is None else sm['percent']])
        filename = f'attendance-{year}-{month:02d}.csv'
        return Response('\ufeff' + out.getvalue(), mimetype='text/csv',
                        headers={'Content-Disposition': f'attachment; filename={filename}'})

    # ------------------------------------------------------------------ holidays
    @app.route('/holidays', methods=['GET', 'POST'])
    @login_required
    def holidays():
        if request.method == 'POST':
            action = request.form.get('action')
            with database() as conn:
                if action == 'delete':
                    conn.execute('DELETE FROM holidays WHERE date=?', (request.form.get('date', ''),))
                    flash('رخصتي ړنګه شوه.', 'success')
                else:
                    name = request.form.get('name', '').strip()[:100]
                    try:
                        iso = calendar_af.to_gregorian(request.form.get('h_year'), request.form.get('h_month'),
                                                       request.form.get('h_day'))
                    except (TypeError, ValueError):
                        iso = None
                    if not name or not iso:
                        flash('د رخصتۍ نوم او سمه نېټه ولیکئ.', 'error')
                    else:
                        conn.execute('''INSERT INTO holidays(date, name, created_by) VALUES (?, ?, ?)
                            ON CONFLICT(date) DO UPDATE SET name = excluded.name''',
                                     (iso, name, session.get('username', '')))
                        flash('رخصتي ثبت شوه.', 'success')
            return redirect(url_for('holidays'))
        with database() as conn:
            rows = conn.execute('SELECT * FROM holidays ORDER BY date DESC').fetchall()
        return render_template('holidays.html', holidays=rows, today_af=calendar_af.today())
