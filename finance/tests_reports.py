import datetime
import io
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

import openpyxl

from accounts.models import User
from audit.models import AuditEntry
from members.models import Member

from .models import Category, Contribution, MpesaPayment, Remittance

PW = 'Pass12345!'


def member(first='Grace', last='Mwangi', phone='0711000001', **kw):
    return Member.objects.create(first_name=first, last_name=last, gender='F', phone=phone, **kw)


def give(m, amount, code='TITHE', day=None, method='cash', **kw):
    return Contribution.objects.create(member=m, category=Category.objects.get(code=code), amount=Decimal(amount),
                                       date_given=day or timezone.localdate(), method=method, **kw)


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        for role in ['treasurer', 'pastor', 'clerk', 'member', 'admin']:
            User.objects.create_user(role, password=PW, role=role)
        cls.grace = member()
        cls.today = timezone.localdate()

    def login(self, role):
        self.client.logout()
        self.client.login(username=role, password=PW)


class ReportTests(Base):
    def test_totals_by_category_and_remittance_balance(self):
        give(self.grace, '1000', 'TITHE')
        give(self.grace, '500', 'TITHE')
        give(self.grace, '200', 'OFFERING' if Category.objects.filter(code='OFFERING').exists() else 'TITHE')
        Remittance.objects.create(category=Category.objects.get(code='TITHE'), amount=Decimal('900'))
        self.login('treasurer')
        page = self.client.get(reverse('finance_report'))
        tithe = [r for r in page.context['rows'] if r['name'] == Category.objects.get(code='TITHE').name][0]
        self.assertEqual(tithe['remitted'], Decimal('900'))
        self.assertEqual(page.context['total_received'], Decimal('1700'))
        self.assertEqual(page.context['total_remitted'], Decimal('900'))
        self.assertEqual(page.context['total_kept'], Decimal('800'))

    def test_voided_records_do_not_count(self):
        c = give(self.grace, '1000')
        c.void(User.objects.get(username='treasurer'), 'mistake')
        r = Remittance.objects.create(category=Category.objects.get(code='TITHE'), amount=Decimal('50'))
        r.void(User.objects.get(username='treasurer'), 'wrong')
        self.login('treasurer')
        page = self.client.get(reverse('finance_report'))
        self.assertEqual(page.context['total_received'], Decimal('0'))
        self.assertEqual(page.context['total_remitted'], Decimal('0'))

    def test_period_filter(self):
        give(self.grace, '100', day=datetime.date(2020, 3, 1))
        give(self.grace, '700')
        self.login('treasurer')
        page = self.client.get(reverse('finance_report'), {'from': '2020-01-01', 'to': '2020-12-31'})
        self.assertEqual(page.context['total_received'], Decimal('100'))

    def test_pastor_sees_totals_but_no_member_names(self):
        give(self.grace, '1000')
        self.login('pastor')
        page = self.client.get(reverse('finance_report'))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, 'Grace')
        self.assertNotContains(page, 'Mwangi')

    def test_others_cannot_open_the_report(self):
        for role in ['clerk', 'member', 'admin']:
            self.login(role)
            self.assertEqual(self.client.get(reverse('finance_report')).status_code, 403, role)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('finance_report')).status_code, 302)

    def test_csv_and_excel_downloads(self):
        give(self.grace, '1000')
        self.login('treasurer')
        csv_response = self.client.get(reverse('finance_report'), {'export': 'csv'})
        self.assertIn('Category,Records', csv_response.content.decode())
        self.assertIn('1000', csv_response.content.decode())
        xl = self.client.get(reverse('finance_report'), {'export': 'xlsx'})
        sheet = openpyxl.load_workbook(io.BytesIO(xl.content)).active
        self.assertEqual(sheet['A1'].value, 'Category')
        self.assertEqual(sheet.max_row, 2)

    def test_dashboards_link_to_reports(self):
        self.login('treasurer')
        self.assertContains(self.client.get(reverse('dashboard_treasurer')), reverse('finance_report'))
        self.login('pastor')
        self.assertContains(self.client.get(reverse('dashboard_pastor')), reverse('finance_report'))


class RemittanceTests(Base):
    def data(self, **extra):
        return {'category': Category.objects.get(code='TITHE').pk, 'amount': '1200', 'date_sent': self.today.isoformat(),
                'sent_to': 'Conference', 'reference': 'SLIP1', 'notes': '', **extra}

    def test_treasurer_records_a_remittance(self):
        self.login('treasurer')
        response = self.client.post(reverse('remittance_create'), self.data())
        self.assertRedirects(response, reverse('remittance_list'))
        r = Remittance.objects.get()
        self.assertEqual(r.amount, Decimal('1200'))
        self.assertEqual(r.recorded_by.username, 'treasurer')
        self.assertTrue(AuditEntry.objects.filter(target_type='Remittance', action='created').exists())

    def test_rejects_future_date_and_zero(self):
        self.login('treasurer')
        future = (self.today + datetime.timedelta(days=3)).isoformat()
        self.client.post(reverse('remittance_create'), self.data(date_sent=future))
        self.client.post(reverse('remittance_create'), self.data(amount='0'))
        self.assertEqual(Remittance.objects.count(), 0)

    def test_void_needs_a_reason_and_is_audited(self):
        self.login('treasurer')
        self.client.post(reverse('remittance_create'), self.data())
        r = Remittance.objects.get()
        self.client.post(reverse('remittance_void', args=[r.pk]), {'reason': ''})
        r.refresh_from_db()
        self.assertFalse(r.is_void)
        self.client.post(reverse('remittance_void', args=[r.pk]), {'reason': 'Wrong amount'})
        r.refresh_from_db()
        self.assertTrue(r.is_void)
        self.assertTrue(AuditEntry.objects.filter(target_type='Remittance', action='voided').exists())

    def test_only_treasurer(self):
        for role in ['clerk', 'pastor', 'member', 'admin']:
            self.login(role)
            self.assertEqual(self.client.get(reverse('remittance_list')).status_code, 403, role)
            self.assertEqual(self.client.post(reverse('remittance_create'), self.data()).status_code, 403, role)
        self.assertEqual(Remittance.objects.count(), 0)


