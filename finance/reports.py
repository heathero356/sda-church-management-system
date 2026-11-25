"""Financial reports, remittances, reconciliation and member statements."""
import csv
import datetime
import io
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncMonth
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from openpyxl import Workbook

from accounts.decorators import role_required
from members.models import Member

from .forms import RemittanceForm, VoidForm
from .models import Category, Contribution, MpesaPayment, Remittance
from .views import NOT_LINKED, Role, _church_name, _date_or_none, treasurer_only

# The Pastor/Elder may read the totals (no member names), but only the Treasurer records anything.
treasurer_or_pastor = role_required(Role.TREASURER, Role.PASTOR, admin_allowed=False)
ZERO = Decimal('0')


def _sum(queryset, field='amount'):
    return queryset.aggregate(t=Sum(field))['t'] or ZERO


def _period(request):
    """The from/to dates on the page. Default: 1 January to today."""
    today = timezone.localdate()
    start = _date_or_none(request.GET.get('from', '')) or today.replace(month=1, day=1)
    end = _date_or_none(request.GET.get('to', '')) or today
    if start > end:
        start, end = end, start
    return start, end


def _safe(value):
    text = '' if value is None else str(value)
    return "'" + text if text[:1] in ('=', '+', '-', '@') else text


def _send_table(request, name, headers, rows):
    """Return the rows as an Excel or CSV download."""
    if request.GET.get('export') == 'xlsx':
        book = Workbook()
        sheet = book.active
        sheet.append(headers)
        for row in rows:
            sheet.append([_safe(v) if isinstance(v, str) else (float(v) if isinstance(v, Decimal) else v) for v in row])
        buffer = io.BytesIO()
        book.save(buffer)
        response = HttpResponse(buffer.getvalue(),
                                content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = f'attachment; filename="{name}.xlsx"'
        return response
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="{name}.csv"'
    writer = csv.writer(response)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([_safe(v) if isinstance(v, str) else v for v in row])
    return response


# ---------------------------------------------------------------- reports

def category_rows(start, end):
    """Per category: received, remitted, kept. Voided records never count."""
    given = Contribution.objects.filter(is_void=False, date_given__range=(start, end))
    sent = Remittance.objects.filter(is_void=False, date_sent__range=(start, end))
    got = {r['category_id']: r for r in given.values('category_id').annotate(t=Sum('amount'), n=Count('id'))}
    out = {r['category_id']: r['t'] for r in sent.values('category_id').annotate(t=Sum('amount'))}
    rows = []
    for category in Category.objects.all():
        received = got.get(category.pk, {}).get('t') or ZERO
        remitted = out.get(category.pk) or ZERO
        if received or remitted:
            rows.append({'name': category.name, 'n': got.get(category.pk, {}).get('n', 0),
                         'received': received, 'remitted': remitted, 'kept': received - remitted})
    return rows


@treasurer_or_pastor
def finance_report(request):
    start, end = _period(request)
    given = Contribution.objects.filter(is_void=False, date_given__range=(start, end))
    rows = category_rows(start, end)

    if request.GET.get('export') in ('csv', 'xlsx'):
        return _send_table(request, f'giving-report-{start}-to-{end}',
                           ['Category', 'Records', 'Received (KES)', 'Remitted (KES)', 'Kept (KES)'],
                           [[r['name'], r['n'], r['received'], r['remitted'], r['kept']] for r in rows])

    by_month = given.annotate(month=TruncMonth('date_given')).values('month') \
        .annotate(total=Sum('amount'), n=Count('id')).order_by('month')
    by_method = [(label, _sum(given.filter(method=value)), given.filter(method=value).count())
                 for value, label in Contribution.Method.choices]
    total_received = sum((r['received'] for r in rows), ZERO)
    total_remitted = sum((r['remitted'] for r in rows), ZERO)
    return render(request, 'finance/report.html', {
        'start': start, 'end': end, 'rows': rows, 'by_month': by_month, 'by_method': by_method,
        'total_received': total_received, 'total_remitted': total_remitted,
        'total_kept': total_received - total_remitted,
        'givers': given.values('member').distinct().count(),
        'voided': Contribution.objects.filter(is_void=True, date_given__range=(start, end)).count(),
        'is_treasurer': request.user.role == Role.TREASURER})


# ---------------------------------------------------------------- remittances

@treasurer_only
def remittance_list(request):
    start, end = _period(request)
    items = Remittance.objects.select_related('category').filter(date_sent__range=(start, end))
    return render(request, 'finance/remittance_list.html', {
        'items': items, 'start': start, 'end': end,
        'total': _sum(items.filter(is_void=False)), 'void_form': VoidForm()})


@treasurer_only
def remittance_create(request):
    form = RemittanceForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        remittance = form.save(commit=False)
        remittance.recorded_by = request.user
        remittance.save()
        messages.success(request, 'Remittance recorded.')
        return redirect('remittance_list')
    return render(request, 'form_page.html', {
        'form': form, 'title': 'Record a remittance',
        'intro': 'Money the church has sent on, for example tithe passed to the Conference.',
        'cancel_url': 'remittance_list', 'submit_label': 'Save remittance'})


@treasurer_only
@require_POST
def remittance_void(request, pk):
    remittance = get_object_or_404(Remittance, pk=pk)
    form = VoidForm(request.POST)
    if remittance.is_void:
        messages.error(request, 'That remittance is already voided.')
    elif form.is_valid():
        remittance.void(request.user, form.cleaned_data['reason'])
        messages.success(request, 'Remittance voided.')
    else:
        messages.error(request, 'Give a reason before voiding a remittance.')
    return redirect('remittance_list')


# ---------------------------------------------------------------- reconciliation

@treasurer_only
def reconciliation(request):
    """Do the M-Pesa payments and the giving records agree?"""
    start, end = _period(request)
    payments = MpesaPayment.objects.filter(paid_at__date__range=(start, end))
    matched = payments.filter(status=MpesaPayment.Status.MATCHED).select_related('contribution__member')
    unmatched = payments.filter(status=MpesaPayment.Status.UNMATCHED)
    # A matched payment whose giving record has a different amount (or was voided) needs a look
    mismatched = [p for p in matched if p.contribution is None or p.contribution.is_void
                  or p.contribution.amount != p.amount]
    mpesa_given = Contribution.objects.filter(is_void=False, method=Contribution.Method.MPESA,
                                              date_given__range=(start, end))
    no_payment = mpesa_given.filter(mpesa_payment__isnull=True).select_related('member')
    cash = Contribution.objects.filter(is_void=False, method=Contribution.Method.CASH,
                                       date_given__range=(start, end))
    cash_days = cash.values('date_given').annotate(total=Sum('amount'), n=Count('id')).order_by('date_given')
    received, matched_total = _sum(payments), _sum(matched)
    return render(request, 'finance/reconciliation.html', {
        'start': start, 'end': end,
        'received': received, 'received_n': payments.count(),
        'matched_total': matched_total, 'matched_n': matched.count(),
        'unmatched_total': _sum(unmatched), 'unmatched': unmatched,
        'mismatched': mismatched, 'no_payment': no_payment,
        'cash_days': cash_days, 'cash_total': _sum(cash),
        'balanced': not unmatched.exists() and not mismatched and not no_payment.exists()})


# ---------------------------------------------------------------- member statements

def _statement_context(member, year):
    records = member.contributions.filter(is_void=False, date_given__year=year) \
        .select_related('category').order_by('date_given', 'id')
    return {'member': member, 'year': year, 'records': records, 'church_name': _church_name(),
            'total': _sum(records), 'printed_on': timezone.localdate(),
            'by_category': records.values('category__name').annotate(total=Sum('amount')).order_by('-total')}


def _year(request):
    try:
        return int(request.GET.get('year', timezone.localdate().year))
    except ValueError:
        return timezone.localdate().year


@treasurer_only
def statement_search(request):
    q = request.GET.get('q', '').strip()
    found = []
    if q:
        found = Member.objects.all()
        for term in q.split():
            found = found.filter(Q(first_name__icontains=term) | Q(last_name__icontains=term)
                                 | Q(member_number__icontains=term))
        found = found.order_by('last_name', 'first_name')[:20]
    return render(request, 'finance/statement_search.html', {'q': q, 'found': found,
                                                             'year': timezone.localdate().year})


@treasurer_only
def member_statement(request, pk):
    member = get_object_or_404(Member, pk=pk)
    context = _statement_context(member, _year(request))
    context['own'] = False
    return render(request, 'finance/statement.html', context)


@login_required
def my_statement(request):
    member = request.user.linked_member
    if member is None:
        return render(request, NOT_LINKED)
    context = _statement_context(member, _year(request))
    context['own'] = True
    return render(request, 'finance/statement.html', context)
