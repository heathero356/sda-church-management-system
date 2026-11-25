"""Sending SMS through Ping Africa (https://ping.africa) or Africa's Talking.

SMS_BACKEND in settings decides what happens:
  'console'        (default) the text is only printed in the terminal, so nothing is sent or charged.
  'pingafrica'     the text is really sent through Ping Africa's Bulk SMS API. Needs PING_AFRICA_API_KEY
                   (made in the dashboard at https://bulk.ping.africa/console) and, usually, PING_AFRICA_SENDER_ID.
  'africastalking' the text is really sent. Needs AFRICASTALKING_USERNAME and AFRICASTALKING_API_KEY.
                   Use the username 'sandbox' to test without sending to real phones.
"""
import json
import logging
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

from finance.services import normalise_phone

logger = logging.getLogger(__name__)

SUCCESS_CODES = {100, 101, 102}      # processed, sent, queued
SEND_URL = 'https://api.africastalking.com/version1/messaging'
SANDBOX_URL = 'https://api.sandbox.africastalking.com/version1/messaging'


def to_e164(phone):
    """+2547XXXXXXXX for a Kenyan number, or None if it is not a usable mobile number."""
    number = normalise_phone(phone)
    return '+' + number if len(number) == 12 and number.startswith('254') else None


def send_sms(to, text):
    """Send one text. Returns (ok, detail). Never raises."""
    backend = getattr(settings, 'SMS_BACKEND', 'console')
    if backend == 'pingafrica':
        return _send_with_pingafrica(to, text)
    if backend == 'africastalking':
        return _send_with_africastalking(to, text)
    logger.warning('SMS (console only, not sent) to %s: %s', to, text)
    return True, 'Shown in the terminal only (SMS_BACKEND is console)'


def _send_with_africastalking(to, text):
    username = getattr(settings, 'AFRICASTALKING_USERNAME', '')
    api_key = getattr(settings, 'AFRICASTALKING_API_KEY', '')
    if not (username and api_key):
        return False, "Africa's Talking is not set up (username or API key missing)"

    fields = {'username': username, 'to': to, 'message': text}
    sender = getattr(settings, 'AFRICASTALKING_SENDER_ID', '')
    if sender:
        fields['from'] = sender
    request = urllib.request.Request(
        SANDBOX_URL if username == 'sandbox' else SEND_URL,
        data=urllib.parse.urlencode(fields).encode(),
        headers={'apiKey': api_key, 'Accept': 'application/json',
                 'Content-Type': 'application/x-www-form-urlencoded'})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            data = json.loads(response.read().decode())
        recipient = data['SMSMessageData']['Recipients'][0]
    except urllib.error.HTTPError as exc:
        return False, f'Africa\'s Talking refused the request (HTTP {exc.code})'
    except (urllib.error.URLError, TimeoutError, OSError):
        return False, 'Could not reach Africa\'s Talking (check the internet connection)'
    except (ValueError, KeyError, IndexError):
        return False, 'Unexpected reply from Africa\'s Talking'

    if recipient.get('statusCode') in SUCCESS_CODES:
        return True, recipient.get('status', 'Sent')
    return False, str(recipient.get('status', 'Not sent'))[:200]


PING_AFRICA_URL = 'https://bulk.ping.africa/api'
PING_AFRICA_ERRORS = {
    401: 'the API key is wrong or missing',
    402: 'there are not enough SMS credits (top up on bulk.ping.africa)',
    403: 'this account is not allowed to send (check the sender ID)',
    409: 'the sender ID is not approved yet',
    422: 'the phone number or message was not accepted',
    429: 'too many messages too fast, try again in a minute',
}


def _send_with_pingafrica(to, text):
    """POST /sms/send with a bearer key. See https://bulk.ping.africa/docs/api"""
    api_key = getattr(settings, 'PING_AFRICA_API_KEY', '')
    if not api_key:
        return False, 'Ping Africa is not set up (PING_AFRICA_API_KEY is missing)'
    body = {'recipient': to, 'message': text}
    sender = getattr(settings, 'PING_AFRICA_SENDER_ID', '')
    if sender:
        body['sender_id'] = sender[:11]
    request = urllib.request.Request(
        getattr(settings, 'PING_AFRICA_URL', PING_AFRICA_URL).rstrip('/') + '/sms/send',
        data=json.dumps(body).encode(), method='POST',
        headers={'Authorization': f'Bearer {api_key}', 'Accept': 'application/json',
                 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            data = json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        return False, f'Ping Africa refused it: {PING_AFRICA_ERRORS.get(exc.code, f"HTTP {exc.code}")}'
    except (urllib.error.URLError, TimeoutError, OSError):
        return False, 'Could not reach Ping Africa (check the internet connection)'
    except ValueError:
        return False, 'Unexpected reply from Ping Africa'
    if data.get('success'):
        message = data.get('message') or {}
        return True, f'Sent ({message.get("status", "queued")}), id {message.get("id", "")}'.strip()
    return False, 'Ping Africa did not accept the message'


def ping_balance():
    """SMS credits left on the Ping Africa account, or None if unknown. Never raises."""
    api_key = getattr(settings, 'PING_AFRICA_API_KEY', '')
    if getattr(settings, 'SMS_BACKEND', 'console') != 'pingafrica' or not api_key:
        return None
    request = urllib.request.Request(
        getattr(settings, 'PING_AFRICA_URL', PING_AFRICA_URL).rstrip('/') + '/credits/balance',
        headers={'Authorization': f'Bearer {api_key}', 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            return float(json.loads(response.read().decode())['balance'])
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, TypeError):
        return None
