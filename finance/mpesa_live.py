"""Live M-Pesa: payment prompts, Safaricom's callbacks, and the Administrator's connection page."""
import json
import logging
from decimal import Decimal, InvalidOperation

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from audit.services import record

from . import daraja, services
from .forms import MemberChoiceField, _possible_givers, _style
from .models import Category, MpesaPayment, StkRequest
from .views import NOT_LINKED, Role, treasurer_only

logger = logging.getLogger(__name__)
admin_only = role_required()
ACCEPTED = {'ResultCode': 0, 'ResultDesc': 'Accepted'}
MIN_AMOUNT, MAX_AMOUNT = 1, 150000


def _clean_phone(value):
    number = services.normalise_phone(value)
    if len(number) != 12 or not number.startswith('254') or number[3] not in '71':
        raise forms.ValidationError('Enter a Safaricom number like 0712 345 678.')
    return number


class PromptForm(forms.Form):
    category = forms.ModelChoiceField(queryset=Category.objects.none())
    amount = forms.IntegerField(min_value=MIN_AMOUNT, max_value=MAX_AMOUNT, label='Amount (KES)',
                                help_text='Whole shillings only.')
    phone = forms.CharField(required=False, label='M-Pesa phone number',
                            help_text='Leave empty to use the number on the member record.')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['category'].queryset = Category.objects.filter(is_active=True)
        _style(self)

    def clean_phone(self):
        value = self.cleaned_data.get('phone', '').strip()
        return _clean_phone(value) if value else ''


class TreasurerPromptForm(PromptForm):
    member = MemberChoiceField(queryset=_possible_givers().none())

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['member'].queryset = _possible_givers()
        self.order_fields(['member', 'category', 'amount', 'phone'])
        _style(self)


def _send_prompt(request, member, category, amount, phone):
    """Create the request, ask Safaricom, and return the StkRequest (or raise DarajaError)."""
    phone = phone or services.normalise_phone(member.phone)
    phone = _clean_phone(phone)
    recent = StkRequest.objects.filter(member=member, status=StkRequest.Status.PENDING,
                                       created_at__gte=timezone.now() - timezone.timedelta(minutes=2))
    if recent.exists():
        raise daraja.DarajaError('A payment prompt was just sent. Please wait two minutes or finish that one first.')
    reply = daraja.stk_push(phone, amount, category.code, 'Church giving')
    stk = StkRequest.objects.create(
        member=member, category=category, amount=amount, phone=phone,
        checkout_request_id=reply['CheckoutRequestID'], merchant_request_id=reply.get('MerchantRequestID', ''),
        requested_by=request.user)
    record('prompt sent', 'M-Pesa prompt', f'#{stk.pk}', f'KES {amount}', request=request)
    return stk


NOT_SET_UP = 'Paying by M-Pesa from the system is not set up yet. Please give at the church or ask the Treasurer.'


# ---------------------------------------------------------------- a member gives by M-Pesa

@login_required
def give_online(request):
    member = request.user.linked_member
    if member is None:
        return render(request, NOT_LINKED)
    if not daraja.is_configured():
        return render(request, 'finance/give_unavailable.html', {'message': NOT_SET_UP})
    form = PromptForm(request.POST or None, initial={'phone': member.phone})
    if request.method == 'POST' and form.is_valid():
        try:
            stk = _send_prompt(request, member, form.cleaned_data['category'], form.cleaned_data['amount'],
                               form.cleaned_data['phone'])
        except daraja.DarajaError as error:
            form.add_error(None, str(error))
        else:
            return redirect('stk_wait', pk=stk.pk)
    return render(request, 'finance/give_online.html', {'form': form, 'member': member})


@login_required
def stk_wait(request, pk):
    stk = get_object_or_404(StkRequest.objects.select_related('member', 'category'), pk=pk)
    mine = request.user.linked_member is not None and stk.member_id == request.user.linked_member.pk
    if not mine and not (request.user.role == Role.TREASURER):
        raise PermissionDenied
    return render(request, 'finance/stk_wait.html', {
        'stk': stk, 'mine': mine, 'refresh': stk.status == StkRequest.Status.PENDING and not stk.looks_expired})


# ---------------------------------------------------------------- the Treasurer sends a prompt

