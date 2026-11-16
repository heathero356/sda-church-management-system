import datetime
import io
import unittest

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from accounts.models import User

from .forms import MemberForm
from .models import Department, Member, Transfer

try:
    import openpyxl
except ImportError:  # the xlsx test is skipped if openpyxl is missing
    openpyxl = None


def make_member(**overrides):
    data = dict(first_name='Grace', last_name='Mwangi', gender='F', phone='0712345678')
    data.update(overrides)
    return Member.objects.create(**data)


def form_data(**overrides):
    data = dict(first_name='John', last_name='Otieno', gender='M', marital_status='single',
                phone='0722000111', joined_date='2026-01-04')
    data.update(overrides)
    return data


class MemberModelTests(TestCase):
    def test_member_number_is_generated(self):
        m1 = make_member()
        m2 = make_member(first_name='Peter', phone='0700000001')
        self.assertEqual(m1.member_number, f'SDA-{m1.pk:04d}')
        self.assertNotEqual(m1.member_number, m2.member_number)

    def test_member_number_does_not_change_on_edit(self):
        m = make_member()
        number = m.member_number
        m.residence = 'Kasarani'
        m.save()
        m.refresh_from_db()
        self.assertEqual(m.member_number, number)


class MemberFormTests(TestCase):
    def test_valid_form(self):
        self.assertTrue(MemberForm(form_data()).is_valid())

    def test_phone_is_cleaned(self):
        form = MemberForm(form_data(phone='0722 000-111'))
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data['phone'], '0722000111')

    def test_invalid_phone_rejected(self):
        self.assertFalse(MemberForm(form_data(phone='abc')).is_valid())

    def test_duplicate_name_and_phone_blocked(self):
        make_member(first_name='John', last_name='Otieno', phone='0722000111')
        self.assertFalse(MemberForm(form_data()).is_valid())

    def test_duplicate_name_and_birth_date_blocked(self):
        make_member(first_name='John', last_name='Otieno', phone='0799999999', date_of_birth='1990-05-05')
        self.assertFalse(MemberForm(form_data(date_of_birth='1990-05-05')).is_valid())

    def test_family_sharing_a_phone_is_allowed(self):
        make_member(first_name='Mary', last_name='Otieno', phone='0722000111')
        self.assertTrue(MemberForm(form_data()).is_valid())

    def test_editing_a_member_is_not_flagged_as_duplicate(self):
        m = make_member(first_name='John', last_name='Otieno', phone='0722000111')
        self.assertTrue(MemberForm(form_data(), instance=m).is_valid())


class MemberAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for role in ['member', 'clerk', 'treasurer', 'pastor', 'admin']:
            User.objects.create_user(role, password='Pass12345!', role=role)
        cls.member = make_member()

    def login(self, role):
        self.client.login(username=role, password='Pass12345!')

    def test_anonymous_redirected_to_login(self):
        response = self.client.get(reverse('member_list'))
        self.assertRedirects(response, f"{reverse('login')}?next={reverse('member_list')}")

    def test_who_can_view_the_list(self):
        expected = {'clerk': 200, 'treasurer': 200, 'pastor': 200, 'member': 403, 'admin': 403}
        for role, code in expected.items():
            self.client.logout()
            self.login(role)
            self.assertEqual(self.client.get(reverse('member_list')).status_code, code, role)

    def test_who_can_view_a_profile(self):
        url = reverse('member_detail', args=[self.member.pk])
        expected = {'clerk': 200, 'treasurer': 200, 'pastor': 200, 'member': 403, 'admin': 403}
        for role, code in expected.items():
            self.client.logout()
            self.login(role)
            self.assertEqual(self.client.get(url).status_code, code, role)

    def test_only_clerk_can_register(self):
        for role in ['treasurer', 'pastor', 'member', 'admin']:
            self.client.logout()
            self.login(role)
            self.assertEqual(self.client.get(reverse('member_create')).status_code, 403, role)
            self.assertEqual(self.client.post(reverse('member_create'), form_data()).status_code, 403, role)
        self.assertEqual(Member.objects.count(), 1)

    def test_clerk_can_register_a_member(self):
        self.login('clerk')
        response = self.client.post(reverse('member_create'), form_data())
        new = Member.objects.get(first_name='John')
        self.assertRedirects(response, reverse('member_detail', args=[new.pk]))
        self.assertTrue(new.member_number.startswith('SDA-'))

    def test_clerk_can_edit_but_pastor_cannot(self):
        url = reverse('member_edit', args=[self.member.pk])
        self.login('clerk')
        self.client.post(url, form_data(first_name='Grace', last_name='Mwangi', phone='0712345678',
                                        residence='Ruaka'))
        self.member.refresh_from_db()
        self.assertEqual(self.member.residence, 'Ruaka')
        self.client.logout()
        self.login('pastor')
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_status_change_only_by_clerk(self):
        url = reverse('member_status', args=[self.member.pk])
        self.login('treasurer')
        self.assertEqual(self.client.post(url, {'status': 'inactive'}).status_code, 403)
        self.client.logout()
        self.login('clerk')
        self.client.post(url, {'status': 'inactive'})
        self.member.refresh_from_db()
        self.assertEqual(self.member.status, 'inactive')


class MemberSearchTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_user('clerk', password='Pass12345!', role='clerk')
        make_member(first_name='Grace', last_name='Mwangi', phone='0711111111')
        make_member(first_name='Peter', last_name='Kamau', phone='0722222222', status='inactive')

    def setUp(self):
        self.client.login(username='clerk', password='Pass12345!')

    def names(self, **params):
        response = self.client.get(reverse('member_list'), params)
        return [m.first_name for m in response.context['page_obj']]

    def test_search_by_full_name(self):
        self.assertEqual(self.names(q='grace mwangi'), ['Grace'])

    def test_search_by_phone(self):
        self.assertEqual(self.names(q='0722'), ['Peter'])

    def test_filter_by_status(self):
        self.assertEqual(self.names(status='inactive'), ['Peter'])

    def test_no_match(self):
        self.assertEqual(self.names(q='zzz'), [])


class DepartmentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_user('clerk', password='Pass12345!', role='clerk')

    def setUp(self):
        self.client.login(username='clerk', password='Pass12345!')

    def test_default_departments_exist(self):
        self.assertTrue(Department.objects.filter(name='Pathfinders').exists())
        self.assertGreaterEqual(Department.objects.count(), 5)

    def test_clerk_assigns_ministries_when_registering(self):
        youth = Department.objects.get(name='Youth Ministry')
        music = Department.objects.get(name='Music Ministry')
        self.client.post(reverse('member_create'), form_data(departments=[youth.pk, music.pk]))
        member = Member.objects.get(first_name='John')
        self.assertEqual(set(member.departments.all()), {youth, music})

    def test_filter_list_by_department(self):
        youth = Department.objects.get(name='Youth Ministry')
        a = make_member(first_name='Anna', phone='0700000010')
        make_member(first_name='Brian', phone='0700000011')
        a.departments.add(youth)
        response = self.client.get(reverse('member_list'), {'department': youth.pk})
        self.assertEqual([m.first_name for m in response.context['page_obj']], ['Anna'])


class TransferTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for role in ['clerk', 'treasurer', 'pastor', 'member', 'admin']:
            User.objects.create_user(role, password='Pass12345!', role=role)
        cls.member = make_member()

    def login(self, role):
        self.client.logout()
        self.client.login(username=role, password='Pass12345!')

    def out_data(self, **extra):
        data = {'church': 'Sample SDA Church, Mombasa', 'transfer_date': '2026-11-01', 'reason': 'Relocating'}
        data.update(extra)
        return data

    def test_transfer_out_updates_status_and_creates_record(self):
        self.login('clerk')
        url = reverse('member_transfer_out', args=[self.member.pk])
        response = self.client.post(url, self.out_data())
        transfer = Transfer.objects.get(member=self.member)
        self.assertRedirects(response, reverse('transfer_letter', args=[transfer.pk]))
        self.member.refresh_from_db()
        self.assertEqual(self.member.status, 'transferred')
        self.assertEqual(transfer.direction, 'out')
        self.assertEqual(transfer.recorded_by.username, 'clerk')

    def test_transfer_letter_contents(self):
        self.login('clerk')
        self.client.post(reverse('member_transfer_out', args=[self.member.pk]), self.out_data())
        transfer = Transfer.objects.get()
        html = self.client.get(reverse('transfer_letter', args=[transfer.pk])).content.decode()
        for text in ['Grace Mwangi', self.member.member_number, 'Sample SDA Church, Mombasa', transfer.reference]:
            self.assertIn(text, html)

    def test_letter_still_prints_if_the_recording_user_is_gone(self):
        transfer = Transfer.objects.create(member=self.member, direction='out', church='Sample Church',
                                           recorded_by=None)
        self.login('clerk')
        self.assertEqual(self.client.get(reverse('transfer_letter', args=[transfer.pk])).status_code, 200)

    def test_cannot_transfer_a_member_twice(self):
        self.login('clerk')
        url = reverse('member_transfer_out', args=[self.member.pk])
        self.client.post(url, self.out_data())
        self.client.post(url, self.out_data(church='Another Church'))
        self.assertEqual(Transfer.objects.count(), 1)

    def test_only_clerk_can_transfer_or_print_letters(self):
        self.login('clerk')
        self.client.post(reverse('member_transfer_out', args=[self.member.pk]), self.out_data())
        transfer = Transfer.objects.get()
        fresh = make_member(first_name='Peter', phone='0700000099')
        for role in ['treasurer', 'pastor', 'member', 'admin']:
            self.login(role)
            self.assertEqual(self.client.get(reverse('member_transfer_out', args=[fresh.pk])).status_code, 403, role)
            self.assertEqual(self.client.get(reverse('transfer_letter', args=[transfer.pk])).status_code, 403, role)

    def test_status_form_does_not_offer_transferred_out(self):
        self.login('clerk')
        self.client.post(reverse('member_status', args=[self.member.pk]), {'status': 'transferred'})
        self.member.refresh_from_db()
        self.assertEqual(self.member.status, 'active')

    def test_transfer_in_recorded_at_registration(self):
        self.login('clerk')
        self.client.post(reverse('member_create'), form_data(transferred_from='Sample SDA Church, Kisumu'))
        member = Member.objects.get(first_name='John')
        transfer = member.transfers.get()
        self.assertEqual(transfer.direction, 'in')
        self.assertEqual(transfer.church, 'Sample SDA Church, Kisumu')

    def test_history_visible_to_pastor(self):
        self.login('clerk')
        self.client.post(reverse('member_transfer_out', args=[self.member.pk]), self.out_data())
        self.login('pastor')
        html = self.client.get(reverse('member_detail', args=[self.member.pk])).content.decode()
        self.assertIn('Transfer history', html)
        self.assertIn('Sample SDA Church, Mombasa', html)
        self.assertNotIn('Letter</a>', html)


class ImportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for role in ['clerk', 'treasurer']:
            User.objects.create_user(role, password='Pass12345!', role=role)

    def setUp(self):
        self.client.login(username='clerk', password='Pass12345!')

    def upload(self, content, name='members.csv'):
        file = SimpleUploadedFile(name, content if isinstance(content, bytes) else content.encode())
        return self.client.post(reverse('member_import'), {'file': file})

    def test_csv_import_creates_members(self):
        csv_text = ('first_name,last_name,gender,phone,date_of_birth,joined_date\n'
                    'Esther,Wanjiku,Female,0711000001,14/03/1985,20/06/2015\n'
                    'Samuel,Kiptoo,M,254711000002,1990-05-05,\n')
        response = self.upload(csv_text.replace('254711000002', '+254711000002'))
        self.assertEqual(response.context['result']['created'], 2)
        esther = Member.objects.get(first_name='Esther')
        self.assertEqual(str(esther.date_of_birth), '1985-03-14')
        self.assertEqual(esther.gender, 'F')
        self.assertTrue(esther.member_number.startswith('SDA-'))

    def test_header_aliases_are_understood(self):
        response = self.upload('First Name,Surname,Mobile,Sex\nRuth,Achieng,0711000003,F\n')
        self.assertEqual(response.context['result']['created'], 1)

    def test_bad_rows_are_skipped_and_reported(self):
        make_member(first_name='Faith', last_name='Kamau', phone='0711000004')
        csv_text = ('first_name,last_name,gender,phone\n'
                    'Faith,Kamau,F,0711000004\n'      # duplicate
                    'Daniel,Omondi,M,12\n'            # bad phone
                    'Mercy,Nyambura,F,0711000005\n')  # good
        result = self.upload(csv_text).context['result']
        self.assertEqual(result['created'], 1)
        self.assertEqual([row for row, _, _ in result['skipped']], [2, 3])

    def test_duplicate_inside_the_same_file_is_caught(self):
        csv_text = 'first_name,last_name,gender,phone\nJoseph,Mwangi,M,0711000006\nJoseph,Mwangi,M,0711000006\n'
        result = self.upload(csv_text).context['result']
        self.assertEqual((result['created'], len(result['skipped'])), (1, 1))

    def test_missing_required_column_is_rejected(self):
        response = self.upload('first_name,last_name,gender\nA,B,M\n')
        self.assertEqual(Member.objects.count(), 0)
        self.assertContains(response, 'Missing required column')

    def test_wrong_file_type_rejected(self):
        response = self.upload('hello', name='members.pdf')
        self.assertEqual(Member.objects.count(), 0)
        self.assertContains(response, 'Upload a .csv or .xlsx file')

    @unittest.skipUnless(openpyxl, 'openpyxl not installed')
    def test_xlsx_import_keeps_leading_zero_and_dates(self):
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        sheet.append(['first_name', 'last_name', 'gender', 'phone', 'date_of_birth'])
        sheet.append(['Grace', 'Otieno', 'F', 711000007, datetime.date(1988, 2, 1)])   # Excel dropped the 0
        buffer = io.BytesIO()
        workbook.save(buffer)
        result = self.upload(buffer.getvalue(), name='members.xlsx').context['result']
        self.assertEqual(result['created'], 1)
        member = Member.objects.get(first_name='Grace')
        self.assertEqual(member.phone, '0711000007')
        self.assertEqual(str(member.date_of_birth), '1988-02-01')

    def test_template_download_and_permissions(self):
        response = self.client.get(reverse('member_import_template'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('first_name', response.content.decode())
        self.client.logout()
        self.client.login(username='treasurer', password='Pass12345!')
        self.assertEqual(self.client.get(reverse('member_import')).status_code, 403)
        self.assertEqual(self.client.get(reverse('member_import_template')).status_code, 403)


class LoginLinkTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_user('clerk', password='Pass12345!', role='clerk')
        cls.alice = User.objects.create_user('alice', password='Pass12345!', role='member')
        cls.treasurer = User.objects.create_user('treasurer', password='Pass12345!', role='treasurer')

    def setUp(self):
        self.client.login(username='clerk', password='Pass12345!')

    def test_clerk_links_a_member_login_when_registering(self):
        self.client.post(reverse('member_create'), form_data(login_account=self.alice.pk))
        self.assertEqual(Member.objects.get(first_name='John').user, self.alice)
        self.assertEqual(self.alice.linked_member.first_name, 'John')

    def test_clerk_can_unlink_again(self):
        member = make_member(user=self.alice)
        self.client.post(reverse('member_edit', args=[member.pk]),
                         form_data(first_name='Grace', last_name='Mwangi', phone='0712345678', login_account=''))
        member.refresh_from_db()
        self.assertIsNone(member.user)

    def test_only_free_member_logins_are_offered(self):
        make_member(user=self.alice)
        form = MemberForm()
        self.assertEqual(list(form.fields['login_account'].queryset), [])      # alice taken, treasurer is not a Member login
        self.assertFalse(MemberForm(form_data(login_account=self.treasurer.pk)).is_valid())

    def test_a_login_cannot_be_linked_to_two_members(self):
        make_member(user=self.alice)
        self.assertFalse(MemberForm(form_data(login_account=self.alice.pk)).is_valid())
