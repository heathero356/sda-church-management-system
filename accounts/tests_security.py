from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from audit.models import AuditEntry

from . import lockout
from .models import User

PW = 'Pass12345!'


class LockoutTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_user('clerk1', password=PW, role='clerk')
        User.objects.create_user('adm', password=PW, role='admin')

    def fail(self, name='clerk1', times=5):
        for _ in range(times):
            self.client.post(reverse('login'), {'username': name, 'password': 'wrong'})

    def test_five_wrong_passwords_lock_the_account_even_for_the_right_password(self):
        self.fail()
        self.assertTrue(lockout.is_locked('clerk1'))
        response = self.client.post(reverse('login'), {'username': 'clerk1', 'password': PW})
        self.assertEqual(response.status_code, 429)
        self.assertContains(response, 'locked', status_code=429)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertTrue(AuditEntry.objects.filter(action='login blocked').exists())

    def test_four_failures_do_not_lock(self):
        self.fail(times=4)
        self.assertFalse(lockout.is_locked('clerk1'))
        self.assertEqual(self.client.post(reverse('login'), {'username': 'clerk1', 'password': PW}).status_code, 302)

    def test_a_good_sign_in_resets_the_count(self):
        self.fail(times=4)
        self.client.post(reverse('login'), {'username': 'clerk1', 'password': PW})
        self.client.logout()
        self.fail(times=4)
        self.assertFalse(lockout.is_locked('clerk1'))

    def test_username_is_case_insensitive_and_other_accounts_unaffected(self):
        self.fail(name='CLERK1')
        self.assertTrue(lockout.is_locked('clerk1'))
        self.assertFalse(lockout.is_locked('adm'))
        self.assertEqual(self.client.post(reverse('login'), {'username': 'adm', 'password': PW}).status_code, 302)

    @override_settings(LOGIN_MAX_FAILURES=2)
    def test_limit_is_a_setting(self):
        self.fail(times=2)
        self.assertTrue(lockout.is_locked('clerk1'))

    def test_administrator_can_unlock(self):
        self.fail()
        admin = Client()
        admin.login(username='adm', password=PW)
        page = admin.get(reverse('user_list'))
        self.assertContains(page, 'Locked (wrong passwords)')
        self.assertContains(admin.get(reverse('dashboard_admin')), 'Locked after too many wrong passwords')
        pk = User.objects.get(username='clerk1').pk
        admin.post(reverse('unlock_account', args=[pk]))
        self.assertFalse(lockout.is_locked('clerk1'))
        self.assertEqual(self.client.post(reverse('login'), {'username': 'clerk1', 'password': PW}).status_code, 302)

    def test_only_administrator_can_unlock(self):
        self.fail()
        self.client.login(username='clerk1', password='')        # not signed in
        pk = User.objects.get(username='clerk1').pk
        self.assertEqual(self.client.post(reverse('unlock_account', args=[pk])).status_code, 302)
        self.assertTrue(lockout.is_locked('clerk1'))


class SettingsTests(TestCase):
    def test_idle_timeout_and_cookie_settings(self):
        self.assertEqual(settings.SESSION_COOKIE_AGE, 30 * 60)
        self.assertTrue(settings.SESSION_SAVE_EVERY_REQUEST)
        self.assertTrue(settings.SESSION_COOKIE_HTTPONLY)
        self.assertEqual(settings.X_FRAME_OPTIONS, 'DENY')

    def test_passwords_need_ten_characters(self):
        with self.assertRaises(ValidationError):
            validate_password('Ab3!xyz')
        with self.assertRaises(ValidationError):
            validate_password('1234567890')
        validate_password('Gr4ce-church-2026')

    def test_friendly_page_when_the_security_token_fails(self):
        strict = Client(enforce_csrf_checks=True)
        response = strict.post(reverse('login'), {'username': 'x', 'password': 'y'})
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, 'Please try that again', status_code=403)

    def test_clickjacking_header(self):
        self.assertEqual(self.client.get(reverse('login'))['X-Frame-Options'], 'DENY')
