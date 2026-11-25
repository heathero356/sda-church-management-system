"""Talking to Safaricom's Daraja API (https://developer.safaricom.co.ke).

Three things are used:
  * M-Pesa Express (STK push): the church asks Safaricom to pop up a payment prompt on a member's phone.
  * C2B (Customer to Business): payments made to the church paybill or till are reported to us.
  * the OAuth token that every call needs.

Everything is configured through settings (see churchms/secrets_local.example.py). Until it is set up,
is_configured() is False and the rest of the system keeps working with hand-entered or imported payments.
"""
import base64
import hmac
import re
from datetime import datetime

import requests
from django.conf import settings
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone

HOSTS = {'sandbox': 'https://sandbox.safaricom.co.ke', 'production': 'https://api.safaricom.co.ke'}
TIMEOUT = 20
REQUIRED = ['DARAJA_CONSUMER_KEY', 'DARAJA_CONSUMER_SECRET', 'DARAJA_SHORTCODE', 'DARAJA_PASSKEY',
            'DARAJA_CALLBACK_BASE_URL', 'DARAJA_CALLBACK_SECRET']
FORBIDDEN_WORDS = ('mpesa', 'm-pesa', 'safaricom', 'daraja', 'exe', 'cmd', 'sql', 'query', 'select')


class DarajaError(Exception):
    """A problem to show the user in plain words."""


def environment():
    return 'production' if getattr(settings, 'DARAJA_ENV', 'sandbox') == 'production' else 'sandbox'


def host():
    return HOSTS[environment()]


def missing_settings():
    return [name for name in REQUIRED if not str(getattr(settings, name, '') or '').strip()]


def is_configured():
    return not missing_settings()


def callback_secret_problem():
    """Safaricom refuses callback addresses that contain certain words, so the secret must not."""
    secret = str(getattr(settings, 'DARAJA_CALLBACK_SECRET', '')).lower()
    if len(secret) < 12:
        return 'The callback secret is too short (use at least 12 random letters and numbers).'
    if not re.fullmatch(r'[a-z0-9]+', secret):
        return 'The callback secret may only have letters and numbers.'
    bad = [word for word in FORBIDDEN_WORDS if word in secret]
    return f'The callback secret must not contain "{bad[0]}" (Safaricom rejects such addresses).' if bad else ''


def secret_matches(given):
    expected = str(getattr(settings, 'DARAJA_CALLBACK_SECRET', ''))
    return bool(expected) and hmac.compare_digest(str(given), expected)


def callback_url(name):
    base = str(settings.DARAJA_CALLBACK_BASE_URL).rstrip('/')
    return base + reverse(name, kwargs={'secret': settings.DARAJA_CALLBACK_SECRET})


def _timestamp():
    return timezone.localtime().strftime('%Y%m%d%H%M%S')


def _password(timestamp):
    raw = f'{settings.DARAJA_SHORTCODE}{settings.DARAJA_PASSKEY}{timestamp}'
    return base64.b64encode(raw.encode()).decode()


def _call(method, url, **kwargs):
    try:
        response = requests.request(method, url, timeout=TIMEOUT, **kwargs)
    except requests.RequestException:
        raise DarajaError('Could not reach Safaricom (check the internet connection and try again).')
    try:
        data = response.json()
    except ValueError:
        data = {}
    if response.status_code >= 400:
        reason = data.get('errorMessage') or data.get('ResponseDescription') or f'HTTP {response.status_code}'
        raise DarajaError(f'Safaricom refused the request: {reason}')
    return data


def access_token(force=False):
    key = f'daraja_token_{environment()}'
    token = None if force else cache.get(key)
    if token:
        return token
    if not is_configured():
        raise DarajaError('M-Pesa (Daraja) is not set up yet.')
    data = _call('GET', f'{host()}/oauth/v1/generate', params={'grant_type': 'client_credentials'},
                 auth=(settings.DARAJA_CONSUMER_KEY, settings.DARAJA_CONSUMER_SECRET))
    token = data.get('access_token')
    if not token:
        raise DarajaError('Safaricom did not give an access token. Check the consumer key and secret.')
    cache.set(key, token, 55 * 60)
    return token


def _authed(method, path, body):
    headers = {'Authorization': f'Bearer {access_token()}', 'Content-Type': 'application/json'}
    return _call(method, f'{host()}{path}', json=body, headers=headers)


def stk_push(phone, amount, account_reference, description='Church giving'):
    """Ask Safaricom to show a payment prompt on this phone (2547XXXXXXXX). Returns the reply."""
    timestamp = _timestamp()
    reply = _authed('POST', '/mpesa/stkpush/v1/processrequest', {
        'BusinessShortCode': settings.DARAJA_SHORTCODE,
        'Password': _password(timestamp),
        'Timestamp': timestamp,
        'TransactionType': getattr(settings, 'DARAJA_TRANSACTION_TYPE', 'CustomerPayBillOnline'),
        'Amount': int(amount),
        'PartyA': phone,
        'PartyB': settings.DARAJA_SHORTCODE,
        'PhoneNumber': phone,
        'CallBackURL': callback_url('daraja_stk_callback'),
        'AccountReference': re.sub(r'[^A-Za-z0-9]', '', account_reference)[:12] or 'GIVING',
        'TransactionDesc': description[:13],
    })
    if str(reply.get('ResponseCode')) != '0' or not reply.get('CheckoutRequestID'):
        raise DarajaError(f'Safaricom did not accept the request: {reply.get("ResponseDescription", "unknown reason")}')
    return reply


def stk_query(checkout_request_id):
    timestamp = _timestamp()
    return _authed('POST', '/mpesa/stkpushquery/v1/query', {
        'BusinessShortCode': settings.DARAJA_SHORTCODE, 'Password': _password(timestamp),
        'Timestamp': timestamp, 'CheckoutRequestID': checkout_request_id})


def register_c2b_urls():
    """Tell Safaricom where to report payments made to the paybill/till."""
    version = getattr(settings, 'DARAJA_C2B_VERSION', 'v1')
    reply = _authed('POST', f'/mpesa/c2b/{version}/registerurl', {
        'ShortCode': settings.DARAJA_SHORTCODE, 'ResponseType': 'Completed',
        'ConfirmationURL': callback_url('daraja_c2b_confirmation'),
        'ValidationURL': callback_url('daraja_c2b_validation')})
    if str(reply.get('ResponseCode', '0')) not in ('0', '00000000'):
        raise DarajaError(f'Safaricom did not accept the addresses: {reply.get("ResponseDescription", "")}')
    return reply


def parse_time(text):
    """Daraja times look like 20261124153045 (Nairobi time)."""
    try:
        return timezone.make_aware(datetime.strptime(str(text), '%Y%m%d%H%M%S'))
    except (ValueError, TypeError):
        return timezone.now()
