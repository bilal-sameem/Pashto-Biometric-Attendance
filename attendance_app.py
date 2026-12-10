"""Application factory: configuration, security, template helpers and login."""
import logging
from datetime import timedelta

from flask import (Flask, flash, redirect, render_template, request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

import calendar_af
import config
import reporting
from db import init_db
from web_utils import (LoginThrottle, check_csrf, csrf_input, csrf_token, database,
                       is_elevated, setup_required)

STATUS_LABELS = {
    'present': 'حاضر', 'late_present': 'ناوخته حاضر', 'excused': 'د مکتوب له مخې حاضر',
    'incomplete': 'نیمګړی', 'absent': 'غیر حاضر', 'ongoing': 'روان', 'waiting': 'انتظار',
    'no_shift': 'شیفت نه لري', 'day_off': 'رخصتي', 'future': 'راتلونکې',
}


def create_app(overrides=None):
    app = Flask(__name__)
    app.config.update(
        DATABASE_PATH=config.DATABASE_PATH,
        BACKUP_DIR=config.BACKUP_DIR,
        UPLOAD_DIR=config.UPLOAD_DIR,
        DEVICE_FACTORY=None,                       # tests can inject a fake device
        SECRET_KEY=None,
        MAX_CONTENT_LENGTH=config.MAX_UPLOAD_BYTES + 512 * 1024,
        SESSION_COOKIE_NAME='attendance_session',
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        PERMANENT_SESSION_LIFETIME=timedelta(hours=config.SESSION_HOURS),
    )
    app.config.update(overrides or {})
    if not app.config['SECRET_KEY']:
        app.config['SECRET_KEY'] = config.load_secret_key()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s')

    init_db(app.config['DATABASE_PATH'], app.config['BACKUP_DIR'])
    app.login_throttle = LoginThrottle()

    app.before_request(check_csrf)
    register_template_helpers(app)
    register_auth(app)
    register_errors(app)

    import views_attendance, views_documents, views_main
    views_main.register(app)
    views_attendance.register(app)
    views_documents.register(app)
    return app


def register_template_helpers(app):
    app.jinja_env.globals.update(csrf_input=csrf_input, csrf_token=csrf_token,
                                 month_days=calendar_af.month_days)
    app.jinja_env.filters['solar'] = calendar_af.format_date
    app.jinja_env.filters['hms'] = lambda value: str(value or '')[11:19]
    app.jinja_env.filters['hm'] = lambda value: str(value or '')[11:16]

    @app.context_processor
    def helpers():
        years, leap_years = calendar_af.year_choices()
        return {
            'current_user': session.get('username', ''),
            'elevated': is_elevated(),
            'status_labels': STATUS_LABELS,
            'doc_categories': reporting.DOC_CATEGORIES,
            'solar': {'years': years, 'leap_years': leap_years, 'months': calendar_af.MONTHS},
            'weekday_name': calendar_af.weekday_name,
        }


def register_errors(app):
    messages = {
        400: 'غوښتنه سمه نه وه. پاڼه نوې کړئ او بیا هڅه وکړئ.',
        404: 'پاڼه ونه موندل شوه.',
        413: 'فایل ډېر لوی دی.',
        500: 'په سیستم کې ستونزه پېښه شوه. د بیا هڅې لپاره پاڼه نوې کړئ.',
    }

    def handler(error):
        code = getattr(error, 'code', 500)
        return render_template('error.html', code=code,
                               message=messages.get(code, messages[500])), code

    for code in messages:
        app.register_error_handler(code, handler)


def register_auth(app):
    @app.route('/setup', methods=['GET', 'POST'])
    def setup():
        if not setup_required():
            return redirect(url_for('dashboard' if session.get('user_id') else 'login'))
        if request.method == 'POST':
            username = request.form.get('username', '').strip()
            password = request.form.get('password', '')
            if len(username) < 3 or len(password) < 8:
                flash('د کارن نوم لږ تر لږه ۳ او پټ نوم لږ تر لږه ۸ توري ولري.', 'error')
            elif password != request.form.get('confirm_password', ''):
                flash('پټ نومونه یو شان نه دي.', 'error')
            else:
                with database() as conn:
                    cur = conn.execute('INSERT INTO app_users(username, password_hash) VALUES (?, ?)',
                                       (username, generate_password_hash(password)))
                session.clear()
                session.permanent = True
                session['user_id'], session['username'] = cur.lastrowid, username
                flash('د مدیر حساب جوړ شو. اوس سیستم کارولی شئ.', 'success')
                return redirect(url_for('dashboard'))
        return render_template('auth.html', setup_mode=True)

    @app.route('/login', methods=['GET', 'POST'])
    def login():
        if setup_required():
            return redirect(url_for('setup'))
        if session.get('user_id'):
            return redirect(url_for('dashboard'))
        if request.method == 'POST':
            username = request.form.get('username', '').strip()
            key = (request.remote_addr, username.lower())
            if app.login_throttle.blocked(key):
                flash('ډېرې ناسمې هڅې وشوې. څو دقیقې وروسته بیا هڅه وکړئ.', 'error')
                return render_template('auth.html', setup_mode=False), 429
            with database() as conn:
                user = conn.execute('SELECT * FROM app_users WHERE username = ?', (username,)).fetchone()
            if user and check_password_hash(user['password_hash'], request.form.get('password', '')):
                app.login_throttle.reset(key)
                session.clear()                       # new session after login
                session.permanent = True
                session['user_id'], session['username'] = user['id'], user['username']
                return redirect(url_for('dashboard'))
            app.login_throttle.fail(key)
            flash('کارن نوم یا پټ نوم ناسم دی.', 'error')
        return render_template('auth.html', setup_mode=False)

    @app.post('/logout')
    def logout():
        session.clear()
        return redirect(url_for('login'))
