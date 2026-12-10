"""Set (or change) the extra code needed to correct attendance.

    python set_elevated_password.py            # asks for the user name and a new code
    python set_elevated_password.py admin

Only whoever enters this code, in addition to the ordinary login, can edit, void or add a
punch, or see that a punch was ever changed. An ordinary login never sees any sign that this
exists - no button, no link, nothing to find by clicking around. There is deliberately no way
to set this code from the web app; run this on the computer where the application runs, and
do not write the code down anywhere it could be found with the login password.

To remove the code again (so nobody, including yourself, can correct attendance until you set
a new one), run this script and enter a code you then forget - there is no bypass, by design.
"""
import getpass
import sys

from werkzeug.security import generate_password_hash

import config
from db import db_session, init_db

MIN_LENGTH = 8


def set_elevated_password(database_path, username, code):
    """Set `username`'s extra code. Raises ValueError if that user does not exist."""
    username = (username or '').strip()
    if len(code) < MIN_LENGTH:
        raise ValueError(f'Code must have at least {MIN_LENGTH} characters.')
    with db_session(database_path) as conn:
        cursor = conn.execute('UPDATE app_users SET elevated_password_hash = ? WHERE username = ?',
                              (generate_password_hash(code), username))
        if not cursor.rowcount:
            names = ', '.join(r[0] for r in conn.execute('SELECT username FROM app_users'))
            if names:
                raise ValueError(f'No user named "{username}". Existing users: {names}')
            raise ValueError('Create the administrator account first (run the app once and sign up).')


def main():
    init_db(config.DATABASE_PATH, config.BACKUP_DIR)
    username = sys.argv[1] if len(sys.argv) > 1 else input('User name: ')
    code = getpass.getpass('New code: ')
    if code != getpass.getpass('Repeat code: '):
        sys.exit('The codes are not the same.')
    try:
        set_elevated_password(config.DATABASE_PATH, username, code)
        print(f'Code set for "{username}".')
    except ValueError as exc:
        sys.exit(str(exc))


if __name__ == '__main__':
    main()
