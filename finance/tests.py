import datetime
import io
import unittest
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from members.models import Member

from . import services
from .forms import ContributionForm, MpesaPaymentForm
from .models import Category, Contribution, MpesaPayment

try:
    import openpyxl
except ImportError:
    openpyxl = None


def make_member(first='Grace', last='Mwangi', phone='0711000001', **extra):
    return Member.objects.create(first_name=first, last_name=last, gender='F', phone=phone, **extra)


def tithe():
    return Category.objects.get(code='TITHE')


def past(days=1):
    return timezone.now() - datetime.timedelta(days=days)


class CategoryTests(TestCase):
    def test_default_categories_exist(self):
        self.assertTrue(Category.objects.filter(code='TITHE').exists())
        self.assertGreaterEqual(Category.objects.count(), 5)

    def test_code_is_stored_in_capitals(self):
        category = Category.objects.create(name='Camp Meeting', code=' camp ')
        self.assertEqual(category.code, 'CAMP')


class ContributionModelTests(TestCase):
    def test_receipt_number_is_generated_and_unique(self):
        member = make_member()
        a = Contribution.objects.create(member=member, category=tithe(), amount=500)
        b = Contribution.objects.create(member=member, category=tithe(), amount=700)
        self.assertEqual(a.receipt_number, f'RCT-{a.date_given.year}-{a.pk:05d}')
        self.assertNotEqual(a.receipt_number, b.receipt_number)

    def test_void_keeps_the_record_and_stores_who_and_why(self):
        user = User.objects.create_user('t', password='x', role='treasurer')
        c = Contribution.objects.create(member=make_member(), category=tithe(), amount=500)
        c.void(user, 'Wrong member')
        c.refresh_from_db()
        self.assertTrue(c.is_void)
        self.assertEqual((c.void_reason, c.voided_by), ('Wrong member', user))


class ContributionFormTests(TestCase):
    def data(self, **extra):
        data = {'member': make_member().pk, 'category': tithe().pk, 'amount': '1500',
                'date_given': timezone.localdate().isoformat()}
        data.update(extra)
        return data

    def test_valid(self):
        self.assertTrue(ContributionForm(self.data()).is_valid())

    def test_zero_and_negative_amounts_rejected(self):
        for amount in ('0', '-50'):
            self.assertFalse(ContributionForm(self.data(amount=amount)).is_valid(), amount)

    def test_future_date_rejected(self):
        tomorrow = (timezone.localdate() + datetime.timedelta(days=1)).isoformat()
        self.assertFalse(ContributionForm(self.data(date_given=tomorrow)).is_valid())

    def test_transferred_and_deceased_members_cannot_be_chosen(self):
        gone = make_member('Old', 'Member', '0711999999', status='transferred')
        self.assertFalse(ContributionForm(self.data(member=gone.pk)).is_valid())


class PhoneTests(TestCase):
    def test_normalise_phone_formats(self):
        for value in ('0711000001', '+254711000001', '254711000001', '711000001', '0711 000 001'):
            self.assertEqual(services.normalise_phone(value), '254711000001', value)

    def test_member_found_whatever_format_is_stored(self):
        m = make_member(phone='+254711000001')
        self.assertEqual(services.members_with_phone('0711000001'), [m])


