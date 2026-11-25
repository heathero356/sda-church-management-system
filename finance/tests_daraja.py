import json
from decimal import Decimal
from unittest import mock

import requests
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from members.models import Member

from . import daraja
from .models import Category, Contribution, MpesaPayment, StkRequest

PW = 'Pass12345!'
SECRET = 'abc123def456ghi789'
CONFIG = dict(DARAJA_ENV='sandbox', DARAJA_CONSUMER_KEY='ck', DARAJA_CONSUMER_SECRET='CONSUMERSECRETVALUE', DARAJA_SHORTCODE='174379',
              DARAJA_PASSKEY='PASSKEYVALUE9', DARAJA_CALLBACK_BASE_URL='https://church.example', DARAJA_CALLBACK_SECRET=SECRET)


class Resp:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status

    def json(self):
        return self.data


def fake_net(**routes):
    """A stand-in for requests.request that answers by URL ending."""
    calls = []

    def fake(method, url, **kwargs):
        calls.append((method, url, kwargs))
        for ending, reply in routes.items():
            if url.endswith(ending):
                if isinstance(reply, Exception):
                    raise reply
                return reply
        raise AssertionError(f'unexpected call {url}')
    fake.calls = calls
    return fake


TOKEN = Resp({'access_token': 'TOK', 'expires_in': '3599'})
STK_OK = Resp({'MerchantRequestID': 'M1', 'CheckoutRequestID': 'ws_CO_1', 'ResponseCode': '0',
               'ResponseDescription': 'Success', 'CustomerMessage': 'Success'})


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        for role in ['treasurer', 'clerk', 'member', 'admin', 'pastor']:
            User.objects.create_user(role, password=PW, role=role)
        cls.grace = Member.objects.create(first_name='Grace', last_name='Mwangi', gender='F', phone='0711000001',
                                          user=User.objects.get(username='member'))
        cls.tithe = Category.objects.get(code='TITHE')

    def setUp(self):
        cache.clear()

    def login(self, role):
        self.client.logout()
        self.client.login(username=role, password=PW)


