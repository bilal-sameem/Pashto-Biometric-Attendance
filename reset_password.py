"""Reset (or create) the administrator password.

    python reset_password.py            # asks for the user name and a new password
    python reset_password.py admin      # reset the password of user "admin"

Use this if the password is forgotten. Run it on the computer where the application runs.
"""
import getpass
import sys

from werkzeug.security import generate_password_hash

import config
from db import db_session, init_db

MIN_LENGTH = 8


def reset_password(database_path, username, password):
    """Set the password of `username`; create the user if the table is empty. Returns 'updated'/'created'."""
    username = (username or '').strip()
    if len(username) < 3:
        raise ValueError('User name must have at least 3 characters.')
    if len(password) < MIN_LENGTH:
        raise ValueError(f'Password must have at least {MIN_LENGTH} characters.')
    with db_session(database_path) as conn:
        cursor = conn.execute('UPDATE app_users SET password_hash = ? WHERE username = ?',
                              (generate_password_hash(password), username))
        if cursor.rowcount:
            return 'updated'
        if conn.execute('SELECT COUNT(*) FROM app_users').fetchone()[0]:
            names = ', '.join(r[0] for r in conn.execute('SELECT username FROM app_users'))
            raise ValueError(f'No user named "{username}". Existing users: {names}')
        conn.execute('INSERT INTO app_users(username, password_hash) VALUES (?, ?)',
                     (username, generate_password_hash(password)))
        return 'created'


def main():
    init_db(config.DATABASE_PATH, config.BACKUP_DIR)
    username = sys.argv[1] if len(sys.argv) > 1 else input('User name: ')
    password = getpass.getpass('New password: ')
    if password != getpass.getpass('Repeat password: '):
        sys.exit('The passwords are not the same.')
    try:
        print(f'User "{username}" {reset_password(config.DATABASE_PATH, username, password)}.')
    except ValueError as exc:
        sys.exit(str(exc))


if __name__ == '__main__':
    main()
