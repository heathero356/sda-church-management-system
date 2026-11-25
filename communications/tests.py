import datetime
import json
import urllib.error
from unittest import mock

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from members.models import Department, Member

from . import notify, sms
from .forms import EventForm
from .models import Announcement, Event, EventRegistration, Notification

PASSWORD = 'Pass12345!'


def make_member(first, phone, email='', user=None, **extra):
    return Member.objects.create(first_name=first, last_name='Test', gender='F', phone=phone, email=email,
                                 joined_date=datetime.date(2020, 1, 1), user=user, **extra)


def soon(days=7):
    return timezone.now() + datetime.timedelta(days=days)


def form_time(moment):
    return timezone.localtime(moment).strftime('%Y-%m-%dT%H:%M')


class FakeResponse:
    def __init__(self, payload):
        self.body = json.dumps(payload).encode()

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def at_reply(code, status='Success'):
    return {'SMSMessageData': {'Message': 'Sent to 1/1', 'Recipients': [
        {'statusCode': code, 'number': '+254711000001', 'status': status, 'cost': 'KES 0.80'}]}}


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        for role in ['clerk', 'treasurer', 'pastor', 'admin']:
            User.objects.create_user(role, password=PASSWORD, role=role)
        cls.youth = Department.objects.get(name='Youth Ministry')
        cls.alice_user = User.objects.create_user('alice', password=PASSWORD, role='member')
        cls.bob_user = User.objects.create_user('bob', password=PASSWORD, role='member')
        cls.alice = make_member('Alice', '0711000001', 'alice@example.com', user=cls.alice_user)
        cls.bob = make_member('Bob', '0711000002', '', user=cls.bob_user)
        cls.bob.departments.add(cls.youth)

    def login(self, name):
        self.client.logout()
        self.client.login(username=name, password=PASSWORD)


# ---------------------------------------------------------------- announcements

class AnnouncementTests(Base):
    def draft(self, **extra):
        data = dict(title='Camp meeting', body='Camp starts on Friday.')
        data.update(extra)
        return Announcement.objects.create(**data)

    def titles(self, name):
        self.login(name)
        return [a.title for a in self.client.get(reverse('announcement_list')).context['page_obj']]

    def test_anonymous_goes_to_login(self):
        self.assertEqual(self.client.get(reverse('announcement_list')).status_code, 302)

    def test_pastor_creates_a_draft_that_members_cannot_see(self):
        self.login('pastor')
        response = self.client.post(reverse('announcement_create'), {'title': 'Welcome', 'body': 'Hello all', 'department': ''})
        a = Announcement.objects.get()
        self.assertRedirects(response, reverse('announcement_detail', args=[a.pk]))
        self.assertEqual((a.is_published, a.created_by.username), (False, 'pastor'))
        self.assertEqual(self.titles('alice'), [])
        self.assertEqual(self.client.get(reverse('announcement_detail', args=[a.pk])).status_code, 404)
        self.assertEqual(self.titles('pastor'), ['Welcome'])           # the Pastor sees drafts

    def test_publishing_makes_it_readable_and_records_who(self):
        a = self.draft()
        self.login('pastor')
        self.client.post(reverse('announcement_publish', args=[a.pk]))
        a.refresh_from_db()
        self.assertTrue(a.is_published)
        self.assertEqual(a.published_by.username, 'pastor')
        for name in ('alice', 'clerk', 'treasurer', 'admin'):
            self.assertEqual(self.titles(name), ['Camp meeting'], name)

    def test_withdrawing_hides_it_again(self):
        a = self.draft(is_published=True, published_at=timezone.now())
        self.login('pastor')
        self.client.post(reverse('announcement_unpublish', args=[a.pk]))
        self.assertEqual(self.titles('alice'), [])

    def test_expired_announcements_are_hidden_from_members(self):
        self.draft(is_published=True, expires_on=timezone.localdate() - datetime.timedelta(days=1))
        self.draft(title='Still on', is_published=True, expires_on=timezone.localdate())
        self.assertEqual(self.titles('alice'), ['Still on'])

    def test_department_announcements_reach_only_that_department(self):
        self.draft(title='Youth only', is_published=True, department=self.youth)
        self.assertEqual(self.titles('bob'), ['Youth only'])
        self.assertEqual(self.titles('alice'), [])
        self.assertEqual(self.titles('clerk'), [])
        self.assertEqual(self.titles('pastor'), ['Youth only'])

    def test_member_cannot_open_an_announcement_for_another_department(self):
        a = self.draft(is_published=True, department=self.youth)
        self.login('alice')
        self.assertEqual(self.client.get(reverse('announcement_detail', args=[a.pk])).status_code, 404)

    def test_only_the_pastor_can_manage_announcements(self):
        a = self.draft()
        urls = [('get', reverse('announcement_create')), ('get', reverse('announcement_edit', args=[a.pk])),
                ('post', reverse('announcement_publish', args=[a.pk])),
                ('post', reverse('announcement_unpublish', args=[a.pk]))]
        for name in ('clerk', 'treasurer', 'admin', 'alice'):
            self.login(name)
            for method, url in urls:
                self.assertEqual(getattr(self.client, method)(url).status_code, 403, f'{name} {url}')
        a.refresh_from_db()
        self.assertFalse(a.is_published)

    def test_a_published_announcement_cannot_be_edited_until_withdrawn(self):
        a = self.draft(is_published=True)
        self.login('pastor')
        response = self.client.post(reverse('announcement_edit', args=[a.pk]), {'title': 'Changed', 'body': 'x'})
        self.assertRedirects(response, reverse('announcement_detail', args=[a.pk]))
        a.refresh_from_db()
        self.assertEqual(a.title, 'Camp meeting')

    def test_draft_can_be_edited(self):
        a = self.draft()
        self.login('pastor')
        self.client.post(reverse('announcement_edit', args=[a.pk]), {'title': 'Changed', 'body': 'New text', 'department': ''})
        a.refresh_from_db()
        self.assertEqual((a.title, a.body), ('Changed', 'New text'))

    def test_cannot_publish_twice(self):
        a = self.draft()
        self.login('pastor')
        self.client.post(reverse('announcement_publish', args=[a.pk]), {'send_email': 'on'})
        self.client.post(reverse('announcement_publish', args=[a.pk]), {'send_email': 'on'})
        self.assertEqual(len(mail.outbox), 1)