@override_settings(**CONFIG)
class ClientTests(Base):
    def test_configuration_checks(self):
        self.assertTrue(daraja.is_configured())
        with override_settings(DARAJA_PASSKEY=''):
            self.assertFalse(daraja.is_configured())
            self.assertEqual(daraja.missing_settings(), ['DARAJA_PASSKEY'])

    def test_secret_rules(self):
        self.assertEqual(daraja.callback_secret_problem(), '')
        for bad in ['short', 'has-dashes-in-it-123456', 'mpesasecret12345678']:
            with override_settings(DARAJA_CALLBACK_SECRET=bad):
                self.assertTrue(daraja.callback_secret_problem(), bad)

    def test_callback_addresses_avoid_forbidden_words(self):
        for name in ('daraja_stk_callback', 'daraja_c2b_confirmation', 'daraja_c2b_validation'):
            url = daraja.callback_url(name).lower()
            self.assertTrue(url.startswith('https://church.example/hooks/'))
            for word in daraja.FORBIDDEN_WORDS:
                self.assertNotIn(word, url, name)

    def test_token_is_fetched_with_basic_auth_and_cached(self):
        net = fake_net(**{'/oauth/v1/generate': TOKEN})
        with mock.patch('requests.request', net):
            self.assertEqual(daraja.access_token(), 'TOK')
            self.assertEqual(daraja.access_token(), 'TOK')
        self.assertEqual(len(net.calls), 1)
        method, url, kwargs = net.calls[0]
        self.assertEqual(url, 'https://sandbox.safaricom.co.ke/oauth/v1/generate')
        self.assertEqual(kwargs['auth'], ('ck', 'CONSUMERSECRETVALUE'))

    def test_production_uses_the_live_host(self):
        with override_settings(DARAJA_ENV='production'):
            self.assertEqual(daraja.host(), 'https://api.safaricom.co.ke')

    def test_stk_push_body(self):
        net = fake_net(**{'/oauth/v1/generate': TOKEN, '/stkpush/v1/processrequest': STK_OK})
        with mock.patch('requests.request', net):
            reply = daraja.stk_push('254711000001', 500, 'TITHE')
        self.assertEqual(reply['CheckoutRequestID'], 'ws_CO_1')
        _, url, kwargs = net.calls[-1]
        body = kwargs['json']
        self.assertEqual(kwargs['headers']['Authorization'], 'Bearer TOK')
        self.assertEqual(body['BusinessShortCode'], '174379')
        self.assertEqual(body['Amount'], 500)
        self.assertEqual(body['PartyA'], '254711000001')
        self.assertEqual(body['PhoneNumber'], '254711000001')
        self.assertEqual(body['AccountReference'], 'TITHE')
        self.assertEqual(body['TransactionType'], 'CustomerPayBillOnline')
        self.assertTrue(body['CallBackURL'].startswith('https://church.example/hooks/' + SECRET))
        import base64
        self.assertEqual(base64.b64decode(body['Password']).decode(), '174379PASSKEYVALUE9' + body['Timestamp'])
        self.assertEqual(len(body['Timestamp']), 14)

    def test_errors_become_plain_messages(self):
        with mock.patch('requests.request', fake_net(**{'/oauth/v1/generate': requests.ConnectionError()})):
            with self.assertRaisesMessage(daraja.DarajaError, 'Could not reach Safaricom'):
                daraja.access_token(force=True)
        with mock.patch('requests.request', fake_net(**{'/oauth/v1/generate': Resp({'errorMessage': 'Bad key'}, 400)})):
            with self.assertRaisesMessage(daraja.DarajaError, 'Bad key'):
                daraja.access_token(force=True)
        cache.clear()
        net = fake_net(**{'/oauth/v1/generate': TOKEN, '/stkpush/v1/processrequest': Resp({'ResponseCode': '1', 'ResponseDescription': 'Nope'})})
        with mock.patch('requests.request', net):
            with self.assertRaisesMessage(daraja.DarajaError, 'Nope'):
                daraja.stk_push('254711000001', 5, 'TITHE')

    def test_register_urls_body(self):
        net = fake_net(**{'/oauth/v1/generate': TOKEN, '/c2b/v1/registerurl': Resp({'ResponseCode': '0'})})
        with mock.patch('requests.request', net):
            daraja.register_c2b_urls()
        body = net.calls[-1][2]['json']
        self.assertEqual(body['ShortCode'], '174379')
        self.assertEqual(body['ResponseType'], 'Completed')
        self.assertTrue(body['ConfirmationURL'].endswith('/c2b/confirmation/'))

    def test_time_parsing(self):
        self.assertEqual(daraja.parse_time('20261124153045').strftime('%H:%M:%S'), '15:30:45')
        self.assertTrue(daraja.parse_time('garbage'))


