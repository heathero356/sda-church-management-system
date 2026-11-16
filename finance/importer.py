"""Import an M-Pesa statement (CSV or Excel) and match each payment (FR-T03)."""
import datetime
import re
from decimal import Decimal, InvalidOperation

from django.utils import timezone

from members.importer import ImportFileError, _read_csv, _read_xlsx

from .models import MpesaPayment
from .services import record_mpesa_payment

MAX_ROWS = 2000

# Our own column names, plus the names Safaricom statements and the Daraja C2B confirmation use.
ALIASES = {
    'transaction_code': ['transaction_code', 'receipt_no', 'receipt', 'transid', 'trans_id',
                         'transaction_id', 'mpesa_code', 'code'],
    'paid_at': ['paid_at', 'date_time', 'datetime', 'completion_time', 'transtime', 'trans_time', 'date', 'time'],
    'phone': ['phone', 'msisdn', 'phone_number', 'phone_no', 'mobile', 'sender'],
    'payer_name': ['payer_name', 'name', 'payer', 'full_name', 'first_name', 'firstname'],
    'amount': ['amount', 'transamount', 'trans_amount', 'paid_in', 'paid_in_ksh'],
    'account_reference': ['account_reference', 'account', 'billrefnumber', 'bill_ref_number',
                          'reference', 'account_no'],
}
LOOKUP = {alias: field for field, names in ALIASES.items() for alias in names}

TEMPLATE_HEADER = ['transaction_code', 'date_time', 'phone', 'name', 'amount', 'account_reference']
TEMPLATE_EXAMPLE = ['SJK4A1B2C3', '2026-11-08 09:15', '0711000001', 'Grace Mwangi', '1500', 'TITHE']

DATETIME_FORMATS = ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%d/%m/%Y %H:%M:%S', '%d/%m/%Y %H:%M',
                    '%Y%m%d%H%M%S', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d', '%d/%m/%Y')


def _header(text):
    key = re.sub(r'[\s\-]+', '_', str(text or '').strip().lower()).replace('.', '')
    return LOOKUP.get(key, key)


def _parse_datetime(value):
    if isinstance(value, datetime.datetime):
        parsed = value
    elif isinstance(value, datetime.date):
        parsed = datetime.datetime.combine(value, datetime.time())
    else:
        parsed = None
        text = str(value or '').strip()
        for fmt in DATETIME_FORMATS:
            try:
                parsed = datetime.datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
        if parsed is None:
            raise ValueError('date and time not understood')
    return timezone.make_aware(parsed) if timezone.is_naive(parsed) else parsed


def _parse_amount(value):
    text = re.sub(r'(?i)kes|ksh|[,\s]', '', str(value if value is not None else ''))
    try:
        amount = Decimal(text)
    except InvalidOperation:
        raise ValueError('amount not understood')
    if amount <= 0:
        raise ValueError('amount must be above zero')
    return amount.quantize(Decimal('0.01'))


def import_statement(upload, user):
    """Return {'matched': n, 'unmatched': n, 'duplicates': n, 'errors': [(row, what, why), ...]}."""
    rows = _read_xlsx(upload) if upload.name.lower().endswith('.xlsx') else _read_csv(upload)
    rows = [r for r in rows if any(cell not in (None, '') for cell in r)]
    if not rows:
        raise ImportFileError('The file is empty.')

    headers = [_header(h) for h in rows[0]]
    missing = [f for f in ('transaction_code', 'paid_at', 'amount') if f not in headers]
    if missing:
        raise ImportFileError('Missing required column(s): ' + ', '.join(m.replace('_', ' ') for m in missing)
                              + '. Download the template to see the expected columns.')
    if len(rows) - 1 > MAX_ROWS:
        raise ImportFileError(f'Too many rows (maximum {MAX_ROWS} per file).')

    result = {'matched': 0, 'unmatched': 0, 'duplicates': 0, 'errors': []}
    for number, row in enumerate(rows[1:], start=2):
        data = {h: v for h, v in zip(headers, row) if h in ALIASES}
        code = str(data.get('transaction_code') or '').strip().upper()
        try:
            if not re.fullmatch(r'[A-Z0-9]{8,15}', code):
                raise ValueError('transaction code missing or not valid')
            amount = _parse_amount(data.get('amount'))
            paid_at = _parse_datetime(data.get('paid_at'))
            if paid_at > timezone.now():
                raise ValueError('date is in the future')
        except ValueError as exc:
            result['errors'].append((number, code or '(no code)', str(exc)))
            continue

        phone = data.get('phone')
        if isinstance(phone, (int, float)):
            phone = str(int(phone))
        payment, created = record_mpesa_payment(
            code, phone, amount, paid_at,
            payer_name=data.get('payer_name') or '',
            account_reference=data.get('account_reference') or '',
            user=user)
        if not created:
            result['duplicates'] += 1
        elif payment.status == MpesaPayment.Status.MATCHED:
            result['matched'] += 1
        else:
            result['unmatched'] += 1
    return result