# ---------------------------------------------------------------- sending

class SendingTests(Base):
    def test_email_goes_to_members_with_an_address_and_is_logged(self):
        a = Announcement.objects.create(title='News', body='Body text')
        self.login('pastor')
        self.client.post(reverse('announcement_publish', args=[a.pk]), {'send_email': 'on'})
        self.assertEqual([m.to for m in mail.outbox], [['alice@example.com']])
        self.assertIn('News', mail.outbox[0].subject)
        self.assertIn('Body text', mail.outbox[0].body)
        log = Notification.objects.get()
        self.assertEqual((log.member, log.channel, log.status, log.announcement), (self.alice, 'email', 'sent', a))

    def test_transferred_and_deceased_members_are_not_contacted(self):
        make_member('Gone', '0711000009', 'gone@example.com', status='transferred')
        make_member('Late', '0711000008', 'late@example.com', status='deceased')
        summary = notify.send_to_members(notify.audience_members(), 'S', 'T', 'T', ['email'])
        self.assertEqual(summary['email_sent'], 1)

    def test_department_audience_is_respected(self):
        make_member('Eve', '0711000007', 'eve@example.com').departments.add(self.youth)
        members = notify.audience_members(self.youth)
        self.assertEqual({m.first_name for m in members}, {'Bob', 'Eve'})

    def test_a_mail_problem_is_logged_and_does_not_stop_the_rest(self):
        make_member('Eve', '0711000007', 'eve@example.com')
        with mock.patch('communications.notify.send_mail', side_effect=[Exception('SMTP down'), 1]):
            summary = notify.send_to_members(notify.audience_members(), 'S', 'T', 'T', ['email'])
        self.assertEqual((summary['email_sent'], summary['email_failed']), (1, 1))
        failed = Notification.objects.get(status='failed')
        self.assertIn('SMTP down', failed.detail)

    def test_sms_uses_the_phone_number_in_international_form(self):
        with self.assertLogs('communications.sms', level='WARNING') as logs:
            summary = notify.send_to_members(notify.audience_members(), 'S', 'T', 'Short text', ['sms'])
        self.assertEqual(summary['sms_sent'], 2)
        self.assertTrue(any('+254711000001' in line for line in logs.output))
        self.assertEqual(set(Notification.objects.values_list('destination', flat=True)), {'+254711000001', '+254711000002'})

    def test_numbers_that_are_not_kenyan_mobiles_are_skipped(self):
        make_member('Abroad', '+14155550100')
        with self.assertLogs('communications.sms', level='WARNING'):
            summary = notify.send_to_members(notify.audience_members(), 'S', 'T', 'T', ['sms'])
        self.assertEqual((summary['sms_sent'], summary['no_phone']), (2, 1))

    def test_members_without_an_email_are_counted_not_failed(self):
        summary = notify.send_to_members(notify.audience_members(), 'S', 'T', 'T', ['email'])
        self.assertEqual((summary['email_sent'], summary['no_email'], summary['email_failed']), (1, 1, 0))
        self.assertIn('without an email', notify.describe(summary))

    def test_publishing_with_both_channels_reports_the_result(self):
        a = Announcement.objects.create(title='News', body='Body')
        self.login('pastor')
        with self.assertLogs('communications.sms', level='WARNING'):
            response = self.client.post(reverse('announcement_publish', args=[a.pk]),
                                        {'send_email': 'on', 'send_sms': 'on'}, follow=True)
        text = ' '.join(str(m) for m in response.context['messages'])
        self.assertIn('1 email(s) sent', text)
        self.assertIn('2 SMS sent', text)
        self.assertEqual(Notification.objects.count(), 3)

    def test_shorten_and_event_message(self):
        self.assertEqual(len(notify.shorten('x ' * 200)), 160)
        self.assertEqual(notify.shorten('short   text'), 'short text')
        event = Event.objects.create(title='Revival', starts_at=soon(), location='Main hall')
        subject, email_text, sms_text = notify.event_message(event, 'Bring a friend')
        self.assertEqual(subject, 'Reminder: Revival')
        self.assertIn('Where: Main hall', email_text)
        self.assertIn('Bring a friend', email_text)
        self.assertLessEqual(len(sms_text), 160)