@treasurer_only
def prompt_member(request):
    if not daraja.is_configured():
        return render(request, 'finance/give_unavailable.html', {'message': 'M-Pesa (Daraja) is not set up yet. '
                      'Ask the Administrator to add the Daraja details.'})
    form = TreasurerPromptForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        member = form.cleaned_data['member']
        if not (form.cleaned_data['phone'] or services.normalise_phone(member.phone)):
            form.add_error('phone', 'This member has no phone number. Enter one here.')
        else:
            try:
                stk = _send_prompt(request, member, form.cleaned_data['category'], form.cleaned_data['amount'],
                                   form.cleaned_data['phone'])
            except (daraja.DarajaError, forms.ValidationError) as error:
                form.add_error(None, str(getattr(error, 'message', error)))
            else:
                return redirect('stk_wait', pk=stk.pk)
    return render(request, 'form_page.html', {
        'form': form, 'title': 'Send an M-Pesa payment prompt',
        'intro': 'The member gets a pop-up on their phone asking for their M-Pesa PIN. When they pay, the giving '
                 'record and receipt are created automatically.',
        'cancel_url': 'mpesa_list', 'submit_label': 'Send prompt to phone'})


@treasurer_only
def prompt_list(request):
    return render(request, 'finance/stk_list.html', {
        'items': StkRequest.objects.select_related('member', 'category')[:50],
        'configured': daraja.is_configured()})


@treasurer_only
@require_POST
def prompt_check(request, pk):
    """Ask Safaricom what happened to a prompt that never reported back."""
    stk = get_object_or_404(StkRequest, pk=pk)
    if stk.status != StkRequest.Status.PENDING:
        return redirect('prompt_list')
    try:
        reply = daraja.stk_query(stk.checkout_request_id)
    except daraja.DarajaError as error:
        messages.error(request, str(error))
        return redirect('prompt_list')
    code = str(reply.get('ResultCode', ''))
    if code == '0':
        messages.info(request, 'Safaricom says it was paid, but the payment report has not reached the system yet. '
                               'It should appear under M-Pesa payments shortly, or import the statement.')
    elif code:
        _finish(stk, code, reply.get('ResultDesc', ''))
        messages.info(request, f'Safaricom says: {stk.result_desc or "not paid"}.')
    else:
        messages.info(request, 'Safaricom has no result yet. The member may still be entering their PIN.')
    return redirect('prompt_list')


def _finish(stk, result_code, description):
    stk.status = StkRequest.Status.CANCELLED if str(result_code) == '1032' else StkRequest.Status.FAILED
    stk.result_desc = str(description)[:200]
    stk.finished_at = timezone.now()
    stk.save(update_fields=['status', 'result_desc', 'finished_at'])


# ---------------------------------------------------------------- what Safaricom calls

def _record(*args, **kwargs):
    """record_mpesa_payment, but safe when Safaricom's two reports of one payment arrive at the same moment."""
    for attempt in (1, 2):
        try:
            with transaction.atomic():
                return services.record_mpesa_payment(*args, **kwargs)
        except IntegrityError:
            if attempt == 2:
                raise


def _json_body(request):
    try:
        data = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _guard(request, secret):
    if request.method != 'POST':
        raise Http404
    if not daraja.is_configured() or not daraja.secret_matches(secret):
        raise Http404                                  # looks like nothing is here
    data = _json_body(request)
    if data is None:
        return None
    return data


