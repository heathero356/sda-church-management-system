from django.test import TestCase
from django.urls import reverse

from .models import User

ROLES = ['member', 'clerk', 'treasurer', 'pastor', 'admin']
DASHBOARDS = {role: reverse(f'dashboard_{role}') for role in ROLES}


class LoginTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for role in ROLES:
            User.objects.create_user(role, password='Pass12345!', role=role)
        User.objects.create_superuser('boss', password='Pass12345!')

    def test_login_page_loads(self):
        self.assertEqual(self.client.get(reverse('login')).status_code, 200)

    def test_wrong_password_shows_an_error(self):
        response = self.client.post(reverse('login'), {'username': 'clerk', 'password': 'wrong'})
        self.assertContains(response, 'Incorrect username or password')

    def test_each_role_lands_on_its_own_dashboard(self):
        for role in ROLES:
            self.client.logout()
            self.client.post(reverse('login'), {'username': role, 'password': 'Pass12345!'})
            self.assertRedirects(self.client.get(reverse('home')), DASHBOARDS[role], msg_prefix=role)

    def test_superuser_lands_on_the_administrator_dashboard(self):
        self.client.post(reverse('login'), {'username': 'boss', 'password': 'Pass12345!'})
        self.assertRedirects(self.client.get(reverse('home')), DASHBOARDS['admin'])

    def test_logout_returns_to_login(self):
        self.client.login(username='clerk', password='Pass12345!')
        self.assertRedirects(self.client.post(reverse('logout')), reverse('login'))
        self.assertEqual(self.client.get(reverse('home')).status_code, 302)


class DashboardAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for role in ROLES:
            User.objects.create_user(role, password='Pass12345!', role=role)

    def test_anonymous_is_sent_to_login(self):
        for url in DASHBOARDS.values():
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn(reverse('login'), response.headers['Location'])

    def test_roles_can_open_only_their_own_dashboard(self):
        for role in ['member', 'clerk', 'treasurer', 'pastor']:
            self.client.logout()
            self.client.login(username=role, password='Pass12345!')
            for other, url in DASHBOARDS.items():
                expected = 200 if other == role else 403
                self.assertEqual(self.client.get(url).status_code, expected, f'{role} -> {other}')

    def test_administrator_can_open_every_dashboard(self):
        self.client.login(username='admin', password='Pass12345!')
        for url in DASHBOARDS.values():
            self.assertEqual(self.client.get(url).status_code, 200)

    def test_unfinished_sections_are_hidden(self):
        self.client.login(username='clerk', password='Pass12345!')
        html = self.client.get(DASHBOARDS['clerk']).content.decode()
        self.assertIn('Member Records', html)
        self.assertNotIn('Coming soon', html)