class SmsBackendTests(TestCase):
    def test_phone_numbers_become_international(self):
        self.assertEqual(sms.to_e164('0711000001'), '+254711000001')
        self.assertEqual(sms.to_e164('+254 711 000 001'), '+254711000001')
        self.assertEqual(sms.to_e164('711000001'), '+254711000001')
        self.assertIsNone(sms.to_e164('+14155550100'))
        self.assertIsNone(sms.to_e164('12'))

    def test_console_backend_sends_nothing(self):
        with self.assertLogs('communications.sms', level='WARNING'), mock.patch('urllib.request.urlopen') as net:
            ok, detail = sms.send_sms('+254711000001', 'Hello')
        self.assertTrue(ok)
        net.assert_not_called()

    @override_settings(SMS_BACKEND='africastalking', AFRICASTALKING_API_KEY='')
    def test_missing_api_key_is_reported(self):
        ok, detail = sms.send_sms('+254711000001', 'Hello')
        self.assertFalse(ok)
        self.assertIn('not set up', detail)

    @override_settings(SMS_BACKEND='africastalking', AFRICASTALKING_USERNAME='sandbox',
                       AFRICASTALKING_API_KEY='secret-key', AFRICASTALKING_SENDER_ID='SERAPHIM')
    def test_request_sent_to_africas_talking(self):
        with mock.patch('communications.sms.urllib.request.urlopen', return_value=FakeResponse(at_reply(101))) as net:
            ok, detail = sms.send_sms('+254711000001', 'Hello church')
        self.assertTrue(ok)
        request = net.call_args[0][0]
        self.assertIn('sandbox.africastalking.com', request.full_url)
        self.assertEqual(request.get_header('Apikey'), 'secret-key')
        body = request.data.decode()
        for part in ('username=sandbox', 'to=%2B254711000001', 'message=Hello+church', 'from=SERAPHIM'):
            self.assertIn(part, body)

    @override_settings(SMS_BACKEND='africastalking', AFRICASTALKING_USERNAME='seraphim', AFRICASTALKING_API_KEY='k')
    def test_live_address_is_used_for_a_real_account(self):
        with mock.patch('communications.sms.urllib.request.urlopen', return_value=FakeResponse(at_reply(100))) as net:
            sms.send_sms('+254711000001', 'Hi')
        self.assertNotIn('sandbox', net.call_args[0][0].full_url)

    @override_settings(SMS_BACKEND='africastalking', AFRICASTALKING_API_KEY='k')
    def test_a_refused_number_is_a_failure_with_the_reason(self):
        with mock.patch('communications.sms.urllib.request.urlopen',
                        return_value=FakeResponse(at_reply(403, 'InvalidPhoneNumber'))):
            ok, detail = sms.send_sms('+254711000001', 'Hi')
        self.assertEqual((ok, detail), (False, 'InvalidPhoneNumber'))

    @override_settings(SMS_BACKEND='africastalking', AFRICASTALKING_API_KEY='k')
    def test_network_and_server_problems_never_raise(self):
        cases = [urllib.error.HTTPError('u', 401, 'Unauthorized', {}, None), urllib.error.URLError('down'),
                 TimeoutError()]
        for error in cases:
            with mock.patch('communications.sms.urllib.request.urlopen', side_effect=error):
                ok, detail = sms.send_sms('+254711000001', 'Hi')
            self.assertFalse(ok, error)
        with mock.patch('communications.sms.urllib.request.urlopen', return_value=FakeResponse({'oops': 1})):
            self.assertFalse(sms.send_sms('+254711000001', 'Hi')[0])


