import csv
import datetime
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from accounts.models import User
from members.forms import ImportForm
from members.importer import ImportFileError

from . import importer, services
from .forms import ContributionForm, MatchForm, MpesaPaymentForm, VoidForm
from .models import Category, Contribution, MpesaPayment

Role = User.Role

# Per the proposal: the Treasurer is the only person who adds or changes financial records.
# The Administrator, Clerk and Pastor cannot, and a member sees only their own giving.
treasurer_only = role_required(Role.TREASURER, admin_allowed=False)


def _church_name():
    return getattr(settings, 'CHURCH_NAME', 'Seventh-day Adventist Church')


def _date_or_none(text):
    try:
        return datetime.date.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def _total(queryset):
    return queryset.filter(is_void=False).aggregate(t=Sum('amount'))['t'] or Decimal('0')


# ---------------------------------------------------------------- Treasurer

@treasurer_only
def finance_home(request):
    today = timezone.localdate()
    month_start = today.replace(day=1)
    year_start = today.replace(month=1, day=1)
    valid = Contribution.objects.filter(is_void=False)
    this_month = valid.filter(date_given__gte=month_start)

    return render(request, 'finance/home.html', {
        'month_total': _total(this_month),
        'year_total': _total(valid.filter(date_given__gte=year_start)),
        'month_name': today.strftime('%B %Y'),
        'by_category': this_month.values('category__name').annotate(total=Sum('amount'), n=Count('id'))
                                 .order_by('-total'),
        'unmatched_count': MpesaPayment.objects.filter(status=MpesaPayment.Status.UNMATCHED).count(),
        'recent': valid.select_related('member', 'category')[:5],
    })


@treasurer_only
def contribution_list(request):
    q = request.GET.get('q', '').strip()
    category = request.GET.get('category', '')
    method = request.GET.get('method', '')
    date_from = request.GET.get('from', '')
    date_to = request.GET.get('to', '')
    show_void = request.GET.get('void') == '1'

    items = Contribution.objects.select_related('member', 'category')
    if not show_void:
        items = items.filter(is_void=False)
    for term in q.split():
        items = items.filter(
            Q(member__first_name__icontains=term) | Q(member__last_name__icontains=term)
            | Q(member__member_number__icontains=term) | Q(receipt_number__icontains=term)
            | Q(mpesa_code__icontains=term))
    if category.isdigit():
        items = items.filter(category_id=int(category))
    if method in Contribution.Method.values:
        items = items.filter(method=method)
    if _date_or_none(date_from):
        items = items.filter(date_given__gte=_date_or_none(date_from))
    if _date_or_none(date_to):
        items = items.filter(date_given__lte=_date_or_none(date_to))

    paginator = Paginator(items, 15)
    page_obj = paginator.get_page(request.GET.get('page'))
    params = request.GET.copy()
    params.pop('page', None)

    return render(request, 'finance/contribution_list.html', {
        'page_obj': page_obj,
        'count': paginator.count,
        'total': _total(items),
        'q': q, 'category': category, 'method': method,
        'date_from': date_from, 'date_to': date_to, 'show_void': show_void,
        'categories': Category.objects.all(),
        'methods': Contribution.Method.choices,
        'querystring': params.urlencode(),
    })


@treasurer_only
def contribution_create(request):
    form = ContributionForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        contribution = form.save(commit=False)
        contribution.method = Contribution.Method.CASH
        contribution.recorded_by = request.user
        contribution.save()
        messages.success(request, f'Recorded. Receipt {contribution.receipt_number} created.')
        return redirect('contribution_detail', pk=contribution.pk)
    return render(request, 'form_page.html', {
        'form': form, 'title': 'Record cash giving',
        'intro': 'Use this for cash tithes and offerings. M-Pesa payments are added from the M-Pesa page.',
        'cancel_url': 'finance_home', 'submit_label': 'Save and create receipt'})


@treasurer_only
def contribution_detail(request, pk):
    contribution = get_object_or_404(Contribution.objects.select_related('member', 'category', 'recorded_by'), pk=pk)
    return render(request, 'finance/contribution_detail.html', {
        'c': contribution, 'church_name': _church_name(), 'own': False, 'void_form': VoidForm()})


@treasurer_only
@require_POST
def contribution_void(request, pk):
    contribution = get_object_or_404(Contribution, pk=pk)
    form = VoidForm(request.POST)
    if contribution.is_void:
        messages.error(request, 'This record is already voided.')
    elif form.is_valid():
        contribution.void(request.user, form.cleaned_data['reason'])
        messages.success(request, f'{contribution.receipt_number} voided.')
    else:
        messages.error(request, 'Give a reason before voiding a record.')
    return redirect('contribution_detail', pk=contribution.pk)


