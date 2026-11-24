"""Sending SMS through Africa's Talking (https://africastalking.com), as chosen in the proposal.

SMS_BACKEND in settings decides what happens:
  'console'        (default) the text is only printed in the terminal, so nothing is sent or charged.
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
    if getattr(settings, 'SMS_BACKEND', 'console') == 'africastalking':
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