class PingAfricaTests(TestCase):
    def reply(self, **extra):
        data = {'success': True, 'message': {'id': 'm-1', 'status': 'sent', 'recipient': '+254711000001', 'parts': 1},
                'credits_charged': 0.2, 'new_balance': 10, 'transaction_reference': 'T1'}
        data.update(extra)
        return FakeResponse(data)

    @override_settings(SMS_BACKEND='pingafrica', PING_AFRICA_API_KEY='')
    def test_missing_key_is_reported(self):
        ok, detail = sms.send_sms('+254711000001', 'Hi')
        self.assertFalse(ok)
        self.assertIn('not set up', detail)

    @override_settings(SMS_BACKEND='pingafrica', PING_AFRICA_API_KEY='tok123', PING_AFRICA_SENDER_ID='SERAPHIMCHURCH')
    def test_request_matches_the_ping_africa_api(self):
        with mock.patch('communications.sms.urllib.request.urlopen', return_value=self.reply()) as net:
            ok, detail = sms.send_sms('+254711000001', 'Hello church')
        self.assertTrue(ok)
        self.assertIn('m-1', detail)
        request = net.call_args[0][0]
        self.assertEqual(request.full_url, 'https://bulk.ping.africa/api/sms/send')
        self.assertEqual(request.get_method(), 'POST')
        self.assertEqual(request.get_header('Authorization'), 'Bearer tok123')
        body = json.loads(request.data.decode())
        self.assertEqual(body, {'recipient': '+254711000001', 'message': 'Hello church', 'sender_id': 'SERAPHIMCHU'})

    @override_settings(SMS_BACKEND='pingafrica', PING_AFRICA_API_KEY='k')
    def test_no_sender_id_means_the_default_one_is_used(self):
        with mock.patch('communications.sms.urllib.request.urlopen', return_value=self.reply()) as net:
            sms.send_sms('+254711000001', 'Hi')
        self.assertNotIn('sender_id', json.loads(net.call_args[0][0].data.decode()))

    @override_settings(SMS_BACKEND='pingafrica', PING_AFRICA_API_KEY='k')
    def test_errors_give_a_plain_reason_and_never_raise(self):
        for code, words in ((401, 'key'), (402, 'credits'), (422, 'not accepted'), (429, 'too many')):
            error = urllib.error.HTTPError('u', code, 'x', {}, None)
            with mock.patch('communications.sms.urllib.request.urlopen', side_effect=error):
                ok, detail = sms.send_sms('+254711000001', 'Hi')
            self.assertFalse(ok)
            self.assertIn(words, detail)
        for error in (urllib.error.URLError('down'), TimeoutError()):
            with mock.patch('communications.sms.urllib.request.urlopen', side_effect=error):
                self.assertFalse(sms.send_sms('+254711000001', 'Hi')[0])
        with mock.patch('communications.sms.urllib.request.urlopen', return_value=self.reply(success=False)):
            self.assertFalse(sms.send_sms('+254711000001', 'Hi')[0])

    @override_settings(SMS_BACKEND='pingafrica', PING_AFRICA_API_KEY='k')
    def test_balance(self):
        with mock.patch('communications.sms.urllib.request.urlopen', return_value=FakeResponse({'balance': 106.6})) as net:
            self.assertEqual(sms.ping_balance(), 106.6)
        self.assertTrue(net.call_args[0][0].full_url.endswith('/credits/balance'))
        with mock.patch('communications.sms.urllib.request.urlopen', side_effect=urllib.error.URLError('down')):
            self.assertIsNone(sms.ping_balance())

    def test_balance_is_none_when_not_using_ping_africa(self):
        self.assertIsNone(sms.ping_balance())


