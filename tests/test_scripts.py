import db
import reset_password
import set_elevated_password
from tests.helpers import AppEnv


class ResetPasswordTests(AppEnv):
    def test_reset_changes_the_password_that_login_accepts(self):
        self.login()                                           # creates user "admin" / password123
        self.client.post('/logout', data={'csrf_token': 'tok'})
        self.assertEqual(reset_password.reset_password(self.db_path, 'admin', 'brand-new-pass'), 'updated')
        client = self.app.test_client()
        with client.session_transaction() as s:
            s['_csrf'] = 'tok'
        old = client.post('/login', data={'csrf_token': 'tok', 'username': 'admin', 'password': 'password123'})
        self.assertEqual(old.status_code, 200)                 # stays on the login page
        new = client.post('/login', data={'csrf_token': 'tok', 'username': 'admin', 'password': 'brand-new-pass'})
        self.assertEqual(new.status_code, 302)

    def test_creates_first_user_only_when_none_exists_and_validates(self):
        self.assertEqual(reset_password.reset_password(self.db_path, 'boss', 'long-enough-1'), 'created')
        with self.assertRaises(ValueError):
            reset_password.reset_password(self.db_path, 'someone-else', 'long-enough-1')   # typo must not create users
        with self.assertRaises(ValueError):
            reset_password.reset_password(self.db_path, 'boss', 'short')
        with self.assertRaises(ValueError):
            reset_password.reset_password(self.db_path, 'x', 'long-enough-1')


class SetElevatedPasswordTests(AppEnv):
    def test_sets_a_code_that_the_web_app_then_accepts(self):
        self.login()
        set_elevated_password.set_elevated_password(self.db_path, 'admin', 'the-extra-code')
        self.post('/attendance/new', {'elevate_code': 'wrong'})
        self.assertFalse(self.html('/attendance/new').count('کارکوونکی وټاکئ'))   # still the gate
        self.post('/attendance/new', {'elevate_code': 'the-extra-code'})
        self.assertIn('کارکوونکی وټاکئ', self.html('/attendance/new'))             # real form now

    def test_rejects_a_short_code_and_an_unknown_user(self):
        self.login()
        with self.assertRaises(ValueError):
            set_elevated_password.set_elevated_password(self.db_path, 'admin', 'short')
        with self.assertRaises(ValueError):
            set_elevated_password.set_elevated_password(self.db_path, 'nobody', 'long-enough-1')

    def test_refuses_before_any_admin_account_exists(self):
        with self.assertRaises(ValueError):
            set_elevated_password.set_elevated_password(self.db_path, 'admin', 'long-enough-1')
