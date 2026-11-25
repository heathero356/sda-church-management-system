"""Private settings. Copy this file to  secrets_local.py  (same folder) and fill in your own values.

secrets_local.py is listed in .gitignore, so your keys and passwords are never pushed to GitHub.
Leave out any line you do not need yet. Everything here is optional.
"""
SECRETS = {
    # ---- Email through Gmail (password reset, announcements) ----
    # Use a Google "App password" (Google Account -> Security -> 2-Step Verification -> App passwords),
    # NOT your normal Gmail password.
    'EMAIL_HOST': 'smtp.gmail.com',
    'EMAIL_HOST_USER': 'yourchurch@gmail.com',
    'EMAIL_HOST_PASSWORD': 'abcd efgh ijkl mnop',
    'DEFAULT_FROM_EMAIL': 'Seraphim SDA Church <yourchurch@gmail.com>',

    # ---- SMS through Ping Africa (https://bulk.ping.africa) ----
    'SMS_BACKEND': 'pingafrica',                 # 'console' = only print texts in the terminal
    'PING_AFRICA_API_KEY': 'paste-the-api-token-here',
    'PING_AFRICA_SENDER_ID': 'PING-AFRICA',     # your own approved sender ID, up to 11 characters

    # ---- M-Pesa through Safaricom Daraja (https://developer.safaricom.co.ke) ----
    'DARAJA_ENV': 'sandbox',                     # 'production' when you go live
    'DARAJA_CONSUMER_KEY': 'paste-consumer-key',
    'DARAJA_CONSUMER_SECRET': 'paste-consumer-secret',
    'DARAJA_SHORTCODE': '174379',                # sandbox test paybill; use your own paybill/till when live
    'DARAJA_PASSKEY': 'paste-the-passkey',
    'DARAJA_CALLBACK_BASE_URL': 'https://your-public-address.example',   # must be public https (e.g. from ngrok)
    'DARAJA_CALLBACK_SECRET': 'make-up-a-long-random-text-here',

    # ---- Optional ----
    # 'SESSION_IDLE_MINUTES': '30',
    # 'LOGIN_MAX_FAILURES': '5',
}