@override_settings(**CONFIG)
class PromptTests(Base):
    def net(self):
        return fake_net(**{'/oauth/v1/generate': TOKEN, '/stkpush/v1/processrequest': STK_OK})

    def test_member_sends_a_prompt_to_themselves(self):
        self.login('member')
        with mock.patch('requests.request', self.net()):
            response = self.client.post(reverse('give_online'), {'category': self.tithe.pk, 'amount': '750', 'phone': '0711 000 001'})
        stk = StkRequest.objects.get()
        self.assertRedirects(response, reverse('stk_wait', args=[stk.pk]))
        self.assertEqual((stk.member, stk.amount, stk.phone, stk.status), (self.grace, 750, '254711000001', 'pending'))
        self.assertContains(self.client.get(reverse('stk_wait', args=[stk.pk])), 'Enter your M-Pesa PIN')

    def test_blank_phone_uses_the_member_record(self):
        self.login('member')
        with mock.patch('requests.request', self.net()):
            self.client.post(reverse('give_online'), {'category': self.tithe.pk, 'amount': '100', 'phone': ''})
        self.assertEqual(StkRequest.objects.get().phone, '254711000001')

    def test_validation(self):
        self.login('member')
        net = self.net()
        with mock.patch('requests.request', net):
            for data in ({'amount': '0', 'phone': ''}, {'amount': '200000', 'phone': ''},
                         {'amount': '10.5', 'phone': ''}, {'amount': '100', 'phone': '12345'},
                         {'amount': '100', 'phone': '0412345678'}):
                self.client.post(reverse('give_online'), {'category': self.tithe.pk, **data})
        self.assertEqual(StkRequest.objects.count(), 0)
        self.assertEqual(net.calls, [])

    def test_second_prompt_within_two_minutes_is_refused(self):
        self.login('member')
        with mock.patch('requests.request', self.net()):
            self.client.post(reverse('give_online'), {'category': self.tithe.pk, 'amount': '100', 'phone': ''})
            response = self.client.post(reverse('give_online'), {'category': self.tithe.pk, 'amount': '100', 'phone': ''})
        self.assertContains(response, 'just sent')
        self.assertEqual(StkRequest.objects.count(), 1)

    def test_unlinked_login_and_unconfigured_system(self):
        self.login('clerk')
        self.assertContains(self.client.get(reverse('give_online')), 'linked')
        self.login('member')
        with override_settings(DARAJA_PASSKEY=''):
            self.assertContains(self.client.get(reverse('give_online')), 'not set up')

    def test_safaricom_refusal_is_shown_and_nothing_saved(self):
        self.login('member')
        net = fake_net(**{'/oauth/v1/generate': TOKEN, '/stkpush/v1/processrequest': Resp({'errorMessage': 'Bad Request'}, 400)})
        with mock.patch('requests.request', net):
            response = self.client.post(reverse('give_online'), {'category': self.tithe.pk, 'amount': '100', 'phone': ''})
        self.assertContains(response, 'Bad Request')
        self.assertEqual(StkRequest.objects.count(), 0)

    def test_treasurer_sends_for_a_member(self):
        self.login('treasurer')
        with mock.patch('requests.request', self.net()):
            self.client.post(reverse('prompt_member'), {'member': self.grace.pk, 'category': self.tithe.pk, 'amount': '300', 'phone': ''})
        stk = StkRequest.objects.get()
        self.assertEqual(stk.requested_by.username, 'treasurer')
        self.assertContains(self.client.get(reverse('prompt_list')), 'Grace Mwangi')

    def test_wait_page_is_private(self):
        stk = StkRequest.objects.create(member=self.grace, category=self.tithe, amount=10, phone='254711000001', checkout_request_id='x1')
        for role in ['clerk', 'pastor', 'admin']:
            self.login(role)
            self.assertEqual(self.client.get(reverse('stk_wait', args=[stk.pk])).status_code, 403, role)
        other = User.objects.create_user('m2', password=PW, role='member')
        Member.objects.create(first_name='Pete', last_name='O', gender='M', phone='0722000002', user=other)
        self.client.login(username='m2', password=PW)
        self.assertEqual(self.client.get(reverse('stk_wait', args=[stk.pk])).status_code, 403)
        self.login('member')
        self.assertEqual(self.client.get(reverse('stk_wait', args=[stk.pk])).status_code, 200)

    def test_prompt_pages_are_for_the_treasurer_only(self):
        for role in ['clerk', 'pastor', 'member', 'admin']:
            self.login(role)
            for name in ('prompt_list', 'prompt_member'):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403, (role, name))

    def test_check_with_safaricom(self):
        stk = StkRequest.objects.create(member=self.grace, category=self.tithe, amount=10, phone='254711000001', checkout_request_id='x1')
        self.login('treasurer')
        net = fake_net(**{'/oauth/v1/generate': TOKEN, '/stkpushquery/v1/query': Resp({'ResultCode': '1032', 'ResultDesc': 'Request cancelled by user'})})
        with mock.patch('requests.request', net):
            self.client.post(reverse('prompt_check', args=[stk.pk]))
        stk.refresh_from_db()
        self.assertEqual(stk.status, 'cancelled')


def stk_body(checkout='ws_CO_1', code=0, receipt='SJK4A1B2C3', amount=500, phone=711000001 + 254000000000):
    body = {'MerchantRequestID': 'M1', 'CheckoutRequestID': checkout, 'ResultCode': code,
            'ResultDesc': 'The service request is processed successfully.' if code == 0 else 'Request cancelled by user'}
    if code == 0:
        body['CallbackMetadata'] = {'Item': [
            {'Name': 'Amount', 'Value': amount}, {'Name': 'MpesaReceiptNumber', 'Value': receipt},
            {'Name': 'TransactionDate', 'Value': 20261124153045}, {'Name': 'PhoneNumber', 'Value': phone}]}
    return {'Body': {'stkCallback': body}}


