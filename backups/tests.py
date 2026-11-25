import io
import json
import shutil
import tempfile
from decimal import Decimal
from pathlib import Path

from django.core import management
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from accounts.models import User
from audit.models import AuditEntry
from finance.models import Category, Contribution
from members.models import Member

from . import services

PW = 'Pass12345!'


class TempDirMixin:
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.override = override_settings(BACKUP_DIR=Path(self.tmp))
        self.override.enable()

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.tmp, ignore_errors=True)
        super().tearDown()


def make_users():
    for role in ['admin', 'treasurer', 'clerk', 'member', 'pastor']:
        User.objects.create_user(role, password=PW, role=role)


class AccessTests(TempDirMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        make_users()

    def test_only_the_administrator_can_use_backups(self):
        path = services.create_backup()
        for role in ['treasurer', 'clerk', 'member', 'pastor']:
            self.client.logout()
            self.client.login(username=role, password=PW)
            self.assertEqual(self.client.get(reverse('backup_home')).status_code, 403, role)
            self.assertEqual(self.client.post(reverse('backup_create')).status_code, 403, role)
            self.assertEqual(self.client.get(reverse('backup_download', args=[path.name])).status_code, 403, role)
            self.assertEqual(self.client.post(reverse('backup_restore', args=[path.name]), {'confirm': 'RESTORE'}).status_code, 403, role)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('backup_home')).status_code, 302)

    def test_backup_page_and_dashboard_link(self):
        self.client.login(username='admin', password=PW)
        self.assertContains(self.client.get(reverse('backup_home')), 'No backups yet')
        dash = self.client.get(reverse('dashboard_admin'))
        self.assertContains(dash, 'No backup has been made yet')
        self.assertContains(dash, reverse('backup_home'))