class MpesaMatchingTests(TestCase):
    def test_known_phone_and_category_is_matched_automatically(self):
        member = make_member()
        payment, created = services.record_mpesa_payment('SJK4A1B2C3', '254711000001', Decimal('1500'),
                                                         past(), account_reference='tithe')
        self.assertTrue(created)
        self.assertEqual(payment.status, 'matched')
        self.assertEqual(payment.contribution.member, member)
        self.assertEqual((payment.contribution.method, payment.contribution.mpesa_code), ('mpesa', 'SJK4A1B2C3'))

    def test_unknown_phone_waits_for_matching(self):
        payment, _ = services.record_mpesa_payment('SJK4A1B2C4', '0799999999', Decimal('500'), past(),
                                                   account_reference='TITHE')
        self.assertEqual(payment.status, 'unmatched')
        self.assertIn('phone', payment.reason)
        self.assertEqual(Contribution.objects.count(), 0)

    def test_phone_shared_by_two_members_waits_for_matching(self):
        make_member('Mary', 'Otieno', '0711000001')
        make_member('John', 'Otieno', '0711000001')
        payment, _ = services.record_mpesa_payment('SJK4A1B2C5', '0711000001', Decimal('500'), past(),
                                                   account_reference='TITHE')
        self.assertEqual(payment.status, 'unmatched')
        self.assertIn('more than one', payment.reason)

    def test_missing_or_unknown_reference_waits_for_matching(self):
        make_member()
        for i, ref in enumerate(['', 'HOLIDAY']):
            payment, _ = services.record_mpesa_payment(f'SJK4A1B2D{i}', '0711000001', Decimal('500'), past(),
                                                       account_reference=ref)
            self.assertEqual(payment.status, 'unmatched', ref)

    def test_same_transaction_code_is_never_recorded_twice(self):
        make_member()
        services.record_mpesa_payment('SJK4A1B2C6', '0711000001', Decimal('500'), past(), account_reference='TITHE')
        _, created = services.record_mpesa_payment('SJK4A1B2C6', '0711000001', Decimal('500'), past(),
                                                   account_reference='TITHE')
        self.assertFalse(created)
        self.assertEqual((MpesaPayment.objects.count(), Contribution.objects.count()), (1, 1))

    def test_manual_match_creates_a_contribution(self):
        user = User.objects.create_user('t', password='x', role='treasurer')
        member = make_member()
        payment, _ = services.record_mpesa_payment('SJK4A1B2C7', '0700000000', Decimal('900'), past())
        contribution = services.match_payment(payment, member, tithe(), user)
        payment.refresh_from_db()
        self.assertEqual((payment.status, payment.contribution), ('matched', contribution))
        self.assertEqual(contribution.recorded_by, user)

    def test_a_matched_payment_cannot_be_matched_again(self):
        user = User.objects.create_user('t', password='x', role='treasurer')
        member = make_member()
        payment, _ = services.record_mpesa_payment('SJK4A1B2C8', '0711000001', Decimal('900'), past(),
                                                   account_reference='TITHE')
        with self.assertRaises(ValueError):
            services.match_payment(payment, member, tithe(), user)

    def test_voiding_a_matched_payment_sends_it_back_for_matching(self):
        user = User.objects.create_user('t', password='x', role='treasurer')
        make_member()
        payment, _ = services.record_mpesa_payment('SJK4A1B2C9', '0711000001', Decimal('900'), past(),
                                                   account_reference='TITHE')
        payment.contribution.void(user, 'Matched to wrong person')
        payment.refresh_from_db()
        self.assertEqual((payment.status, payment.contribution), ('unmatched', None))
        # and it can now be matched to the right person
        right = make_member('Peter', 'Kamau', '0722000000')
        services.match_payment(payment, right, tithe(), user)
        self.assertEqual(Contribution.objects.filter(is_void=False).count(), 1)

    def test_manual_form_rejects_a_code_already_recorded(self):
        services.record_mpesa_payment('SJK4A1B2CA', '0711000001', Decimal('900'), past())
        form = MpesaPaymentForm({'transaction_code': 'sjk4a1b2ca', 'amount': '100',
                                 'paid_at': past().astimezone().strftime('%Y-%m-%dT%H:%M')})
        self.assertFalse(form.is_valid())
        self.assertIn('transaction_code', form.errors)


class MpesaImportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user('treasurer', password='Pass12345!', role='treasurer')
        make_member()

    def setUp(self):
        self.client.login(username='treasurer', password='Pass12345!')

    def upload(self, content, name='statement.csv'):
        data = content if isinstance(content, bytes) else content.encode()
        return self.client.post(reverse('mpesa_import'), {'file': SimpleUploadedFile(name, data)})

    def test_import_counts_matched_unmatched_duplicates_and_errors(self):
        csv_text = ('transaction_code,date_time,phone,name,amount,account_reference\n'
                    'AAA1111111,2026-11-01 09:00,0711000001,Grace,"1,500",TITHE\n'    # matched
                    'AAA2222222,01/11/2026 10:30,0799000000,Someone,200,OFFERING\n'   # unknown phone
                    'AAA1111111,2026-11-01 09:00,0711000001,Grace,1500,TITHE\n'       # duplicate
                    'x,2026-11-01 09:00,0711000001,Grace,100,TITHE\n'                 # bad code
                    'AAA3333333,2026-11-01 09:00,0711000001,Grace,abc,TITHE\n')       # bad amount
        result = self.upload(csv_text).context['result']
        self.assertEqual((result['matched'], result['unmatched'], result['duplicates'], len(result['errors'])),
                         (1, 1, 1, 2))
        self.assertEqual(Contribution.objects.get().amount, Decimal('1500.00'))

    def test_daraja_style_column_names_are_understood(self):
        csv_text = ('TransID,TransTime,TransAmount,BillRefNumber,MSISDN,FirstName\n'
                    'BBB1111111,20261101090000,750,TITHE,254711000001,Grace\n')
        result = self.upload(csv_text).context['result']
        self.assertEqual(result['matched'], 1)

    def test_importing_the_same_file_twice_adds_nothing_new(self):
        csv_text = 'transaction_code,date_time,amount\nCCC1111111,2026-11-01 09:00,300\n'
        self.upload(csv_text)
        result = self.upload(csv_text).context['result']
        self.assertEqual((result['duplicates'], MpesaPayment.objects.count()), (1, 1))

    def test_missing_columns_rejected(self):
        self.assertContains(self.upload('phone,name\n0711,Grace\n'), 'Missing required column')

    @unittest.skipUnless(openpyxl, 'openpyxl not installed')
    def test_xlsx_statement(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(['Receipt No.', 'Completion Time', 'Phone', 'Paid In', 'Account'])
        ws.append(['DDD1111111', datetime.datetime(2026, 11, 2, 8, 30), 711000001, 2000, 'TITHE'])
        buffer = io.BytesIO()
        wb.save(buffer)
        result = self.upload(buffer.getvalue(), 'statement.xlsx').context['result']
        self.assertEqual(result['matched'], 1)


class FinanceAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for role in ['member', 'clerk', 'treasurer', 'pastor', 'admin']:
            User.objects.create_user(role, password='Pass12345!', role=role)
        cls.contribution = Contribution.objects.create(member=make_member(), category=tithe(), amount=500)
        cls.payment, _ = services.record_mpesa_payment('EEE1111111', '0700000000', Decimal('100'), past())

    def login(self, role):
        self.client.logout()
        self.client.login(username=role, password='Pass12345!')

    def urls(self):
        return [reverse('finance_home'), reverse('contribution_list'), reverse('contribution_create'),
                reverse('contribution_detail', args=[self.contribution.pk]), reverse('mpesa_list'),
                reverse('mpesa_add'), reverse('mpesa_import'), reverse('mpesa_import_template'),
                reverse('mpesa_match', args=[self.payment.pk])]

    def test_anonymous_goes_to_login(self):
        for url in self.urls():
            self.assertEqual(self.client.get(url).status_code, 302, url)

    def test_only_the_treasurer_can_open_finance_pages(self):
        for role in ['member', 'clerk', 'pastor', 'admin']:
            self.login(role)
            for url in self.urls():
                self.assertEqual(self.client.get(url).status_code, 403, f'{role} {url}')
        self.login('treasurer')
        for url in self.urls():
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_only_the_treasurer_can_void(self):
        url = reverse('contribution_void', args=[self.contribution.pk])
        for role in ['clerk', 'pastor', 'admin', 'member']:
            self.login(role)
            self.assertEqual(self.client.post(url, {'reason': 'x'}).status_code, 403, role)
        self.contribution.refresh_from_db()
        self.assertFalse(self.contribution.is_void)

    def test_treasurer_records_cash_giving_and_gets_a_receipt(self):
        self.login('treasurer')
        member = Member.objects.get()
        response = self.client.post(reverse('contribution_create'), {
            'member': member.pk, 'category': tithe().pk, 'amount': '2500.50',
            'date_given': timezone.localdate().isoformat(), 'notes': 'Sabbath'})
        new = Contribution.objects.exclude(pk=self.contribution.pk).get()
        self.assertRedirects(response, reverse('contribution_detail', args=[new.pk]))
        self.assertEqual((new.method, new.recorded_by.username), ('cash', 'treasurer'))
        self.assertContains(self.client.get(reverse('contribution_detail', args=[new.pk])), new.receipt_number)

    def test_void_needs_a_reason_and_voided_records_leave_the_totals(self):
        self.login('treasurer')
        url = reverse('contribution_void', args=[self.contribution.pk])
        self.client.post(url, {'reason': ''})
        self.contribution.refresh_from_db()
        self.assertFalse(self.contribution.is_void)

        self.client.post(url, {'reason': 'Entered twice'})
        self.contribution.refresh_from_db()
        self.assertTrue(self.contribution.is_void)
        self.assertEqual(self.client.get(reverse('contribution_list')).context['total'], 0)
        shown = self.client.get(reverse('contribution_list'), {'void': '1'}).context['page_obj']
        self.assertEqual(len(shown), 1)

    def test_list_filters(self):
        other = make_member('Peter', 'Kamau', '0722000000')
        Contribution.objects.create(member=other, category=Category.objects.get(code='OFFERING'),
                                    amount=300, method='mpesa', mpesa_code='ZZZ9999999')
        self.login('treasurer')

        def found(**params):
            return [c.member.first_name for c in self.client.get(reverse('contribution_list'), params).context['page_obj']]
        self.assertEqual(found(q='peter'), ['Peter'])
        self.assertEqual(found(q='ZZZ9999999'), ['Peter'])
        self.assertEqual(found(method='cash'), ['Grace'])
        self.assertEqual(found(category=Category.objects.get(code='OFFERING').pk), ['Peter'])

    def test_manual_match_view_creates_receipt(self):
        self.login('treasurer')
        member = Member.objects.get()
        response = self.client.post(reverse('mpesa_match', args=[self.payment.pk]),
                                    {'member': member.pk, 'category': tithe().pk})
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, 'matched')
        self.assertRedirects(response, reverse('contribution_detail', args=[self.payment.contribution.pk]))

    def test_treasurer_sees_giving_total_on_member_page_but_clerk_does_not(self):
        member = Member.objects.get()
        url = reverse('member_detail', args=[member.pk])
        self.login('treasurer')
        self.assertContains(self.client.get(url), 'Giving this year')
        self.login('clerk')
        self.assertNotContains(self.client.get(url), 'Giving this year')


class MemberOwnGivingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice_user = User.objects.create_user('alice', password='Pass12345!', role='member')
        cls.bob_user = User.objects.create_user('bob', password='Pass12345!', role='member')
        User.objects.create_user('nobody', password='Pass12345!', role='member')
        cls.alice = make_member('Alice', 'A', '0711000011', user=cls.alice_user)
        cls.bob = make_member('Bob', 'B', '0711000012', user=cls.bob_user)
        cls.alice_gift = Contribution.objects.create(member=cls.alice, category=tithe(), amount=1000)
        cls.bob_gift = Contribution.objects.create(member=cls.bob, category=tithe(), amount=9999)

    def login(self, name):
        self.client.logout()
        self.client.login(username=name, password='Pass12345!')

    def test_member_sees_only_their_own_giving(self):
        self.login('alice')
        response = self.client.get(reverse('my_giving'))
        self.assertEqual([c.pk for c in response.context['records']], [self.alice_gift.pk])
        self.assertEqual(response.context['year_total'], 1000)
        self.assertNotContains(response, '9,999')

    def test_member_cannot_open_someone_elses_receipt(self):
        self.login('alice')
        self.assertEqual(self.client.get(reverse('my_receipt', args=[self.bob_gift.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('my_receipt', args=[self.alice_gift.pk])).status_code, 200)

    def test_voided_records_are_hidden_from_the_member(self):
        self.alice_gift.void(self.alice_user, 'test')
        self.login('alice')
        self.assertEqual(len(self.client.get(reverse('my_giving')).context['records']), 0)
        self.assertEqual(self.client.get(reverse('my_receipt', args=[self.alice_gift.pk])).status_code, 404)

    def test_unlinked_login_is_told_to_ask_the_clerk(self):
        self.login('nobody')
        for name in ('my_giving', 'my_profile', 'my_profile_edit'):
            self.assertContains(self.client.get(reverse(name)), 'ask the Church Clerk')

    def test_member_can_update_contact_details_but_not_their_name(self):
        self.login('alice')
        self.client.post(reverse('my_profile_edit'), {
            'phone': '0799 123 456', 'email': 'alice@example.com', 'residence': 'Ruaka',
            'first_name': 'Hacked', 'status': 'deceased'})
        self.alice.refresh_from_db()
        self.assertEqual((self.alice.phone, self.alice.email, self.alice.residence),
                         ('0799123456', 'alice@example.com', 'Ruaka'))
        self.assertEqual((self.alice.first_name, self.alice.status), ('Alice', 'active'))

    def test_invalid_phone_rejected_on_self_edit(self):
        self.login('alice')
        self.client.post(reverse('my_profile_edit'), {'phone': 'abc', 'email': '', 'residence': ''})
        self.alice.refresh_from_db()
        self.assertEqual(self.alice.phone, '0711000011')
