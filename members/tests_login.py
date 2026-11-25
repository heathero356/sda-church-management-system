from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from audit.models import AuditEntry

from .models import Member

PW = 'Pass12345!'


class CreateLoginTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for role in ['clerk', 'treasurer', 'pastor', 'admin', 'member']:
            User.objects.create_user(role, password=PW, role=role)
        cls.grace = Member.objects.create(first_name='Grace', last_name='Mwangi', gender='F', phone='0711000001',
                                          email='grace@example.com')

    def login(self, role):
        self.client.logout()
        self.client.login(username=role, password=PW)

    def create(self, member=None):
        return self.client.post(reverse('member_create_login', args=[(member or self.grace).pk]))

    def test_clerk_creates_a_linked_member_login(self):
        self.login('clerk')
        response = self.create()
        self.assertEqual(response.status_code, 200)
        self.grace.refresh_from_db()
        account = self.grace.user
        self.assertIsNotNone(account)
        self.assertEqual((account.role, account.email, account.first_name, account.must_change_password),
                         ('member', 'grace@example.com', 'Grace', True))
        self.assertEqual(account.username, self.grace.member_number.lower())
        self.assertContains(response, account.username)
        temporary = response.context['temporary']
        self.assertEqual(len(temporary), 10)
        self.assertTrue(account.check_password(temporary))

    def test_new_login_can_sign_in_and_must_change_password_then_sees_their_own_records(self):
        self.login('clerk')
        response = self.create()
        account, temporary = self.grace.__class__.objects.get(pk=self.grace.pk).user, response.context['temporary']
        self.client.logout()
        self.client.post(reverse('login'), {'username': account.username, 'password': temporary})
        self.assertRedirects(self.client.get(reverse('my_profile')), reverse('password_change'), fetch_redirect_response=False)
        self.client.post(reverse('password_change'), {'old_password': temporary, 'new_password1': 'Fresh-pass-2026!', 'new_password2': 'Fresh-pass-2026!'})
        self.assertContains(self.client.get(reverse('my_profile')), 'Grace')

    def test_only_the_clerk_can_create_logins(self):
        for role in ['treasurer', 'pastor', 'admin', 'member']:
            self.login(role)
            self.assertEqual(self.create().status_code, 403, role)
        self.grace.refresh_from_db()
        self.assertIsNone(self.grace.user)

    def test_cannot_create_twice_or_for_former_members(self):
        self.login('clerk')
        self.create()
        users = User.objects.count()
        self.assertEqual(self.create().status_code, 302)
        self.assertEqual(User.objects.count(), users)
        gone = Member.objects.create(first_name='Old', last_name='Timer', gender='M', phone='0722000009', status='transferred')
        self.assertEqual(self.create(gone).status_code, 302)
        gone.refresh_from_db()
        self.assertIsNone(gone.user)

    def test_username_clash_gets_a_number(self):
        taken = self.grace.member_number.lower()
        User.objects.create_user(taken, password=PW)
        self.login('clerk')
        self.create()
        self.grace.refresh_from_db()
        self.assertEqual(self.grace.user.username, taken + '2')

    def test_needs_post_and_is_audited_without_the_password(self):
        self.login('clerk')
        self.assertEqual(self.client.get(reverse('member_create_login', args=[self.grace.pk])).status_code, 405)
        response = self.create()
        entry = AuditEntry.objects.get(action='login created')
        self.assertNotIn(response.context['temporary'], f'{entry.detail}{entry.target_label}')

    def test_button_only_shows_for_the_clerk_when_there_is_no_login(self):
        self.login('clerk')
        self.assertContains(self.client.get(reverse('member_detail', args=[self.grace.pk])), 'Create login')
        self.login('pastor')
        self.assertNotContains(self.client.get(reverse('member_detail', args=[self.grace.pk])), 'Create login')
        self.login('clerk')
        self.create()
        self.assertNotContains(self.client.get(reverse('member_detail', args=[self.grace.pk])), 'Create login')

    def test_the_member_can_reset_their_own_password_by_email(self):
        from django.core import mail
        self.login('clerk')
        self.create()
        self.client.logout()
        self.client.post(reverse('password_reset'), {'email': 'grace@example.com'})
        self.assertEqual(len(mail.outbox), 1)
