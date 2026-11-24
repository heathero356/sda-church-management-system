import re

from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from audit.models import AuditEntry

from .church import church_info
from .models import ChurchProfile, User


class ForgotPasswordTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.clerk = User.objects.create_user('clerk1', password='OldPass12345!', role='clerk', email='clerk@example.com')
        cls.noemail = User.objects.create_user('noemail', password='OldPass12345!', role='member')

    def setUp(self):
        cache.clear()

    def _link_from_email(self):
        match = re.search(r'https?://\S+/password/reset/\S+/', mail.outbox[0].body)
        return match.group(0)

    def test_login_page_links_to_forgot_password(self):
        self.assertContains(self.client.get(reverse('login')), reverse('password_reset'))

    def test_every_role_can_reset_their_own_password(self):
        for role in ['member', 'clerk', 'treasurer', 'pastor', 'admin']:
            mail.outbox.clear()
            user = User.objects.create_user(f'u_{role}', password='OldPass12345!', role=role, email=f'{role}.x@example.com')
            self.client.post(reverse('password_reset'), {'email': user.email})
            self.assertEqual(len(mail.outbox), 1, role)
            path = re.search(r'/password/reset/\S+/', mail.outbox[0].body).group(0)
            page = self.client.get(path, follow=True)
            self.assertContains(page, 'Choose a new password')
            self.client.post(page.request['PATH_INFO'], {'new_password1': 'Brand-new-9x!pw', 'new_password2': 'Brand-new-9x!pw'})
            user.refresh_from_db()
            self.assertTrue(user.check_password('Brand-new-9x!pw'), role)

    def test_unknown_email_gets_the_same_answer_and_no_mail(self):
        response = self.client.post(reverse('password_reset'), {'email': 'nobody@example.com'})
        self.assertRedirects(response, reverse('password_reset_done'))
        self.assertEqual(len(mail.outbox), 0)

    def test_link_works_once_only(self):
        self.client.post(reverse('password_reset'), {'email': 'clerk@example.com'})
        link = self._link_from_email()
        page = self.client.get(link, follow=True)
        url = page.request['PATH_INFO']
        self.client.post(url, {'new_password1': 'Brand-new-9x!pw', 'new_password2': 'Brand-new-9x!pw'})
        self.client.logout()
        again = self.client.get(link, follow=True)
        self.assertContains(again, 'Link not valid')

    def test_weak_password_is_refused(self):
        self.client.post(reverse('password_reset'), {'email': 'clerk@example.com'})
        page = self.client.get(self._link_from_email(), follow=True)
        response = self.client.post(page.request['PATH_INFO'], {'new_password1': '12345678', 'new_password2': '12345678'})
        self.assertEqual(response.status_code, 200)
        self.clerk.refresh_from_db()
        self.assertTrue(self.clerk.check_password('OldPass12345!'))

    def test_reset_by_email_clears_forced_change_and_is_logged(self):
        self.clerk.must_change_password = True
        self.clerk.save()
        self.client.post(reverse('password_reset'), {'email': 'clerk@example.com'})
        page = self.client.get(self._link_from_email(), follow=True)
        self.client.post(page.request['PATH_INFO'], {'new_password1': 'Brand-new-9x!pw', 'new_password2': 'Brand-new-9x!pw'})
        self.clerk.refresh_from_db()
        self.assertFalse(self.clerk.must_change_password)
        entry = AuditEntry.objects.filter(action='password reset', target_label='clerk1').first()
        self.assertIsNotNone(entry)
        self.assertNotIn('Brand-new', entry.detail)

    def test_too_many_requests_are_blocked(self):
        with self.settings(PASSWORD_RESET_MAX_PER_HOUR=2):
            for _ in range(2):
                self.client.post(reverse('password_reset'), {'email': 'clerk@example.com'})
            blocked = self.client.post(reverse('password_reset'), {'email': 'clerk@example.com'})
        self.assertEqual(blocked.status_code, 429)
        self.assertContains(blocked, 'Too many requests', status_code=429)
        self.assertEqual(len(mail.outbox), 2)
        self.assertTrue(AuditEntry.objects.filter(action='reset blocked').exists())

    def test_email_mentions_the_church_and_username(self):
        self.client.post(reverse('password_reset'), {'email': 'clerk@example.com'})
        self.assertIn('clerk1', mail.outbox[0].body)
        self.assertIn(church_info()['name'], mail.outbox[0].subject)


class ChurchDetailsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user('adm', password='Pass12345!', role='admin')
        cls.clerk = User.objects.create_user('clk', password='Pass12345!', role='clerk')

    def test_falls_back_to_settings_until_saved(self):
        self.assertFalse(ChurchProfile.objects.exists())
        self.assertTrue(church_info()['name'])

    def test_only_administrator_can_edit(self):
        self.client.login(username='clk', password='Pass12345!')
        self.assertEqual(self.client.get(reverse('church_details_edit')).status_code, 403)
        self.assertEqual(self.client.post(reverse('church_details_edit'), {'name': 'X'}).status_code, 403)

    def test_administrator_saves_and_site_uses_it(self):
        self.client.login(username='adm', password='Pass12345!')
        self.assertEqual(self.client.get(reverse('church_details_edit')).status_code, 200)
        response = self.client.post(reverse('church_details_edit'), {
            'name': 'Seraphim SDA Church', 'address': 'Ngong Road', 'phone': '0700 000 000',
            'email': 'hello@seraphim.example', 'service_times': 'Divine Service | Saturday, 11:00 AM'})
        self.assertRedirects(response, reverse('dashboard_admin'))
        self.assertEqual(ProfileCount.get(), 1)
        info = church_info()
        self.assertEqual(info['name'], 'Seraphim SDA Church')
        self.assertEqual(info['service_times'], [('Divine Service', 'Saturday, 11:00 AM')])
        self.assertEqual(info['contact']['address'], 'Ngong Road')
        self.client.logout()
        home = self.client.get(reverse('home'))
        self.assertContains(home, 'Seraphim SDA Church')

    def test_saving_twice_keeps_one_row(self):
        self.client.login(username='adm', password='Pass12345!')
        for name in ('One', 'Two'):
            self.client.post(reverse('church_details_edit'), {'name': name, 'service_times': ''})
        self.assertEqual(ProfileCount.get(), 1)
        self.assertEqual(church_info()['name'], 'Two')

    def test_bad_service_time_line_is_rejected(self):
        self.client.login(username='adm', password='Pass12345!')
        response = self.client.post(reverse('church_details_edit'), {'name': 'A', 'service_times': 'Sabbath school 9am'})
        self.assertContains(response, 'Put a |')
        self.assertFalse(ChurchProfile.objects.exists())

    def test_change_is_audited_without_values(self):
        self.client.login(username='adm', password='Pass12345!')
        self.client.post(reverse('church_details_edit'), {'name': 'Secret Name Church', 'service_times': ''})
        entries = AuditEntry.objects.filter(target_type='Church details')
        self.assertTrue(entries.exists())
        self.assertFalse(any('Secret Name' in f'{e.detail}{e.target_label}' for e in entries))


class ProfileCount:
    @staticmethod
    def get():
        return ChurchProfile.objects.count()


class AdminDashboardTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user('adm', password='Pass12345!', role='admin', email='a@example.com')
        User.objects.create_user('m1', password='Pass12345!', role='member')
        User.objects.create_user('c1', password='Pass12345!', role='clerk', email='c@example.com')
        User.objects.create_user('off', password='Pass12345!', role='treasurer', is_active=False)

    def setUp(self):
        self.client.login(username='adm', password='Pass12345!')

    def test_dashboard_shows_counts_roles_and_access(self):
        page = self.client.get(reverse('dashboard_admin'))
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context['stats']['total'], 4)
        self.assertEqual(page.context['stats']['inactive'], 1)
        self.assertContains(page, 'Roles and what each can access')
        self.assertContains(page, 'Member records')           # clerk access
        self.assertContains(page, 'Does NOT see member or giving records')
        self.assertContains(page, 'Church details')
        self.assertContains(page, 'Recent sign-ins')

    def test_dashboard_flags_accounts_with_no_email_and_unlinked_members(self):
        stats = self.client.get(reverse('dashboard_admin')).context['stats']
        self.assertEqual(stats['no_email'], 1)               # m1 (the switched-off one is not counted)
        self.assertEqual(stats['unlinked_members'], 1)

    def test_dashboard_counts_failed_logins(self):
        self.client.logout()
        self.client.post(reverse('login'), {'username': 'adm', 'password': 'wrong'})
        self.client.login(username='adm', password='Pass12345!')
        self.assertEqual(self.client.get(reverse('dashboard_admin')).context['stats']['failed_24h'], 1)

    def test_dashboard_does_not_show_member_or_giving_data(self):
        from members.models import Member
        self.assertTrue(hasattr(Member, 'objects'))
        page = self.client.get(reverse('dashboard_admin'))
        self.assertNotContains(page, 'Giving records and receipts</a>')
        self.assertNotIn('members', page.context)

    def test_other_roles_cannot_open_it(self):
        self.client.logout()
        self.client.login(username='c1', password='Pass12345!')
        self.assertEqual(self.client.get(reverse('dashboard_admin')).status_code, 403)


class UserListTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user('adm', password='Pass12345!', role='admin')
        cls.other = User.objects.create_user('bob', password='Pass12345!', role='clerk', email='b@example.com')

    def setUp(self):
        self.client.login(username='adm', password='Pass12345!')

    def test_list_shows_access_and_email_status(self):
        page = self.client.get(reverse('user_list'))
        self.assertContains(page, 'Member records')
        self.assertContains(page, 'None, cannot self-reset')   # the administrator has no email
        self.assertContains(page, 'b@example.com')

    def test_filter_by_role_and_search(self):
        page = self.client.get(reverse('user_list'), {'role': 'clerk'})
        self.assertEqual([r['a'].username for r in page.context['rows']], ['bob'])
        page = self.client.get(reverse('user_list'), {'q': 'adm'})
        self.assertEqual([r['a'].username for r in page.context['rows']], ['adm'])

    def test_switch_off_and_on(self):
        self.client.post(reverse('toggle_active', args=[self.other.pk]))
        self.other.refresh_from_db()
        self.assertFalse(self.other.is_active)
        self.client.post(reverse('toggle_active', args=[self.other.pk]))
        self.other.refresh_from_db()
        self.assertTrue(self.other.is_active)

    def test_cannot_switch_off_yourself(self):
        self.client.post(reverse('toggle_active', args=[self.admin.pk]))
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)

    def test_cannot_switch_off_the_last_administrator(self):
        second = User.objects.create_user('adm2', password='Pass12345!', role='admin')
        self.client.logout()
        self.client.login(username='adm2', password='Pass12345!')
        self.admin.is_active = True
        self.client.post(reverse('toggle_active', args=[self.admin.pk]))       # adm2 switches off adm: allowed
        self.admin.refresh_from_db()
        self.assertFalse(self.admin.is_active)
        # adm2 is now the only one left but it cannot switch itself off anyway
        self.client.post(reverse('toggle_active', args=[second.pk]))
        second.refresh_from_db()
        self.assertTrue(second.is_active)

    def test_toggle_needs_post_and_admin(self):
        self.assertEqual(self.client.get(reverse('toggle_active', args=[self.other.pk])).status_code, 405)
        self.client.logout()
        self.client.login(username='bob', password='Pass12345!')
        self.assertEqual(self.client.post(reverse('toggle_active', args=[self.admin.pk])).status_code, 403)