# ---------------------------------------------------------------- events

class EventTests(Base):
    def event(self, **extra):
        data = dict(title='Revival week', starts_at=soon(), location='Main hall')
        data.update(extra)
        return Event.objects.create(**data)

    def post_form(self, **extra):
        data = {'title': 'Youth rally', 'description': 'Come along', 'location': 'Hall', 'department': '',
                'starts_at': form_time(soon()), 'needs_registration': 'on', 'capacity': '', 'is_public': 'on'}
        data.update(extra)
        return data

    def test_pastor_creates_an_event(self):
        self.login('pastor')
        response = self.client.post(reverse('event_create'), self.post_form(capacity='30', department=self.youth.pk))
        e = Event.objects.get()
        self.assertRedirects(response, reverse('event_detail', args=[e.pk]))
        self.assertEqual((e.capacity, e.department, e.created_by.username), (30, self.youth, 'pastor'))

    def test_new_events_must_be_in_the_future(self):
        self.login('pastor')
        self.client.post(reverse('event_create'), self.post_form(starts_at=form_time(soon(-2))))
        self.assertEqual(Event.objects.count(), 0)

    def test_capacity_must_be_positive_and_not_below_registrations(self):
        self.assertFalse(EventForm({'title': 'x', 'starts_at': form_time(soon()), 'capacity': '0'}).is_valid())
        e = self.event(capacity=10)
        for member in (self.alice, self.bob):
            EventRegistration.objects.create(event=e, member=member)
        bad = EventForm({'title': 'x', 'starts_at': form_time(soon()), 'capacity': '1'}, instance=e)
        self.assertFalse(bad.is_valid())
        self.assertIn('capacity', bad.errors)

    def test_only_the_pastor_can_manage_events(self):
        e = self.event()
        urls = [('get', reverse('event_create')), ('get', reverse('event_edit', args=[e.pk])),
                ('post', reverse('event_cancel', args=[e.pk])), ('post', reverse('event_reminder', args=[e.pk]))]
        for name in ('clerk', 'treasurer', 'admin', 'alice'):
            self.login(name)
            for method, url in urls:
                self.assertEqual(getattr(self.client, method)(url).status_code, 403, f'{name} {url}')

    def test_upcoming_and_past_lists(self):
        self.event(title='Next week')
        self.event(title='Last month', starts_at=soon(-30))
        self.login('alice')
        names = lambda show: [e.title for e in self.client.get(reverse('event_list'), {'show': show}).context['page_obj']]
        self.assertEqual(names('upcoming'), ['Next week'])
        self.assertEqual(names('past'), ['Last month'])

    def test_member_registers_and_can_cancel(self):
        e = self.event()
        self.login('alice')
        self.client.post(reverse('event_register', args=[e.pk]))
        self.assertTrue(EventRegistration.objects.filter(event=e, member=self.alice).exists())
        self.assertContains(self.client.get(reverse('event_detail', args=[e.pk])), 'You are registered')
        self.client.post(reverse('event_unregister', args=[e.pk]))
        self.assertEqual(e.registrations.count(), 0)

    def test_registering_twice_makes_one_registration(self):
        e = self.event()
        self.login('alice')
        for _ in range(2):
            self.client.post(reverse('event_register', args=[e.pk]))
        self.assertEqual(e.registrations.count(), 1)

    def test_full_events_refuse_more_registrations(self):
        e = self.event(capacity=1)
        EventRegistration.objects.create(event=e, member=self.bob)
        self.login('alice')
        self.client.post(reverse('event_register', args=[e.pk]))
        self.assertEqual(e.registrations.count(), 1)
        self.assertContains(self.client.get(reverse('event_detail', args=[e.pk])), 'This event is full')

    def test_cancelled_past_and_no_registration_events_refuse_registrations(self):
        for extra in ({'is_cancelled': True}, {'starts_at': soon(-1)}, {'needs_registration': False}):
            e = self.event(**extra)
            self.login('alice')
            self.client.post(reverse('event_register', args=[e.pk]))
            self.assertEqual(e.registrations.count(), 0, extra)

    def test_a_login_not_linked_to_a_member_cannot_register_but_sees_why(self):
        e = self.event()
        self.login('clerk')
        self.client.post(reverse('event_register', args=[e.pk]))
        self.assertEqual(e.registrations.count(), 0)
        self.assertContains(self.client.get(reverse('event_detail', args=[e.pk])), 'not linked')

    def test_only_the_pastor_sees_who_registered(self):
        e = self.event()
        EventRegistration.objects.create(event=e, member=self.alice)
        self.login('pastor')
        self.assertContains(self.client.get(reverse('event_detail', args=[e.pk])), 'Who has registered')
        for name in ('bob', 'clerk', 'treasurer'):
            self.login(name)
            self.assertNotContains(self.client.get(reverse('event_detail', args=[e.pk])), 'Who has registered')

    def test_reminder_goes_only_to_registered_members(self):
        e = self.event()
        EventRegistration.objects.create(event=e, member=self.alice)
        self.login('pastor')
        self.client.post(reverse('event_reminder', args=[e.pk]), {'send_email': 'on', 'note': 'Bring a Bible'})
        self.assertEqual([m.to for m in mail.outbox], [['alice@example.com']])
        self.assertIn('Bring a Bible', mail.outbox[0].body)
        self.assertEqual(Notification.objects.get().event, e)

    def test_reminder_needs_a_channel_and_someone_registered(self):
        e = self.event()
        self.login('pastor')
        response = self.client.post(reverse('event_reminder', args=[e.pk]), {'send_email': 'on'}, follow=True)
        self.assertIn('Nobody has registered', ' '.join(str(m) for m in response.context['messages']))
        EventRegistration.objects.create(event=e, member=self.alice)
        response = self.client.post(reverse('event_reminder', args=[e.pk]), {}, follow=True)
        self.assertIn('Tick email, SMS or both', ' '.join(str(m) for m in response.context['messages']))
        self.assertEqual(len(mail.outbox), 0)

    def test_cancelling_an_event(self):
        e = self.event()
        self.login('pastor')
        self.client.post(reverse('event_cancel', args=[e.pk]))
        e.refresh_from_db()
        self.assertTrue(e.is_cancelled)

    def test_homepage_shows_only_upcoming_public_events(self):
        self.event(title='Shown')
        self.event(title='Private', is_public=False)
        self.event(title='Cancelled', is_cancelled=True)
        self.event(title='Old', starts_at=soon(-3))
        response = self.client.get(reverse('home'))
        self.assertEqual([e.title for e in response.context['events']], ['Shown'])
        self.assertContains(response, 'Coming up')

    def test_homepage_shows_at_most_three_events(self):
        for i in range(5):
            self.event(title=f'Event {i}', starts_at=soon(i + 1))
        self.assertEqual(len(self.client.get(reverse('home')).context['events']), 3)