@csrf_exempt
def stk_callback(request, secret):
    data = _guard(request, secret)
    if data is None:
        return JsonResponse({'ResultCode': 1, 'ResultDesc': 'Bad request'}, status=400)
    try:
        body = data['Body']['stkCallback']
        checkout_id = body['CheckoutRequestID']
        result_code = body['ResultCode']
    except (KeyError, TypeError):
        return JsonResponse({'ResultCode': 1, 'ResultDesc': 'Bad request'}, status=400)

    with transaction.atomic():
        stk = StkRequest.objects.select_for_update().select_related('member', 'category') \
            .filter(checkout_request_id=checkout_id).first()
        if stk is None or stk.status != StkRequest.Status.PENDING:
            return JsonResponse(ACCEPTED)              # unknown or already handled: say thanks, change nothing

        if str(result_code) != '0':
            _finish(stk, result_code, body.get('ResultDesc', ''))
            return JsonResponse(ACCEPTED)

        items = {item.get('Name'): item.get('Value')
                 for item in (body.get('CallbackMetadata') or {}).get('Item', []) if isinstance(item, dict)}
        receipt = str(items.get('MpesaReceiptNumber') or '').strip()
        try:
            amount = Decimal(str(items.get('Amount', stk.amount)))
        except InvalidOperation:
            amount = Decimal(stk.amount)
        if not receipt:
            _finish(stk, 2, 'Safaricom reported success without a receipt number')
            logger.error('STK callback without receipt for request %s', stk.pk)
            return JsonResponse(ACCEPTED)

        phone = items.get('PhoneNumber') or stk.phone
        payment, _created = _record(
            receipt, phone, amount, daraja.parse_time(items.get('TransactionDate')),
            payer_name=stk.member.full_name, account_reference=stk.category.code)
        if payment.status != MpesaPayment.Status.MATCHED:        # the prompt itself tells us who paid and for what
            services.match_payment(payment, stk.member, stk.category, stk.requested_by)
        stk.status = StkRequest.Status.PAID
        stk.mpesa_receipt = receipt[:20]
        stk.result_desc = 'Paid'
        stk.finished_at = timezone.now()
        stk.save(update_fields=['status', 'mpesa_receipt', 'result_desc', 'finished_at'])
    return JsonResponse(ACCEPTED)


@csrf_exempt
def c2b_validation(request, secret):
    data = _guard(request, secret)
    if data is None:
        return JsonResponse({'ResultCode': 'C2B00016', 'ResultDesc': 'Rejected'})
    return JsonResponse({'ResultCode': '0', 'ResultDesc': 'Accepted'})


@csrf_exempt
def c2b_confirmation(request, secret):
    """A payment made to the church paybill/till. It is stored; matching is automatic when possible."""
    data = _guard(request, secret)
    if data is None:
        return JsonResponse({'ResultCode': 1, 'ResultDesc': 'Bad request'}, status=400)
    if str(data.get('BusinessShortCode', '')) != str(daraja_shortcode()):
        return JsonResponse(ACCEPTED)
    try:
        amount = Decimal(str(data['TransAmount']))
        code = str(data['TransID']).strip()
    except (KeyError, InvalidOperation):
        return JsonResponse({'ResultCode': 1, 'ResultDesc': 'Bad request'}, status=400)
    if not code or amount <= 0:
        return JsonResponse({'ResultCode': 1, 'ResultDesc': 'Bad request'}, status=400)
    name = ' '.join(str(data.get(k, '')).strip() for k in ('FirstName', 'MiddleName', 'LastName')).strip()
    _record(code, data.get('MSISDN', ''), amount, daraja.parse_time(data.get('TransTime')),
                                  payer_name=name, account_reference=data.get('BillRefNumber', ''))
    return JsonResponse(ACCEPTED)


def daraja_shortcode():
    from django.conf import settings
    return settings.DARAJA_SHORTCODE


# ---------------------------------------------------------------- the Administrator's connection page

@admin_only
def daraja_status(request):
    configured = daraja.is_configured()
    return render(request, 'finance/daraja_status.html', {
        'configured': configured, 'env': daraja.environment(), 'missing': daraja.missing_settings(),
        'secret_problem': daraja.callback_secret_problem() if not daraja.missing_settings() else '',
        'urls': ({'STK prompt results': daraja.callback_url('daraja_stk_callback'),
                  'Payment confirmation': daraja.callback_url('daraja_c2b_confirmation'),
                  'Payment validation': daraja.callback_url('daraja_c2b_validation')} if configured else {})})


@admin_only
@require_POST
def daraja_test(request):
    try:
        daraja.access_token(force=True)
    except daraja.DarajaError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, 'Connected: Safaricom accepted the consumer key and secret.')
    return redirect('daraja_status')


@admin_only
@require_POST
def daraja_register(request):
    if daraja.callback_secret_problem():
        messages.error(request, daraja.callback_secret_problem())
        return redirect('daraja_status')
    try:
        daraja.register_c2b_urls()
    except daraja.DarajaError as error:
        messages.error(request, str(error))
    else:
        record('registered', 'M-Pesa addresses', daraja.environment())
        messages.success(request, 'Done. Safaricom will now report payments made to the paybill to this system.')
    return redirect('daraja_status')
