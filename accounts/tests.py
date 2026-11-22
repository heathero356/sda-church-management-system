from django.test import TestCase, override_settings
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

    def test_logout_returns_to_the_homepage_and_locks_the_dashboards(self):
        self.client.login(username='clerk', password='Pass12345!')
        self.assertRedirects(self.client.post(reverse('logout')), reverse('home'))
        self.assertEqual(self.client.get(reverse('home')).status_code, 200)
        self.assertEqual(self.client.get(DASHBOARDS['clerk']).status_code, 302)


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


class HomepageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_user('clerk', password='Pass12345!', role='clerk')

    def test_visitors_see_the_homepage_with_a_sign_in_form(self):
        response = self.client.get(reverse('home'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'landing.html')
        self.assertContains(response, 'name="username"')
        self.assertContains(response, f'action="{reverse("login")}"')

    @override_settings(CHURCH_NAME='Test Church', CHURCH_SERVICE_TIMES=[('Sabbath School', 'Saturday, 8:00 AM')],
                       CHURCH_CONTACT={'address': '1 Test Road', 'phone': '', 'email': 'hello@example.com'})
    def test_church_details_come_from_the_settings(self):
        html = self.client.get(reverse('home')).content.decode()
        for text in ('Test Church', 'Welcome to your church family', 'Saturday, 8:00 AM', '1 Test Road',
                     'hello@example.com'):
            self.assertIn(text, html)
        self.assertNotIn('Phone:', html)

    @override_settings(CHURCH_SERVICE_TIMES=[], CHURCH_CONTACT={})
    def test_empty_details_hide_their_cards(self):
        html = self.client.get(reverse('home')).content.decode()
        self.assertNotIn('Service times', html)
        self.assertNotIn('Find us', html)

    def test_signed_in_people_skip_the_homepage(self):
        self.client.login(username='clerk', password='Pass12345!')
        self.assertRedirects(self.client.get(reverse('home')), reverse('dashboard_clerk'))

    def test_signing_in_from_the_homepage_works(self):
        response = self.client.post(reverse('login'), {'username': 'clerk', 'password': 'Pass12345!'})
        self.assertRedirects(response, reverse('home'), fetch_redirect_response=False)
        self.assertRedirects(self.client.get(reverse('home')), reverse('dashboard_clerk'))

    def test_homepage_shows_no_private_data(self):
        from members.models import Member
        Member.objects.create(first_name='Secret', last_name='Person', gender='F', phone='0711000001')
        self.assertNotContains(self.client.get(reverse('home')), 'Secret')


class LookAndFeelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_user('clerk', password='Pass12345!', role='clerk')

    def test_symbol_and_background_photo_on_the_homepage_and_sign_in_page(self):
        for name in ('home', 'login'):
            html = self.client.get(reverse(name)).content.decode()
            self.assertIn('logo-badge', html, name)
            self.assertIn('/static/img/church-interior.jpg', html, name)

    def test_the_background_photo_file_exists_in_the_project(self):
        from django.contrib.staticfiles import finders
        self.assertIsNotNone(finders.find('img/church-interior.jpg'))

    def test_homepage_uses_the_stronger_photo_and_working_pages_the_lighter_one(self):
        self.client.login(username='clerk', password='Pass12345!')
        working = self.client.get(DASHBOARDS['clerk']).content.decode()
        self.client.logout()
        home = self.client.get(reverse('home')).content.decode()
        self.assertIn('rgba(14, 28, 52', home)
        self.assertNotIn('rgba(14, 28, 52', working)
        self.assertIn('/static/img/church-interior.jpg', working)

    @override_settings(CHURCH_NAME='Test Church')
    def test_signed_in_pages_show_the_church_name_with_the_symbol(self):
        self.client.login(username='clerk', password='Pass12345!')
        html = self.client.get(DASHBOARDS['clerk']).content.decode()
        self.assertIn('Test Church', html)
        self.assertIn('logo-badge', html)

    def test_access_denied_page_has_the_background_photo(self):
        self.client.login(username='clerk', password='Pass12345!')
        self.assertContains(self.client.get(reverse('finance_home')), '/static/img/church-interior.jpg', status_code=403)

    def test_sign_in_page_still_reports_a_wrong_password(self):
        response = self.client.post(reverse('login'), {'username': 'clerk', 'password': 'wrong'})
        self.assertContains(response, 'Incorrect username or password')


class ChurchNameTests(TestCase):
    """The whole system carries the church's name, taken from churchms/church_details.py."""

    @classmethod
    def setUpTestData(cls):
        User.objects.create_user('clerk', password='Pass12345!', role='clerk')

    def test_the_church_is_called_seraphim_sda_church(self):
        from django.conf import settings
        self.assertEqual(settings.CHURCH_NAME, 'Seraphim SDA Church')

    def test_name_appears_on_public_and_signed_in_pages_and_no_old_name_is_left(self):
        pages = [self.client.get(reverse('home')), self.client.get(reverse('login'))]
        self.client.login(username='clerk', password='Pass12345!')
        pages += [self.client.get(DASHBOARDS['clerk']), self.client.get(reverse('member_list')),
                  self.client.get(reverse('member_create')), self.client.get(reverse('finance_home'))]   # last one: access denied
        for response in pages:
            html = response.content.decode()
            self.assertIn('Seraphim SDA Church', html)
            self.assertNotIn('Sample SDA', html)

    def test_page_titles_use_the_church_name(self):
        self.client.login(username='clerk', password='Pass12345!')
        html = self.client.get(DASHBOARDS['clerk']).content.decode()
        self.assertIn('<title>Clerk Dashboard | Seraphim SDA Church</title>', html)
        html = self.client.get(reverse('member_list')).content.decode()
        self.assertIn('<title>Members | Seraphim SDA Church</title>', html)

    def test_receipts_and_transfer_letters_carry_the_name(self):
        from finance.models import Category, Contribution
        from members.models import Member, Transfer
        member = Member.objects.create(first_name='Grace', last_name='Mwangi', gender='F', phone='0711000001')
        gift = Contribution.objects.create(member=member, category=Category.objects.get(code='TITHE'), amount=500)
        transfer = Transfer.objects.create(member=member, direction='out', church='Other SDA Church, Mombasa')
        User.objects.create_user('treasurer', password='Pass12345!', role='treasurer')
        self.client.login(username='treasurer', password='Pass12345!')
        self.assertContains(self.client.get(reverse('contribution_detail', args=[gift.pk])), 'Seraphim SDA Church')
        self.client.logout()
        self.client.login(username='clerk', password='Pass12345!')
        letter = self.client.get(reverse('transfer_letter', args=[transfer.pk]))
        self.assertContains(letter, 'Seraphim SDA Church')
        self.assertNotContains(letter, 'Sample SDA')