@override_settings(**CONFIG)
class CallbackTests(Base):
    def setUp(self):
        super().setUp()
        self.stk = StkRequest.objects.create(member=self.grace, category=self.tithe, amount=500,
                                             phone='254711000001', checkout_request_id='ws_CO_1')
        self.url = reverse('daraja_stk_callback', kwargs={'secret': SECRET})
        self.anon = Client(enforce_csrf_checks=True)       # Safaricom has no CSRF token

    def post(self, body, url=None, client=None):
        return (client or self.anon).post(url or self.url, data=json.dumps(body), content_type='application/json')

    def test_successful_payment_creates_the_giving_record_and_receipt(self):
        response = self.post(stk_body())
        self.assertEqual(response.json(), {'ResultCode': 0, 'ResultDesc': 'Accepted'})
        self.stk.refresh_from_db()
        self.assertEqual((self.stk.status, self.stk.mpesa_receipt), ('paid', 'SJK4A1B2C3'))
        contribution = Contribution.objects.get()
        self.assertEqual((contribution.member, contribution.category, contribution.amount, contribution.method),
                         (self.grace, self.tithe, Decimal('500'), 'mpesa'))
        self.assertTrue(contribution.receipt_number)
        payment = MpesaPayment.objects.get()
        self.assertEqual((payment.status, payment.contribution), ('matched', contribution))
        self.assertEqual(timezone.localtime(payment.paid_at).strftime('%Y-%m-%d %H:%M'), '2026-11-24 15:30')

    def test_paying_from_a_different_phone_is_still_matched_by_the_prompt(self):
        self.post(stk_body(phone=254799999999))
        self.assertEqual(MpesaPayment.objects.get().status, 'matched')
        self.assertEqual(Contribution.objects.get().member, self.grace)

    def test_the_same_callback_twice_makes_one_record(self):
        self.post(stk_body())
        self.post(stk_body())
        self.assertEqual(Contribution.objects.count(), 1)
        self.assertEqual(MpesaPayment.objects.count(), 1)

    def test_cancelled_by_the_member(self):
        self.post(stk_body(code=1032))
        self.stk.refresh_from_db()
        self.assertEqual(self.stk.status, 'cancelled')
        self.assertEqual(Contribution.objects.count(), 0)

    def test_other_failures(self):
        self.post(stk_body(code=1))
        self.stk.refresh_from_db()
        self.assertEqual(self.stk.status, 'failed')

    def test_unknown_request_is_ignored(self):
        self.assertEqual(self.post(stk_body(checkout='nope')).status_code, 200)
        self.assertEqual(Contribution.objects.count(), 0)

    def test_wrong_secret_looks_like_nothing_is_there(self):
        url = reverse('daraja_stk_callback', kwargs={'secret': 'wrongwrongwrong'})
        self.assertEqual(self.post(stk_body(), url=url).status_code, 404)
        self.stk.refresh_from_db()
        self.assertEqual(self.stk.status, 'pending')
        self.assertEqual(Contribution.objects.count(), 0)

    def test_get_and_bad_bodies_are_refused(self):
        self.assertEqual(self.anon.get(self.url).status_code, 404)
        self.assertEqual(self.anon.post(self.url, data='not json', content_type='application/json').status_code, 400)
        self.assertEqual(self.post({'Body': {}}).status_code, 400)

    def test_success_without_a_receipt_is_not_recorded(self):
        body = stk_body()
        body['Body']['stkCallback']['CallbackMetadata']['Item'] = [{'Name': 'Amount', 'Value': 500}]
        self.post(body)
        self.assertEqual(Contribution.objects.count(), 0)
        self.stk.refresh_from_db()
        self.assertEqual(self.stk.status, 'failed')

    def test_nothing_works_when_not_configured(self):
        with override_settings(DARAJA_PASSKEY=''):
            self.assertEqual(self.post(stk_body()).status_code, 404)


