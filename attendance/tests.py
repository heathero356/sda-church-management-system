import datetime

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from members.models import Member

from .forms import SessionForm
from .models import AttendanceRecord, Session

LONG_AGO = datetime.date(2020, 1, 1)


def make_member(first, phone, joined=LONG_AGO, **extra):
    return Member.objects.create(first_name=first, last_name='Test', gender='F', phone=phone,
                                 joined_date=joined, **extra)


def sabbath(weeks_ago, finalised=True, **extra):
    return Session.objects.create(kind='service', date=timezone.localdate() - datetime.timedelta(weeks=weeks_ago),
                                  finalised=finalised, **extra)


def mark(session, *members):
    for m in members:
        AttendanceRecord.objects.create(session=session, member=m)


class SessionFormTests(TestCase):
    def test_valid_form(self):
        self.assertTrue(SessionForm({'kind': 'service', 'date': timezone.localdate().isoformat()}).is_valid())

    def test_future_date_rejected(self):
        tomorrow = (timezone.localdate() + datetime.timedelta(days=1)).isoformat()
        self.assertFalse(SessionForm({'kind': 'service', 'date': tomorrow}).is_valid())

    def test_duplicate_session_rejected(self):
        today = timezone.localdate()
        Session.objects.create(kind='service', date=today)
        self.assertFalse(SessionForm({'kind': 'service', 'date': today.isoformat()}).is_valid())
        self.assertTrue(SessionForm({'kind': 'prayer', 'date': today.isoformat()}).is_valid())


class EligibleMembersTests(TestCase):
    def test_only_members_who_could_have_attended_are_listed(self):
        ok = make_member('Ok', '0711000001')
        make_member('Gone', '0711000002', status='transferred')
        make_member('Late', '0711000003', joined=timezone.localdate() + datetime.timedelta(days=30))
        session = Session.objects.create(date=timezone.localdate())
        self.assertEqual(list(session.eligible_members()), [ok])


class AttendanceAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for role in ['member', 'clerk', 'treasurer', 'pastor', 'admin']:
            User.objects.create_user(role, password='Pass12345!', role=role)
        cls.session = sabbath(1, finalised=False)

    def login(self, role):
        self.client.logout()
        self.client.login(username=role, password='Pass12345!')

    def pastor_urls(self):
        s = self.session.pk
        return [reverse('session_list'), reverse('session_create'), reverse('session_detail', args=[s]),
                reverse('session_take', args=[s]), reverse('attendance_report')]

    def test_anonymous_goes_to_login(self):
        for url in self.pastor_urls() + [reverse('attendance_followup')]:
            self.assertEqual(self.client.get(url).status_code, 302, url)

    def test_only_the_pastor_records_and_reports(self):
        for role in ['member', 'clerk', 'treasurer', 'admin']:
            self.login(role)
            for url in self.pastor_urls():
                self.assertEqual(self.client.get(url).status_code, 403, f'{role} {url}')
        self.login('pastor')
        for url in self.pastor_urls():
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_followup_list_is_open_to_pastor_and_clerk_only(self):
        url = reverse('attendance_followup')
        for role, code in {'pastor': 200, 'clerk': 200, 'treasurer': 403, 'member': 403, 'admin': 403}.items():
            self.login(role)
            self.assertEqual(self.client.get(url).status_code, code, role)

    def test_only_the_pastor_can_change_a_register(self):
        member = make_member('Grace', '0711000001')
        for role in ['clerk', 'treasurer', 'member', 'admin']:
            self.login(role)
            for name in ('session_take', 'session_finalise', 'session_reopen'):
                response = self.client.post(reverse(name, args=[self.session.pk]), {'present': [member.pk]})
                self.assertEqual(response.status_code, 403, f'{role} {name}')
        self.assertEqual(AttendanceRecord.objects.count(), 0)
        self.session.refresh_from_db()
        self.assertFalse(self.session.finalised)


class TakingAttendanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_user('pastor', password='Pass12345!', role='pastor')
        cls.a = make_member('Alice', '0711000001')
        cls.b = make_member('Bob', '0711000002')
        cls.c = make_member('Carol', '0711000003')
        cls.session = sabbath(0, finalised=False)

    def setUp(self):
        self.client.login(username='pastor', password='Pass12345!')
        self.url = reverse('session_take', args=[self.session.pk])

    def test_create_session_leads_to_taking_attendance(self):
        response = self.client.post(reverse('session_create'), {'kind': 'prayer', 'title': '',
                                                                 'date': timezone.localdate().isoformat(), 'notes': ''})
        new = Session.objects.get(kind='prayer')
        self.assertRedirects(response, reverse('session_take', args=[new.pk]))
        self.assertEqual(new.created_by.username, 'pastor')

    def test_present_members_and_visitors_are_saved(self):
        self.client.post(self.url, {'present': [self.a.pk, self.b.pk], 'visitors': '4'})
        self.session.refresh_from_db()
        self.assertEqual(set(self.session.records.values_list('member_id', flat=True)), {self.a.pk, self.b.pk})
        self.assertEqual(self.session.visitors, 4)

    def test_saving_again_replaces_the_previous_ticks(self):
        self.client.post(self.url, {'present': [self.a.pk, self.b.pk]})
        self.client.post(self.url, {'present': [self.b.pk, self.c.pk]})
        self.assertEqual(set(self.session.records.values_list('member_id', flat=True)), {self.b.pk, self.c.pk})

    def test_ids_of_members_who_could_not_attend_are_ignored(self):
        gone = make_member('Gone', '0711000009', status='deceased')
        self.client.post(self.url, {'present': [self.a.pk, gone.pk, 99999, 'abc']})
        self.assertEqual(list(self.session.records.values_list('member_id', flat=True)), [self.a.pk])

    def test_bad_visitor_numbers_do_not_break_the_page(self):
        for value in ('abc', '-5', ''):
            self.assertEqual(self.client.post(self.url, {'present': [self.a.pk], 'visitors': value}).status_code, 302)
        self.session.refresh_from_db()
        self.assertEqual(self.session.visitors, 0)

    def test_approved_register_is_locked_until_reopened(self):
        self.client.post(self.url, {'present': [self.a.pk]})
        self.client.post(reverse('session_finalise', args=[self.session.pk]))
        self.session.refresh_from_db()
        self.assertTrue(self.session.finalised)
        self.assertEqual(self.session.finalised_by.username, 'pastor')

        self.client.post(self.url, {'present': [self.a.pk, self.b.pk]})          # blocked
        self.assertEqual(self.session.records.count(), 1)

        self.client.post(reverse('session_reopen', args=[self.session.pk]))
        self.client.post(self.url, {'present': [self.a.pk, self.b.pk]})
        self.assertEqual(self.session.records.count(), 2)

    def test_detail_page_counts(self):
        mark(self.session, self.a)
        response = self.client.get(reverse('session_detail', args=[self.session.pk]))
        self.assertEqual((len(response.context['present']), len(response.context['absent'])), (1, 2))
        self.assertEqual(response.context['percent'], 33)


class FollowUpTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_user('clerk', password='Pass12345!', role='clerk')
        cls.regular = make_member('Regular', '0711000001')
        cls.stopped = make_member('Stopped', '0711000002')
        cls.once = make_member('Once', '0711000003')
        cls.new = make_member('Newcomer', '0711000004', joined=timezone.localdate() - datetime.timedelta(days=10))
        cls.sessions = [sabbath(w) for w in (4, 3, 2, 1)]       # oldest to newest
        for s in cls.sessions:
            mark(s, cls.regular)
        mark(cls.sessions[0], cls.stopped)                       # last seen 4 weeks ago
        mark(cls.sessions[3], cls.once)                          # came back last week

    def setUp(self):
        self.client.login(username='clerk', password='Pass12345!')

    def flagged(self, **params):
        response = self.client.get(reverse('attendance_followup'), params)
        return [row['member'].first_name for row in response.context['flagged']]

    def test_member_who_stopped_attending_is_flagged(self):
        self.assertEqual(self.flagged(last=3), ['Stopped'])

    def test_window_size_changes_the_result(self):
        self.assertEqual(self.flagged(last=4), [])                # Stopped came once, 4 weeks ago, inside the window

    def test_last_seen_date_is_shown(self):
        response = self.client.get(reverse('attendance_followup'), {'last': 3})
        self.assertEqual(response.context['flagged'][0]['last_seen'], self.sessions[0].date)

    def test_recent_joiners_are_not_flagged(self):
        self.assertNotIn('Newcomer', self.flagged(last=3))

    def test_draft_registers_are_ignored(self):
        sabbath(0, finalised=False)                               # a draft nobody attended yet
        self.assertEqual(self.flagged(last=3), ['Stopped'])

    def test_transferred_members_are_not_flagged(self):
        Member.objects.filter(pk=self.stopped.pk).update(status='transferred')
        self.assertEqual(self.flagged(last=3), [])

    def test_not_enough_sessions_gives_a_message_not_a_list(self):
        response = self.client.get(reverse('attendance_followup'), {'last': 8})
        self.assertEqual(response.context['sessions_found'], 4)
        self.assertEqual(response.context['flagged'], [])
        self.assertContains(response, 'Only 4 approved sessions')

    def test_kind_filter(self):
        response = self.client.get(reverse('attendance_followup'), {'kind': 'prayer', 'last': 3})
        self.assertEqual(response.context['sessions_found'], 0)


class ReportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_user('pastor', password='Pass12345!', role='pastor')
        cls.a = make_member('Alice', '0711000001')
        cls.b = make_member('Bob', '0711000002')
        cls.s1, cls.s2 = sabbath(2, visitors=2), sabbath(1, visitors=1)
        mark(cls.s1, cls.a, cls.b)
        mark(cls.s2, cls.a)

    def setUp(self):
        self.client.login(username='pastor', password='Pass12345!')

    def test_summary_numbers(self):
        summary = self.client.get(reverse('attendance_report')).context['summary']
        self.assertEqual((summary['sessions'], summary['average'], summary['highest'], summary['lowest'],
                          summary['visitors']), (2, 1.5, 2, 1, 3))

    def test_trend_percentages(self):
        trend = self.client.get(reverse('attendance_report')).context['trend']
        self.assertEqual([row['percent'] for row in trend], [100, 50])

    def test_engagement_rates_lowest_first(self):
        rows = self.client.get(reverse('attendance_report')).context['engagement']
        self.assertEqual([(r['member'].first_name, r['percent']) for r in rows], [('Bob', 50), ('Alice', 100)])

    def test_drafts_do_not_count(self):
        sabbath(0, finalised=False)
        self.assertEqual(self.client.get(reverse('attendance_report')).context['summary']['sessions'], 2)

    def test_empty_report_explains_what_to_do(self):
        Session.objects.all().delete()
        self.assertContains(self.client.get(reverse('attendance_report')), 'No approved registers')


class DashboardTests(TestCase):
    def test_pastor_and_clerk_dashboards_link_to_attendance(self):
        for role, text in (('pastor', 'Take Attendance'), ('clerk', 'Follow-up List')):
            User.objects.create_user(role, password='Pass12345!', role=role)
            self.client.login(username=role, password='Pass12345!')
            self.assertContains(self.client.get(reverse(f'dashboard_{role}')), text)
            self.client.logout()
