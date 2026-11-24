import datetime
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from attendance.models import Session
from communications.models import Announcement
from finance.models import Category, Contribution
from members.models import Member

from .models import AuditEntry

PASSWORD = 'Pass12345!'


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        for role in ['member', 'clerk', 'treasurer', 'pastor', 'admin']:
            User.objects.create_user(role, password=PASSWORD, role=role)

    def login(self, name, password=PASSWORD):
        self.client.logout()
        return self.client.login(username=name, password=password)

    def entries(self, **filters):
        return AuditEntry.objects.filter(**filters)


class AuditRecordingTests(Base):
    def test_creating_a_member_through_the_site_is_logged_with_the_number_not_the_name(self):
        self.login('clerk')
        self.client.post(reverse('member_create'), {
            'first_name': 'Grace', 'last_name': 'Mwangi', 'gender': 'F', 'marital_status': 'single',
            'phone': '0712345678', 'joined_date': '2025-01-05'})
        entry = self.entries(action='created', target_type='Member').get()
        self.assertEqual((entry.username, entry.target_label), ('clerk', Member.objects.get().member_number))
        self.assertNotIn('Grace', f'{entry.target_label}{entry.detail}')

    def test_edit_logs_field_names_only(self):
        m = Member.objects.create(first_name='Grace', last_name='Mwangi', gender='F', phone='0712345678')
        self.login('clerk')
        m.residence = 'Karen'
        m.phone = '0722000000'
        m.save()
        entry = self.entries(action='changed', target_type='Member').get()
        self.assertEqual(entry.detail, 'fields: phone, residence')
        self.assertNotIn('Karen', entry.detail)
        self.assertNotIn('0722', entry.detail)

    def test_saving_without_changes_logs_nothing_extra(self):
        m = Member.objects.create(first_name='A', last_name='B', gender='F', phone='0712345678')
        before = AuditEntry.objects.count()
        m.save()
        self.assertEqual(AuditEntry.objects.count(), before)

    def test_voiding_a_gift_is_logged_without_amount_or_name(self):
        m = Member.objects.create(first_name='Grace', last_name='Mwangi', gender='F', phone='0712345678')
        gift = Contribution.objects.create(member=m, category=Category.objects.first(), amount=Decimal('12345.00'))
        self.login('treasurer')
        gift.void(User.objects.get(username='treasurer'), 'wrong amount')
        entry = self.entries(action='voided').get()
        self.assertEqual(entry.target_label, gift.receipt_number)
        text = f'{entry.target_label}{entry.detail}{entry.target_type}'
        for secret in ('12345', 'Grace', 'Mwangi', 'wrong amount'):
            self.assertNotIn(secret, text)

    def test_approving_a_register_and_publishing_are_named(self):
        s = Session.objects.create(date=datetime.date(2026, 5, 2))
        s.finalised = True
        s.save()
        self.assertTrue(self.entries(action='approved', target_type='Attendance register').exists())
        a = Announcement.objects.create(title='Camp', body='x')
        a.is_published = True
        a.save()
        self.assertTrue(self.entries(action='published').exists())

    def test_role_change_is_logged(self):
        u = User.objects.get(username='member')
        u.role = 'clerk'
        u.save()
        self.assertTrue(self.entries(action='role changed', target_label='member').exists())

    def test_login_logout_and_failed_login(self):
        self.client.post(reverse('login'), {'username': 'pastor', 'password': PASSWORD})
        self.assertTrue(self.entries(action='login', username='pastor').exists())
        self.client.post(reverse('logout'))
        self.assertTrue(self.entries(action='logout', username='pastor').exists())
        self.client.post(reverse('login'), {'username': 'pastor', 'password': 'wrong'})
        self.assertTrue(self.entries(action='login failed', target_label='pastor').exists())

    def test_wrong_password_is_never_stored(self):
        self.client.post(reverse('login'), {'username': 'pastor', 'password': 'SecretGuess99'})
        for e in AuditEntry.objects.all():
            self.assertNotIn('SecretGuess99', f'{e.target_label}{e.detail}{e.username}')

    def test_actor_is_recorded_for_site_actions_and_blank_for_system(self):
        Member.objects.create(first_name='A', last_name='B', gender='F', phone='0712345678')   # no request: system
        self.assertEqual(self.entries(action='created', target_type='Member').get().username, '')


