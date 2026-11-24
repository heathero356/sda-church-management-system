import datetime
import io
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from accounts.models import User
from attendance.models import AttendanceRecord, Session
from finance.models import Category, Contribution
from members.models import Department, Member, Transfer

from . import stats

PASSWORD = 'Pass12345!'


def member(first, phone, **extra):
    extra.setdefault('joined_date', datetime.date(2020, 1, 1))
    return Member.objects.create(first_name=first, last_name='Test', gender=extra.pop('gender', 'F'), phone=phone, **extra)


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        for role in ['member', 'clerk', 'treasurer', 'pastor', 'admin']:
            User.objects.create_user(role, password=PASSWORD, role=role)

    def login(self, name):
        self.client.logout()
        self.client.login(username=name, password=PASSWORD)


class QuarterMathTests(TestCase):
    def test_bounds(self):
        self.assertEqual(stats.quarter_bounds(2026, 1), (datetime.date(2026, 1, 1), datetime.date(2026, 3, 31)))
        self.assertEqual(stats.quarter_bounds(2026, 2), (datetime.date(2026, 4, 1), datetime.date(2026, 6, 30)))
        self.assertEqual(stats.quarter_bounds(2026, 3), (datetime.date(2026, 7, 1), datetime.date(2026, 9, 30)))
        self.assertEqual(stats.quarter_bounds(2026, 4), (datetime.date(2026, 10, 1), datetime.date(2026, 12, 31)))

    def test_current_quarter(self):
        self.assertEqual(stats.current_quarter(datetime.date(2026, 11, 23)), (2026, 4))
        self.assertEqual(stats.current_quarter(datetime.date(2026, 1, 1)), (2026, 1))

    def test_age(self):
        self.assertEqual(stats.age_on(datetime.date(2000, 6, 15), datetime.date(2026, 6, 14)), 25)
        self.assertEqual(stats.age_on(datetime.date(2000, 6, 15), datetime.date(2026, 6, 15)), 26)


class AccessTests(Base):
    def test_overview_is_pastor_only(self):
        for name, code in [('pastor', 200), ('clerk', 403), ('treasurer', 403), ('admin', 403), ('member', 403)]:
            self.login(name)
            self.assertEqual(self.client.get(reverse('church_overview')).status_code, code, name)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('church_overview')).status_code, 302)

    def test_quarterly_and_export_are_for_pastor_and_clerk(self):
        for url in ('quarterly_report', 'members_export_page', 'members_export'):
            for name, code in [('pastor', 200), ('clerk', 200), ('treasurer', 403), ('admin', 403), ('member', 403)]:
                self.login(name)
                self.assertEqual(self.client.get(reverse(url)).status_code, code, f'{url} {name}')

    def test_dashboards_link_to_the_reports(self):
        self.login('pastor')
        page = self.client.get(reverse('dashboard_pastor'))
        for url in ('church_overview', 'quarterly_report', 'members_export_page'):
            self.assertContains(page, reverse(url))
        self.login('clerk')
        page = self.client.get(reverse('dashboard_clerk'))
        self.assertContains(page, reverse('quarterly_report'))
        self.assertNotContains(page, reverse('church_overview'))


class OverviewTests(Base):
    def test_counts(self):
        today = timezone.localdate()
        member('A', '0711000001', gender='M', date_of_birth=datetime.date(today.year - 10, 1, 1))
        member('B', '0711000002', date_of_birth=datetime.date(today.year - 40, 1, 1),
               joined_date=datetime.date(today.year, 1, 1), baptism_date=datetime.date(today.year, 2, 1))
        member('C', '0711000003')                                    # no date of birth
        member('D', '0711000004', status='transferred')
        data = stats.overview(today)
        self.assertEqual((data['active'], data['total_records']), (3, 4))
        self.assertEqual((data['male'], data['female']), (1, 2))
        bands = dict(data['bands'])
        self.assertEqual((bands['Children (0-12)'], bands['Adults (36-59)'], data['unknown_age']), (1, 1, 1))
        self.assertEqual((data['joined_this_year'], data['baptised_this_year']), (1, 1))

    def test_attendance_average_uses_only_approved_registers(self):
        a, b = member('A', '0711000001'), member('B', '0711000002')
        done = Session.objects.create(date=datetime.date(2026, 5, 2), finalised=True, visitors=3)
        AttendanceRecord.objects.create(session=done, member=a)
        AttendanceRecord.objects.create(session=done, member=b)
        Session.objects.create(date=datetime.date(2026, 5, 9))                    # not approved, ignored
        data = stats.overview(datetime.date(2026, 6, 1))
        self.assertEqual(data['attendance_average'], 2)
        self.assertEqual(len(data['attendance_rows']), 1)
        self.assertEqual(data['attendance_rows'][0]['visitors'], 3)

    def test_giving_ignores_voided_and_shows_totals_only(self):
        m = member('A', '0711000001')
        cat = Category.objects.first()
        today = timezone.localdate()
        Contribution.objects.create(member=m, category=cat, amount=Decimal('100'), date_given=today)
        Contribution.objects.create(member=m, category=cat, amount=Decimal('50'), date_given=today, is_void=True)
        data = stats.overview(today)
        self.assertEqual(data['giving_year'], Decimal('100'))
        self.assertEqual(data['giving_months'][-1]['total'], Decimal('100'))
        self.login('pastor')
        page = self.client.get(reverse('church_overview'))
        self.assertNotContains(page, 'A Test')                 # no names on the overview

    def test_empty_church_still_renders(self):
        self.login('pastor')
        self.assertEqual(self.client.get(reverse('church_overview')).status_code, 200)