class CreateAndDownloadTests(TempDirMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        make_users()
        Member.objects.create(first_name='Grace', last_name='Mwangi', gender='F', phone='0711000001')

    def setUp(self):
        super().setUp()
        self.client.login(username='admin', password=PW)

    def test_create_makes_a_file_with_the_data_and_is_audited(self):
        self.client.post(reverse('backup_create'))
        files = services.list_backups()
        self.assertEqual(len(files), 1)
        text = (Path(self.tmp) / files[0]['name']).read_text()
        self.assertIn('Mwangi', text)
        self.assertNotIn('"model": "sessions.session"', text)
        self.assertTrue(AuditEntry.objects.filter(action='backup created').exists())
        audit = AuditEntry.objects.get(action='backup created')
        self.assertNotIn('Mwangi', f'{audit.detail}{audit.target_label}')

    def test_page_lists_it_and_dashboard_shows_last_backup(self):
        self.client.post(reverse('backup_create'))
        self.assertContains(self.client.get(reverse('backup_home')), files_name(services))
        self.assertContains(self.client.get(reverse('dashboard_admin')), 'Last backup')

    def test_download_works_and_rejects_bad_names(self):
        path = services.create_backup()
        response = self.client.get(reverse('backup_download', args=[path.name]))
        self.assertEqual(response.status_code, 200)
        self.assertIn('attachment', response['Content-Disposition'])
        for bad in ['..%2F..%2Fsettings.py', 'passwd', 'x.json', 'backup-1-2.json']:
            self.assertEqual(self.client.get(f'/backups/{bad}/download/', follow=False).status_code in (302, 404), True, bad)
        self.assertTrue(AuditEntry.objects.filter(action='backup downloaded').exists())

    def test_backup_db_command_keeps_only_the_newest(self):
        for _ in range(3):
            management.call_command('backup_db', keep=2, stdout=io.StringIO())
        self.assertEqual(len([b for b in services.list_backups() if b['kind'] == 'backup']), 2)


def files_name(services_module):
    return services_module.list_backups()[0]['name']


class CheckFileTests(TempDirMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        make_users()

    def write(self, content):
        path = Path(self.tmp) / 'x.json'
        path.write_text(content)
        return path

    def test_rejects_junk_and_foreign_files(self):
        for content in ['not json', '{"a": 1}', '[1, 2]', json.dumps([{'model': 'nope.thing', 'fields': {}}]),
                        json.dumps([{'model': 'members.member', 'pk': 1, 'fields': {}}])]:
            with self.assertRaises(services.BackupError, msg=content):
                services.check_backup_file(self.write(content))

    def test_accepts_a_real_backup(self):
        path = services.create_backup()
        self.assertGreater(services.check_backup_file(path), 0)


class RestoreTests(TempDirMixin, TransactionTestCase):
    def setUp(self):
        super().setUp()
        make_users()
        self.grace = Member.objects.create(first_name='Grace', last_name='Mwangi', gender='F', phone='0711000001')
        self.tithe, _ = Category.objects.get_or_create(code='TITHE', defaults={'name': 'Tithe'})
        Contribution.objects.create(member=self.grace, category=self.tithe, amount=Decimal('1000'))
        self.client.login(username='admin', password=PW)

    def test_restore_brings_back_deleted_data_and_makes_a_safety_copy(self):
        path = services.create_backup()
        Member.objects.create(first_name='Later', last_name='Added', gender='M', phone='0799999999')
        Contribution.objects.all().delete()
        response = self.client.post(reverse('backup_restore', args=[path.name]), {'confirm': 'RESTORE'})
        self.assertRedirects(response, reverse('login'))
        self.assertEqual(Member.objects.count(), 1)
        self.assertEqual(Contribution.objects.get().amount, Decimal('1000'))
        self.assertTrue(User.objects.filter(username='admin').exists())
        self.assertTrue(User.objects.get(username='admin').check_password(PW))
        self.assertTrue(any(b['kind'] == 'before' for b in services.list_backups()))
        self.assertTrue(Category.objects.filter(code='TITHE').exists())

    def test_safety_copy_holds_the_data_from_before_the_restore(self):
        path = services.create_backup()
        Member.objects.create(first_name='Later', last_name='Added', gender='M', phone='0799999999')
        self.client.post(reverse('backup_restore', args=[path.name]), {'confirm': 'RESTORE'})
        safety = [b for b in services.list_backups() if b['kind'] == 'before'][0]
        self.assertIn('Added', (Path(self.tmp) / safety['name']).read_text())

    def test_needs_the_confirmation_word(self):
        path = services.create_backup()
        Member.objects.create(first_name='Later', last_name='Added', gender='M', phone='0799999999')
        for word in ['', 'restore', 'yes']:
            self.client.post(reverse('backup_restore', args=[path.name]), {'confirm': word})
        self.assertEqual(Member.objects.count(), 2)

    def test_restore_from_an_uploaded_file(self):
        path = services.create_backup()
        content = path.read_bytes()
        Contribution.objects.all().delete()
        Member.objects.all().delete()
        upload = SimpleUploadedFile('mine.json', content)
        response = self.client.post(reverse('backup_upload_restore'), {'file': upload, 'confirm': 'RESTORE'})
        self.assertRedirects(response, reverse('login'))
        self.assertEqual(Member.objects.count(), 1)

    def test_bad_upload_changes_nothing(self):
        upload = SimpleUploadedFile('bad.json', b'this is not a backup')
        self.client.post(reverse('backup_upload_restore'), {'file': upload, 'confirm': 'RESTORE'})
        self.assertEqual(Member.objects.count(), 1)
        self.assertFalse(any(b['kind'] == 'uploaded' for b in services.list_backups()))
        self.assertFalse(any(b['kind'] == 'before' for b in services.list_backups()))

    def test_failed_restore_is_undone(self):
        path = services.create_backup()
        data = json.loads(path.read_text())
        for item in data:                      # a record pointing at a member that does not exist
            if item['model'] == 'finance.contribution':
                item['fields']['member'] = 99999
        path.write_text(json.dumps(data))
        Member.objects.create(first_name='Later', last_name='Added', gender='M', phone='0799999999')
        self.client.post(reverse('backup_restore', args=[path.name]), {'confirm': 'RESTORE'})
        self.assertEqual(Member.objects.count(), 2)       # still the pre-restore state
        self.assertTrue(User.objects.filter(username='admin').exists())
