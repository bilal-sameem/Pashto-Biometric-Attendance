"""Flask helpers: database access, login, CSRF protection, login throttling."""
import hmac
import secrets
from datetime import timedelta
from functools import wraps

from flask import abort, current_app, redirect, render_template, request, session, url_for
from markupsafe import Markup
from werkzeug.security import check_password_hash

import clock
import config
from db import db_session


def database():
    """`with database() as conn:` -> committed and closed automatically."""
    return db_session(current_app.config['DATABASE_PATH'])


def setup_required():
    with database() as conn:
        return conn.execute('SELECT COUNT(*) FROM app_users').fetchone()[0] == 0


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get('user_id'):
            return redirect(url_for('setup' if setup_required() else 'login'))
        return view(*args, **kwargs)
    return wrapped


# ----------------------------------------------------------------------------- elevated access
# A second code, separate from the login password, that a page can require in addition to
# being logged in. It gates attendance editing: who holds it, and only them, can change a
# punch or see that one was ever changed. Nobody else sees a sign that this exists - no
# button, no link, no error naming it - so the ordinary login stays exactly as simple as a
# plain attendance viewer. Set the code from the terminal only, never through the web app:
# `python set_elevated_password.py`.
def is_elevated():
    until = session.get('elevated_until')
    return bool(until) and until > clock.now().timestamp()


def try_elevate(conn, code):
    """Check `code` against the signed-in user's own code; start a timed session on a match."""
    user_id = session.get('user_id')
    row = conn.execute('SELECT elevated_password_hash FROM app_users WHERE id = ?',
                       (user_id,)).fetchone() if user_id else None
    ok = bool(row and row['elevated_password_hash']
             and check_password_hash(row['elevated_password_hash'], code or ''))
    if ok:
        session['elevated_until'] = (clock.now() + timedelta(minutes=config.ELEVATED_SESSION_MINUTES)).timestamp()
    return ok


def drop_elevation():
    session.pop('elevated_until', None)


def elevated_required(view):
    """Like login_required, but for the extra code. Shows a bare code prompt instead of the
    real page - same URL, same look as a normal page - until the right code is entered; a
    wrong or missing code leaves the page exactly as unreachable as it was before.
    """
    @wraps(view)
    def wrapped(*args, **kwargs):
        if is_elevated():
            return view(*args, **kwargs)
        if request.method == 'POST' and 'elevate_code' in request.form:
            key = ('elevate', request.remote_addr, session.get('user_id'))
            throttle = current_app.login_throttle
            if throttle.blocked(key):
                return render_template('elevate_gate.html'), 429
            with database() as conn:
                ok = try_elevate(conn, request.form.get('elevate_code'))
            if ok:
                throttle.reset(key)
                return redirect(request.url)
            throttle.fail(key)
        return render_template('elevate_gate.html')
    return wrapped


# ----------------------------------------------------------------------------- CSRF
def csrf_token():
    if '_csrf' not in session:
        session['_csrf'] = secrets.token_urlsafe(32)
    return session['_csrf']


def csrf_input():
    return Markup('<input type="hidden" name="csrf_token" value="%s">') % csrf_token()


def check_csrf():
    """Reject any state-changing request that does not carry this session's token."""
    if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
        sent = request.form.get('csrf_token') or request.headers.get('X-CSRF-Token') or ''
        expected = session.get('_csrf', '')
        if not expected or not hmac.compare_digest(sent, expected):
            abort(400, description='csrf')


# ----------------------------------------------------------------------------- throttle
class LoginThrottle:
    """Lock a (client, username) pair for a while after too many wrong passwords."""

    def __init__(self, max_failures=None, lock_seconds=None):
        self.max_failures = max_failures or config.LOGIN_MAX_FAILURES
        self.lock_seconds = lock_seconds or config.LOGIN_LOCK_SECONDS
        self._failures = {}

    def _recent(self, key):
        cutoff = clock.now().timestamp() - self.lock_seconds
        self._failures[key] = [t for t in self._failures.get(key, []) if t > cutoff]
        return self._failures[key]

    def blocked(self, key):
        return len(self._recent(key)) >= self.max_failures

    def fail(self, key):
        self._recent(key).append(clock.now().timestamp())

    def reset(self, key):
        self._failures.pop(key, None)