class QuarterlyTests(Base):
    def setUp(self):
        self.m1 = member('Ann', '0711000001', joined_date=datetime.date(2026, 8, 10), baptism_date=datetime.date(2026, 9, 5))
        self.m2 = member('Ben', '0711000002', joined_date=datetime.date(2026, 10, 1))      # next quarter
        Transfer.objects.create(member=self.m1, direction='in', church='Karen SDA', transfer_date=datetime.date(2026, 8, 10))
        Transfer.objects.create(member=self.m2, direction='out', church='Thika SDA', transfer_date=datetime.date(2026, 7, 2))
        s = Session.objects.create(date=datetime.date(2026, 8, 1), finalised=True)
        AttendanceRecord.objects.create(session=s, member=self.m1)
        Session.objects.create(date=datetime.date(2026, 8, 8))

    def test_numbers_for_q3(self):
        data = stats.quarterly(2026, 3)
        self.assertEqual([m.first_name for m in data['new_members']], ['Ann'])
        self.assertEqual([m.first_name for m in data['baptisms']], ['Ann'])
        self.assertEqual((len(data['transfers_in']), len(data['transfers_out'])), (1, 1))
        self.assertEqual((data['sessions_counted'], data['sessions_waiting'], data['attendance_average']), (1, 1, 1))

    def test_other_quarter_is_separate(self):
        data = stats.quarterly(2026, 4)
        self.assertEqual([m.first_name for m in data['new_members']], ['Ben'])
        self.assertEqual(data['sessions_counted'], 0)

    def test_page_renders_and_bad_input_falls_back(self):
        self.login('clerk')
        self.assertContains(self.client.get(reverse('quarterly_report'), {'year': 2026, 'quarter': 3}), 'Karen SDA')
        for bad in ({'year': 'x'}, {'quarter': 9}, {'year': 1900}, {'quarter': 'q'}):
            self.assertEqual(self.client.get(reverse('quarterly_report'), bad).status_code, 200, bad)


class ExportTests(Base):
    def setUp(self):
        d = Department.objects.get(name='Youth Ministry')
        self.a = member('Ann', '0711000001', email='ann@example.com')
        self.a.departments.add(d)
        member('=cmd', '0711000002', status='inactive')

    def rows(self, **params):
        self.login('clerk')
        return self.client.get(reverse('members_export'), params)

    def test_csv_has_active_members_by_default(self):
        response = self.rows()
        self.assertEqual(response['Content-Type'], 'text/csv')
        text = response.content.decode()
        self.assertIn('Member number', text)
        self.assertIn('Ann', text)
        self.assertIn('Youth Ministry', text)
        self.assertNotIn('cmd', text)

    def test_filter_all_and_status(self):
        self.assertIn('cmd', self.rows(status='all').content.decode())
        self.assertIn('cmd', self.rows(status='inactive').content.decode())
        self.assertNotIn('Ann', self.rows(status='inactive').content.decode())
        self.assertIn('Ann', self.rows(status='bogus').content.decode())      # falls back to active

    def test_formula_like_text_is_defused(self):
        text = self.rows(status='all').content.decode()
        self.assertIn("'=cmd", text)

    def test_xlsx(self):
        response = self.rows(format='xlsx', status='all')
        self.assertIn('spreadsheetml', response['Content-Type'])
        sheet = load_workbook(io.BytesIO(response.content)).active
        self.assertEqual(sheet['A1'].value, 'Member number')
        self.assertEqual(sheet.max_row, 3)
        self.assertIn("'=cmd", [sheet['B2'].value, sheet['B3'].value])