class AuditPageTests(Base):
    def test_only_the_administrator_can_open_it(self):
        for name, code in [('admin', 200), ('pastor', 403), ('clerk', 403), ('treasurer', 403), ('member', 403)]:
            self.login(name)
            self.assertEqual(self.client.get(reverse('audit_log')).status_code, code, name)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('audit_log')).status_code, 302)

    def test_filters(self):
        AuditEntry.objects.create(username='clerk', action='created', target_type='Member', target_label='SDA-0001')
        AuditEntry.objects.create(username='pastor', action='published', target_type='Announcement', target_label='Camp')
        self.login('admin')
        page = self.client.get(reverse('audit_log'), {'action': 'published'})
        self.assertEqual([e.username for e in page.context['page_obj']], ['pastor'])
        page = self.client.get(reverse('audit_log'), {'user': 'cler'})
        self.assertEqual([e.action for e in page.context['page_obj'] if e.username == 'clerk'], ['created'])
        self.assertEqual(self.client.get(reverse('audit_log'), {'from': 'not-a-date'}).status_code, 200)

    def test_admin_sees_no_member_names_or_amounts_in_the_log(self):
        m = Member.objects.create(first_name='Grace', last_name='Mwangi', gender='F', phone='0712345678')
        Contribution.objects.create(member=m, category=Category.objects.first(), amount=Decimal('98765.00'))
        self.login('admin')
        page = self.client.get(reverse('audit_log'))
        for secret in ('Grace', 'Mwangi', '98765', '0712345678'):
            self.assertNotContains(page, secret)

    def test_log_entries_cannot_be_added_changed_or_deleted_in_the_django_admin(self):
        e = AuditEntry.objects.create(username='x', action='created')
        su = User.objects.create_superuser('boss', password=PASSWORD)
        self.client.force_login(su)
        self.assertEqual(self.client.get('/admin/audit/auditentry/add/').status_code, 403)
        self.assertEqual(self.client.post(f'/admin/audit/auditentry/{e.pk}/delete/', {'post': 'yes'}).status_code, 403)
        self.assertTrue(AuditEntry.objects.filter(pk=e.pk).exists())


class PasswordTests(Base):
    def reset(self, name='member'):
        self.login('admin')
        target = User.objects.get(username=name)
        return target, self.client.post(reverse('reset_password', args=[target.pk]))

    def test_only_the_administrator_can_reset(self):
        target = User.objects.get(username='member')
        for name in ('pastor', 'clerk', 'treasurer', 'member'):
            self.login(name)
            self.assertEqual(self.client.post(reverse('reset_password', args=[target.pk])).status_code, 403, name)
            self.assertEqual(self.client.get(reverse('user_list')).status_code, 403, name)
        self.login('admin')
        self.assertEqual(self.client.get(reverse('user_list')).status_code, 200)
        self.assertEqual(self.client.get(reverse('reset_password', args=[target.pk])).status_code, 405)

    def test_reset_gives_a_working_temporary_password_and_logs_it(self):
        target, response = self.reset()
        temporary = response.context['temporary']
        target.refresh_from_db()
        self.assertTrue(target.must_change_password)
        self.assertTrue(target.check_password(temporary))
        self.assertFalse(target.check_password(PASSWORD))
        self.assertTrue(AuditEntry.objects.filter(action='password reset', target_label='member', username='admin').exists())
        self.assertFalse(AuditEntry.objects.filter(detail__contains=temporary).exists())     # never in the log
        self.assertFalse(AuditEntry.objects.filter(target_label__contains=temporary).exists())

    def test_person_must_change_it_before_anything_else(self):
        target, response = self.reset()
        self.login('member', response.context['temporary'])
        for url in ('home', 'announcement_list', 'dashboard_member'):
            reply = self.client.get(reverse(url))
            self.assertRedirects(reply, reverse('password_change'), fetch_redirect_response=False, msg_prefix=url)
        self.assertEqual(self.client.get(reverse('password_change')).status_code, 200)

    def test_changing_it_frees_the_account(self):
        target, response = self.reset()
        temporary = response.context['temporary']
        self.login('member', temporary)
        reply = self.client.post(reverse('password_change'), {
            'old_password': temporary, 'new_password1': 'Brand-new-Pass-77', 'new_password2': 'Brand-new-Pass-77'})
        self.assertEqual(reply.status_code, 302)
        target.refresh_from_db()
        self.assertFalse(target.must_change_password)
        self.assertEqual(self.client.get(reverse('dashboard_member')).status_code, 200)
        self.assertTrue(AuditEntry.objects.filter(action='password changed', username='member').exists())
        self.assertTrue(self.login('member', 'Brand-new-Pass-77'))

    def test_a_weak_new_password_is_refused_and_the_block_stays(self):
        target, response = self.reset()
        temporary = response.context['temporary']
        self.login('member', temporary)
        reply = self.client.post(reverse('password_change'), {
            'old_password': temporary, 'new_password1': '12345678', 'new_password2': '12345678'})
        self.assertEqual(reply.status_code, 200)
        target.refresh_from_db()
        self.assertTrue(target.must_change_password)

    def test_ordinary_change_works_for_anyone_signed_in(self):
        self.login('clerk')
        reply = self.client.post(reverse('password_change'), {
            'old_password': PASSWORD, 'new_password1': 'Another-Pass-4242', 'new_password2': 'Another-Pass-4242'})
        self.assertEqual(reply.status_code, 302)
        self.assertTrue(self.login('clerk', 'Another-Pass-4242'))

    def test_forced_user_can_still_sign_out(self):
        target, response = self.reset()
        self.login('member', response.context['temporary'])
        self.assertEqual(self.client.post(reverse('logout')).status_code, 302)

    def test_admin_dashboard_links(self):
        self.login('admin')
        page = self.client.get(reverse('dashboard_admin'))
        self.assertContains(page, reverse('audit_log'))
        self.assertContains(page, reverse('user_list'))