@override_settings(**CONFIG)
class C2BTests(Base):
    def setUp(self):
        super().setUp()
        self.confirm = reverse('daraja_c2b_confirmation', kwargs={'secret': SECRET})
        self.validate = reverse('daraja_c2b_validation', kwargs={'secret': SECRET})
        self.anon = Client(enforce_csrf_checks=True)

    def body(self, **extra):
        data = {'TransactionType': 'Pay Bill', 'TransID': 'RKTQDM7W6S', 'TransTime': '20261124101530',
                'TransAmount': '1500.00', 'BusinessShortCode': '174379', 'BillRefNumber': 'TITHE',
                'MSISDN': '254711000001', 'FirstName': 'Grace', 'MiddleName': '', 'LastName': 'Mwangi'}
        data.update(extra)
        return json.dumps(data)

    def test_payment_with_known_phone_and_category_is_matched_automatically(self):
        response = self.anon.post(self.confirm, data=self.body(), content_type='application/json')
        self.assertEqual(response.json()['ResultCode'], 0)
        payment = MpesaPayment.objects.get()
        self.assertEqual((payment.transaction_code, payment.amount, payment.status), ('RKTQDM7W6S', Decimal('1500.00'), 'matched'))
        self.assertEqual(Contribution.objects.get().member, self.grace)

    def test_unknown_sender_waits_for_the_treasurer(self):
        self.anon.post(self.confirm, data=self.body(MSISDN='254799000000', BillRefNumber='hello'), content_type='application/json')
        payment = MpesaPayment.objects.get()
        self.assertEqual(payment.status, 'unmatched')
        self.assertEqual(Contribution.objects.count(), 0)

    def test_hashed_phone_does_not_crash(self):
        self.anon.post(self.confirm, data=self.body(MSISDN='a1b2c3d4e5f6a7b8c9d0'), content_type='application/json')
        self.assertEqual(MpesaPayment.objects.get().status, 'unmatched')

    def test_duplicates_are_ignored(self):
        for _ in range(2):
            self.anon.post(self.confirm, data=self.body(), content_type='application/json')
        self.assertEqual(MpesaPayment.objects.count(), 1)

    def test_other_shortcodes_and_bad_data_are_not_recorded(self):
        self.anon.post(self.confirm, data=self.body(BusinessShortCode='999999'), content_type='application/json')
        self.assertEqual(MpesaPayment.objects.count(), 0)
        for bad in (self.body(TransAmount='abc'), self.body(TransAmount='0'), self.body(TransID='')):
            self.assertEqual(self.anon.post(self.confirm, data=bad, content_type='application/json').status_code, 400)
        self.assertEqual(MpesaPayment.objects.count(), 0)

    def test_wrong_secret(self):
        url = reverse('daraja_c2b_confirmation', kwargs={'secret': 'wrongwrongwrong'})
        self.assertEqual(self.anon.post(url, data=self.body(), content_type='application/json').status_code, 404)

    def test_validation_accepts(self):
        self.assertEqual(self.anon.post(self.validate, data=self.body(), content_type='application/json').json()['ResultCode'], '0')


@override_settings(**CONFIG)
class AdminPageTests(Base):
    def test_only_the_administrator_sees_the_connection_page(self):
        for role in ['clerk', 'treasurer', 'pastor', 'member']:
            self.login(role)
            self.assertEqual(self.client.get(reverse('daraja_status')).status_code, 403, role)
            self.assertEqual(self.client.post(reverse('daraja_test')).status_code, 403, role)
        self.login('admin')
        page = self.client.get(reverse('daraja_status'))
        self.assertContains(page, 'sandbox')
        self.assertContains(page, f'/hooks/{SECRET}/stk/')
        self.assertNotContains(page, 'CONSUMERSECRETVALUE')        # secrets are never shown
        self.assertNotContains(page, 'PASSKEYVALUE9')

    def test_not_set_up_message_lists_whats_missing(self):
        self.login('admin')
        with override_settings(DARAJA_PASSKEY='', DARAJA_CONSUMER_KEY=''):
            page = self.client.get(reverse('daraja_status'))
        self.assertContains(page, 'DARAJA_PASSKEY')
        self.assertContains(page, 'not set up')

    def test_test_connection_and_register(self):
        self.login('admin')
        with mock.patch('requests.request', fake_net(**{'/oauth/v1/generate': TOKEN})):
            response = self.client.post(reverse('daraja_test'), follow=True)
        self.assertContains(response, 'Connected')
        cache.clear()
        net = fake_net(**{'/oauth/v1/generate': TOKEN, '/c2b/v1/registerurl': Resp({'ResponseCode': '0'})})
        with mock.patch('requests.request', net):
            response = self.client.post(reverse('daraja_register'), follow=True)
        self.assertContains(response, 'Safaricom will now report')

    def test_bad_secret_blocks_registration(self):
        self.login('admin')
        with override_settings(DARAJA_CALLBACK_SECRET='mpesasecret12345'):
            response = self.client.post(reverse('daraja_register'), follow=True)
        self.assertContains(response, 'must not contain')

    def test_dashboard_shows_the_connection(self):
        self.login('admin')
        self.assertContains(self.client.get(reverse('dashboard_admin')), 'Connected in')