class DashboardCardTests(Base):
    def test_everyone_signed_in_can_reach_announcements_and_events_from_their_dashboard(self):
        for name, dash in (('alice', 'dashboard_member'), ('clerk', 'dashboard_clerk'),
                           ('treasurer', 'dashboard_treasurer'), ('pastor', 'dashboard_pastor')):
            self.login(name)
            html = self.client.get(reverse(dash)).content.decode()
            self.assertIn(reverse('announcement_list'), html, name)
            self.assertIn(reverse('event_list'), html, name)


# ---------------------------------------------------------------- pinning, check-in, history

class PinningTests(Base):
    def test_pinned_announcement_comes_first_for_everyone(self):
        now = timezone.now()
        Announcement.objects.create(title='Old but pinned', body='x', is_published=True, published_at=now, is_pinned=True)
        Announcement.objects.create(title='Newest', body='x', is_published=True, published_at=now)
        self.login('alice')
        titles = [a.title for a in self.client.get(reverse('announcement_list')).context['page_obj']]
        self.assertEqual(titles, ['Old but pinned', 'Newest'])

    def test_pastor_can_pin_and_unpin(self):
        a = Announcement.objects.create(title='T', body='x')
        self.login('pastor')
        self.client.post(reverse('announcement_pin', args=[a.pk]))
        a.refresh_from_db()
        self.assertTrue(a.is_pinned)
        self.client.post(reverse('announcement_pin', args=[a.pk]))
        a.refresh_from_db()
        self.assertFalse(a.is_pinned)

    def test_only_the_pastor_can_pin(self):
        a = Announcement.objects.create(title='T', body='x', is_published=True, published_at=timezone.now())
        for name in ('alice', 'clerk', 'treasurer', 'admin'):
            self.login(name)
            self.assertEqual(self.client.post(reverse('announcement_pin', args=[a.pk])).status_code, 403, name)
        a.refresh_from_db()
        self.assertFalse(a.is_pinned)

    def test_pin_needs_post(self):
        a = Announcement.objects.create(title='T', body='x')
        self.login('pastor')
        self.assertEqual(self.client.get(reverse('announcement_pin', args=[a.pk])).status_code, 405)