@treasurer_only
def mpesa_list(request):
    show = request.GET.get('show', 'unmatched')
    payments = MpesaPayment.objects.select_related('contribution__member')
    if show == 'unmatched':
        payments = payments.filter(status=MpesaPayment.Status.UNMATCHED)
    elif show == 'matched':
        payments = payments.filter(status=MpesaPayment.Status.MATCHED)
    else:
        show = 'all'

    paginator = Paginator(payments, 15)
    return render(request, 'finance/mpesa_list.html', {
        'page_obj': paginator.get_page(request.GET.get('page')),
        'show': show,
        'unmatched_count': MpesaPayment.objects.filter(status=MpesaPayment.Status.UNMATCHED).count(),
        'matched_count': MpesaPayment.objects.filter(status=MpesaPayment.Status.MATCHED).count(),
    })


@treasurer_only
def mpesa_add(request):
    form = MpesaPaymentForm(request.POST or None, initial={'paid_at': timezone.localtime().strftime('%Y-%m-%dT%H:%M')})
    if request.method == 'POST' and form.is_valid():
        data = form.cleaned_data
        payment, _ = services.record_mpesa_payment(
            data['transaction_code'], data['phone'], data['amount'], data['paid_at'],
            payer_name=data['payer_name'], account_reference=data['account_reference'], user=request.user)
        if payment.status == MpesaPayment.Status.MATCHED:
            messages.success(request, f'Payment {payment.transaction_code} was matched automatically.')
        else:
            messages.warning(request, f'Payment {payment.transaction_code} saved but needs matching: {payment.reason}.')
        return redirect('mpesa_list')
    return render(request, 'form_page.html', {
        'form': form, 'title': 'Add an M-Pesa payment',
        'intro': 'The system matches it to a member by phone number and giving code. Anything it cannot match waits for you in the list.',
        'cancel_url': 'mpesa_list', 'submit_label': 'Save payment'})


@treasurer_only
def mpesa_import(request):
    form = ImportForm(request.POST or None, request.FILES or None)
    result = None
    if request.method == 'POST' and form.is_valid():
        try:
            result = importer.import_statement(form.cleaned_data['file'], request.user)
        except ImportFileError as exc:
            form.add_error('file', str(exc))
    return render(request, 'finance/mpesa_import.html', {'form': form, 'result': result})


@treasurer_only
def mpesa_import_template(request):
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="mpesa_statement_template.csv"'
    writer = csv.writer(response)
    writer.writerow(importer.TEMPLATE_HEADER)
    writer.writerow(importer.TEMPLATE_EXAMPLE)
    return response


@treasurer_only
def mpesa_match(request, pk):
    payment = get_object_or_404(MpesaPayment, pk=pk)
    if payment.status == MpesaPayment.Status.MATCHED:
        messages.error(request, 'That payment is already matched.')
        return redirect('mpesa_list')

    initial = {}
    candidates = services.members_with_phone(payment.phone)
    if len(candidates) == 1:
        initial['member'] = candidates[0].pk
    category = Category.objects.filter(is_active=True, code__iexact=payment.account_reference).first()
    if category:
        initial['category'] = category.pk

    form = MatchForm(request.POST or None, initial=initial)
    if request.method == 'POST' and form.is_valid():
        contribution = services.match_payment(payment, form.cleaned_data['member'],
                                              form.cleaned_data['category'], request.user)
        messages.success(request, f'Matched. Receipt {contribution.receipt_number} created.')
        return redirect('contribution_detail', pk=contribution.pk)
    return render(request, 'form_page.html', {
        'form': form, 'title': f'Match payment {payment.transaction_code}',
        'intro': f'KES {payment.amount:,.2f} from {payment.payer_name or "unknown sender"} '
                 f'({payment.phone or "no phone"}). Why it needs matching: {payment.reason or "chosen manually"}.',
        'cancel_url': 'mpesa_list', 'submit_label': 'Match and create receipt'})


# ---------------------------------------------------------------- A member's own giving

NOT_LINKED = 'members/not_linked.html'


@login_required
def my_giving(request):
    member = request.user.linked_member
    if member is None:
        return render(request, NOT_LINKED)

    own = member.contributions.filter(is_void=False).select_related('category')
    years = sorted({d.year for d in own.dates('date_given', 'year')}, reverse=True)
    current = timezone.localdate().year
    try:
        year = int(request.GET.get('year', current))
    except ValueError:
        year = current
    in_year = own.filter(date_given__year=year)

    return render(request, 'finance/my_giving.html', {
        'member': member,
        'year': year,
        'years': years or [current],
        'records': in_year,
        'year_total': _total(in_year),
        'by_category': in_year.values('category__name').annotate(total=Sum('amount')).order_by('-total'),
    })


@login_required
def my_receipt(request, pk):
    member = request.user.linked_member
    if member is None:
        return render(request, NOT_LINKED)
    contribution = get_object_or_404(Contribution.objects.select_related('member', 'category', 'recorded_by'),
                                     pk=pk, member=member, is_void=False)
    return render(request, 'finance/contribution_detail.html', {
        'c': contribution, 'church_name': _church_name(), 'own': True})
