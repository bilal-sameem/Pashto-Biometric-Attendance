"""Punch list, manual punches, corrections, voiding."""
from datetime import date

from flask import flash, redirect, render_template, request, session, url_for

import clock
import punches
from web_utils import database, drop_elevation, elevated_required, is_elevated, login_required

PER_PAGE = 100


def _like(text):
    """Escape LIKE wildcards so a search for '50%' means a literal '50%'."""
    return '%' + text.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'


def register(app):
    @app.route('/attendance')
    @login_required
    def attendance():
        q = request.args.get('q', '').strip()
        user_id = request.args.get('user_id', '').strip()
        day = request.args.get('day', '').strip()
        elevated = is_elevated()
        show_voided = elevated and request.args.get('voided') == '1'
        try:
            page = max(1, int(request.args.get('page', 1)))
        except ValueError:
            page = 1
        try:
            date.fromisoformat(day)
        except ValueError:
            day = ''

        where, params = [], []
        if q:
            where.append("(a.user_id LIKE ? ESCAPE '\\' OR emp.name LIKE ? ESCAPE '\\')")
            params += [_like(q), _like(q)]
        if user_id:
            where.append('a.user_id = ?')
            params.append(user_id)
        if day:
            where.append('substr(a.effective_timestamp, 1, 10) = ?')
            params.append(day)
        if not show_voided:
            where.append('a.voided = 0')
        clause = ('WHERE ' + ' AND '.join(where)) if where else ''
        base = f'''FROM effective_attendance a LEFT JOIN employees emp ON emp.user_id = a.user_id {clause}'''
        with database() as conn:
            total = conn.execute(f'SELECT COUNT(*) {base}', params).fetchone()[0]
            records = conn.execute(f'''SELECT a.*, emp.name {base}
                ORDER BY a.effective_timestamp DESC, a.id DESC LIMIT ? OFFSET ?''',
                                   params + [PER_PAGE, (page - 1) * PER_PAGE]).fetchall()
        return render_template('attendance.html', records=records, search=q, user_id=user_id, day=day,
                               show_voided=show_voided, page=page, total=total,
                               pages=max(1, -(-total // PER_PAGE)), elevated=elevated)

    @app.route('/attendance/new', methods=['GET', 'POST'])
    @login_required
    @elevated_required
    def add_punch():
        with database() as conn:
            employees = conn.execute(
                'SELECT user_id, name FROM employees WHERE active = 1 ORDER BY name COLLATE NOCASE').fetchall()
        form = {'user_id': request.values.get('user_id', ''), 'timestamp': request.form.get('timestamp', ''),
                'reason': request.form.get('reason', '')}
        if request.method == 'POST':
            try:
                with database() as conn:
                    punches.add_manual_punch(conn, form['user_id'], form['timestamp'], form['reason'],
                                             session.get('username', ''), clock.now())
                flash('ورکول شوی ثبت خوندي شو.', 'success')
                return redirect(url_for('attendance', user_id=form['user_id']))
            except punches.PunchError as exc:
                flash(str(exc), 'error')
        return render_template('add_punch.html', employees=employees, form=form,
                               default_ts=clock.now().strftime('%Y-%m-%dT%H:%M'))

    def _load(punch_id):
        with database() as conn:
            record = punches.get_punch(conn, punch_id)
            history = conn.execute('''SELECT action, corrected_timestamp, reason, edited_by, created_at
                FROM punch_corrections WHERE attendance_id = ? ORDER BY id DESC''', (punch_id,)).fetchall()
        return record, history

    @app.route('/attendance/<int:punch_id>/edit', methods=['GET', 'POST'])
    @login_required
    @elevated_required
    def edit_punch(punch_id):
        record, history = _load(punch_id)
        if record is None:
            flash('د حاضري ثبت ونه موندل شو.', 'error')
            return redirect(url_for('attendance'))
        form_value = request.form.get('corrected_timestamp') or record['effective_timestamp'].replace(' ', 'T')[:16]
        if request.method == 'POST':
            try:
                with database() as conn:
                    punches.edit_punch(conn, punch_id, request.form.get('corrected_timestamp'),
                                       request.form.get('reason'), session.get('username', ''), clock.now())
                flash('د حاضري سمون خوندي شو؛ اصلي ثبت خوندي پاتې شو.', 'success')
                return redirect(url_for('edit_punch', punch_id=punch_id))
            except punches.PunchError as exc:
                flash(str(exc), 'error')
        return render_template('edit_punch.html', record=record, history=history, form_value=form_value)

    def _simple_action(punch_id, func, ok_message):
        try:
            with database() as conn:
                func(conn, punch_id, request.form.get('reason'), session.get('username', ''), clock.now())
            flash(ok_message, 'success')
        except punches.PunchError as exc:
            flash(str(exc), 'error')
        return redirect(url_for('edit_punch', punch_id=punch_id))

    @app.post('/attendance/<int:punch_id>/void')
    @login_required
    @elevated_required
    def void_punch(punch_id):
        return _simple_action(punch_id, punches.void_punch, 'ثبت لغوه شو. اصلي ثبت خوندي دی.')

    @app.post('/attendance/<int:punch_id>/restore')
    @login_required
    @elevated_required
    def restore_punch(punch_id):
        return _simple_action(punch_id, punches.restore_punch, 'ثبت بېرته فعال شو.')

    @app.post('/attendance/lock')
    @login_required
    def lock_elevated():
        drop_elevation()
        return redirect(url_for('attendance'))
