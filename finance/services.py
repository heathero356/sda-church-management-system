"""Matching M-Pesa payments to members (FR-T03).

record_mpesa_payment() is the one entry point. The spreadsheet import and the manual entry form
both use it, and a live M-Pesa callback can use it later.
"""
import re

from django.db import transaction
from django.utils import timezone

from members.models import Member

from .models import Category, Contribution, MpesaPayment


def normalise_phone(value):
    """Put Kenyan numbers in one format (2547XXXXXXXX) so 0712..., +254712... and 712... all compare equal."""
    digits = re.sub(r'\D', '', str(value or ''))
    if digits.startswith('254') and len(digits) == 12:
        return digits
    if digits.startswith('0') and len(digits) == 10:
        return '254' + digits[1:]
    if len(digits) == 9 and digits[0] in '71':
        return '254' + digits
    return digits


def members_with_phone(phone):
    norm = normalise_phone(phone)
    if len(norm) < 9:
        return []
    candidates = Member.objects.filter(phone__endswith=norm[-9:])
    return [m for m in candidates if normalise_phone(m.phone) == norm]


def _attach(payment, member, category, user):
    contribution = Contribution.objects.create(
        member=member,
        category=category,
        amount=payment.amount,
        date_given=timezone.localtime(payment.paid_at).date(),
        method=Contribution.Method.MPESA,
        mpesa_code=payment.transaction_code,
        recorded_by=user,
    )
    payment.contribution = contribution
    payment.status = MpesaPayment.Status.MATCHED
    payment.reason = ''
    payment.save(update_fields=['contribution', 'status', 'reason'])
    return contribution


def record_mpesa_payment(code, phone, amount, paid_at, payer_name='', account_reference='', user=None):
    """Store an M-Pesa payment and try to match it. Returns (payment, created).

    It is matched automatically only when exactly one member has the phone number AND the account
    reference is a known giving category. Anything else waits in the Treasurer's unmatched list.
    A transaction code that was already recorded is ignored, so importing a file twice is safe.
    """
    code = str(code).strip().upper()
    existing = MpesaPayment.objects.filter(transaction_code=code).first()
    if existing:
        return existing, False

    reference = str(account_reference or '').strip()
    with transaction.atomic():
        payment = MpesaPayment.objects.create(
            transaction_code=code, phone=str(phone or '').strip(), payer_name=str(payer_name or '').strip(),
            amount=amount, paid_at=paid_at, account_reference=reference)

        members = members_with_phone(phone)
        category = Category.objects.filter(is_active=True, code__iexact=reference).first() if reference else None

        if len(members) == 1 and category:
            _attach(payment, members[0], category, user)
        else:
            reasons = []
            if not members:
                reasons.append('No member has this phone number')
            elif len(members) > 1:
                reasons.append('Phone number belongs to more than one member')
            if not reference:
                reasons.append('No account reference')
            elif not category:
                reasons.append(f'"{reference}" is not a giving category')
            payment.reason = '; '.join(reasons)
            payment.save(update_fields=['reason'])
    return payment, True


def match_payment(payment, member, category, user):
    """The Treasurer matches a waiting payment by hand. Returns the new contribution."""
    if payment.status == MpesaPayment.Status.MATCHED:
        raise ValueError('This payment is already matched.')
    with transaction.atomic():
        return _attach(payment, member, category, user)