class CheckInTests(Base):
    def setUp(self):
        self.event = Event.objects.create(title='Camp', starts_at=soon())
        self.reg = EventRegistration.objects.create(event=self.event, member=self.alice)

    def test_pastor_checks_in_and_undoes(self):
        self.login('pastor')
        url = reverse('event_checkin', args=[self.event.pk, self.reg.pk])
        self.client.post(url)
        self.reg.refresh_from_db()
        self.assertTrue(self.reg.attended)
        self.assertIsNotNone(self.reg.checked_in_at)
        self.client.post(url)
        self.reg.refresh_from_db()
        self.assertFalse(self.reg.attended)
        self.assertIsNone(self.reg.checked_in_at)

    def test_detail_shows_how_many_checked_in(self):
        self.reg.attended = True
        self.reg.save()
        self.login('pastor')
        self.assertContains(self.client.get(reverse('event_detail', args=[self.event.pk])), '1 of 1 checked in')

    def test_registration_must_belong_to_the_event(self):
        other = Event.objects.create(title='Other', starts_at=soon(9))
        self.login('pastor')
        self.assertEqual(self.client.post(reverse('event_checkin', args=[other.pk, self.reg.pk])).status_code, 404)

    def test_members_and_others_cannot_check_in(self):
        for name in ('alice', 'clerk', 'treasurer', 'admin'):
            self.login(name)
            self.assertEqual(self.client.post(reverse('event_checkin', args=[self.event.pk, self.reg.pk])).status_code, 403, name)
        self.reg.refresh_from_db()
        self.assertFalse(self.reg.attended)

    def test_csv_lists_registrations(self):
        self.login('pastor')
        response = self.client.get(reverse('event_registrations_csv', args=[self.event.pk]))
        self.assertEqual(response['Content-Type'], 'text/csv')
        text = response.content.decode()
        self.assertIn('Member number,Name,Phone,Registered,Present', text)
        self.assertIn('Alice Test', text)
        self.assertIn('No', text.splitlines()[1])

    def test_csv_is_pastor_only(self):
        for name in ('alice', 'clerk', 'treasurer', 'admin'):
            self.login(name)
            self.assertEqual(self.client.get(reverse('event_registrations_csv', args=[self.event.pk])).status_code, 403, name)


class MessageHistoryTests(Base):
    def setUp(self):
        Notification.objects.create(subject='Camp', member=self.alice, channel='email', destination='a@x.com', status='sent')
        Notification.objects.create(subject='Camp', member=self.bob, channel='sms', destination='0711000002',
                                    status='failed', detail='No credit')

    def test_pastor_sees_everything(self):
        self.login('pastor')
        response = self.client.get(reverse('message_history'))
        self.assertEqual(len(response.context['page_obj']), 2)
        self.assertEqual((response.context['total_sent'], response.context['total_failed']), (1, 1))

    def test_filters(self):
        self.login('pastor')
        self.assertEqual(len(self.client.get(reverse('message_history'), {'status': 'failed'}).context['page_obj']), 1)
        self.assertEqual(len(self.client.get(reverse('message_history'), {'channel': 'email'}).context['page_obj']), 1)
        self.assertEqual(len(self.client.get(reverse('message_history'), {'channel': 'bogus'}).context['page_obj']), 2)

    def test_only_the_pastor_can_open_it(self):
        for name in ('alice', 'clerk', 'treasurer', 'admin'):
            self.login(name)
            self.assertEqual(self.client.get(reverse('message_history')).status_code, 403, name)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('message_history')).status_code, 302)

    def test_pastor_dashboard_links_to_it(self):
        self.login('pastor')
        self.assertContains(self.client.get(reverse('dashboard_pastor')), reverse('message_history'))