class ReconciliationTests(Base):
    def payment(self, code, amount, status='unmatched', contribution=None):
        return MpesaPayment.objects.create(transaction_code=code, amount=Decimal(amount), paid_at=timezone.now(),
                                           status=status, contribution=contribution, phone='0711000001')

    def test_balanced_when_everything_matches(self):
        c = give(self.grace, '500', method='mpesa', mpesa_code='AAA')
        self.payment('AAA', '500', 'matched', c)
        self.login('treasurer')
        page = self.client.get(reverse('reconciliation'))
        self.assertTrue(page.context['balanced'])
        self.assertEqual(page.context['matched_total'], Decimal('500'))

    def test_unmatched_payment_is_flagged(self):
        self.payment('BBB', '300')
        self.login('treasurer')
        page = self.client.get(reverse('reconciliation'))
        self.assertFalse(page.context['balanced'])
        self.assertEqual(page.context['unmatched_total'], Decimal('300'))

    def test_amount_mismatch_and_voided_record_are_flagged(self):
        c = give(self.grace, '400', method='mpesa')
        self.payment('CCC', '500', 'matched', c)
        c2 = give(self.grace, '100', method='mpesa')
        self.payment('DDD', '100', 'matched', c2)
        c2.is_void = True
        c2.save(update_fields=['is_void'])
        self.login('treasurer')
        page = self.client.get(reverse('reconciliation'))
        self.assertEqual({p.transaction_code for p in page.context['mismatched']}, {'CCC', 'DDD'})

    def test_mpesa_record_without_payment_is_flagged(self):
        give(self.grace, '250', method='mpesa')
        self.login('treasurer')
        self.assertEqual(self.client.get(reverse('reconciliation')).context['no_payment'].count(), 1)

    def test_cash_by_day(self):
        give(self.grace, '100')
        give(self.grace, '50')
        self.login('treasurer')
        page = self.client.get(reverse('reconciliation'))
        self.assertEqual(page.context['cash_total'], Decimal('150'))
        self.assertEqual(len(page.context['cash_days']), 1)

    def test_only_treasurer(self):
        for role in ['clerk', 'pastor', 'member', 'admin']:
            self.login(role)
            self.assertEqual(self.client.get(reverse('reconciliation')).status_code, 403, role)


class StatementTests(Base):
    def setUp(self):
        self.user = User.objects.get(username='member')
        self.grace.user = self.user
        self.grace.save()
        self.other = member('Peter', 'Otieno', '0722000002')
        give(self.grace, '1000', day=datetime.date(2025, 2, 2))
        give(self.grace, '300', day=datetime.date(2024, 5, 5))
        give(self.other, '9999', day=datetime.date(2025, 2, 2))
        voided = give(self.grace, '777', day=datetime.date(2025, 3, 3))
        voided.void(User.objects.get(username='treasurer'), 'oops')

    def test_treasurer_prints_a_members_statement(self):
        self.login('treasurer')
        page = self.client.get(reverse('member_statement', args=[self.grace.pk]), {'year': 2025})
        self.assertEqual(page.context['total'], Decimal('1000'))
        self.assertContains(page, 'Grace')
        self.assertNotContains(page, 'Otieno')
        self.assertNotContains(page, '777')

    def test_search_finds_members(self):
        self.login('treasurer')
        page = self.client.get(reverse('statement_search'), {'q': 'otieno'})
        self.assertEqual([m.pk for m in page.context['found']], [self.other.pk])

    def test_member_sees_only_their_own_statement(self):
        self.login('member')
        page = self.client.get(reverse('my_statement'), {'year': 2025})
        self.assertEqual(page.context['total'], Decimal('1000'))
        self.assertEqual(page.context['member'], self.grace)
        self.assertEqual(self.client.get(reverse('member_statement', args=[self.other.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('statement_search')).status_code, 403)

    def test_unlinked_login_gets_the_not_linked_page(self):
        self.login('clerk')
        self.assertContains(self.client.get(reverse('my_statement')), 'linked')

    def test_staff_roles_cannot_open_other_peoples_statements(self):
        for role in ['clerk', 'pastor', 'admin']:
            self.login(role)
            self.assertEqual(self.client.get(reverse('member_statement', args=[self.grace.pk])).status_code, 403, role)

    def test_bad_year_does_not_crash(self):
        self.login('member')
        self.assertEqual(self.client.get(reverse('my_statement'), {'year': 'abc'}).status_code, 200)
