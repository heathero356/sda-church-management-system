import csv
import datetime
import io

from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from openpyxl import Workbook

from accounts.decorators import role_required
from accounts.models import User
from members.models import Member

from . import stats

Role = User.Role

# Reports hold personal data, so the Administrator is kept out.
pastor_only = role_required(Role.PASTOR, admin_allowed=False)
pastor_or_clerk = role_required(Role.PASTOR, Role.CLERK, admin_allowed=False)


@pastor_only
def church_overview(request):
    return render(request, 'reports/overview.html', stats.overview())


@pastor_or_clerk
def quarterly_report(request):
    this_year, this_quarter = stats.current_quarter()
    try:
        year = int(request.GET.get('year', this_year))
        quarter = int(request.GET.get('quarter', this_quarter))
    except ValueError:
        year, quarter = this_year, this_quarter
    if quarter not in (1, 2, 3, 4) or not 2000 <= year <= this_year + 1:
        year, quarter = this_year, this_quarter
    context = stats.quarterly(year, quarter)
    context['years'] = list(range(this_year, this_year - 6, -1))
    return render(request, 'reports/quarterly.html', context)


def _safe(value):
    """Stop spreadsheet programs treating a text cell as a formula."""
    text = '' if value is None else str(value)
    return "'" + text if text[:1] in ('=', '+', '-', '@') else text


HEADERS = ['Member number', 'First name', 'Last name', 'Gender', 'Date of birth', 'Marital status',
           'Phone', 'Email', 'Residence', 'Joined', 'Baptised', 'Status', 'Departments']


def _member_rows(status):
    found = Member.objects.prefetch_related('departments').order_by('last_name', 'first_name')
    if status != 'all':
        found = found.filter(status=status)
    for m in found:
        yield [m.member_number, m.first_name, m.last_name, m.get_gender_display(), m.date_of_birth or '',
               m.get_marital_status_display(), m.phone, m.email, m.residence, m.joined_date,
               m.baptism_date or '', m.get_status_display(), ', '.join(d.name for d in m.departments.all())]


@pastor_or_clerk
def members_export(request):
    status = request.GET.get('status', 'active')
    if status not in [value for value, _ in Member.Status.choices] + ['all']:
        status = 'active'
    kind = 'xlsx' if request.GET.get('format') == 'xlsx' else 'csv'
    stamp = timezone.localdate().isoformat()
    name = f'members-{status}-{stamp}.{kind}'

    if kind == 'xlsx':
        book = Workbook()
        sheet = book.active
        sheet.title = 'Members'
        sheet.append(HEADERS)
        for row in _member_rows(status):
            sheet.append([_safe(v) if isinstance(v, str) else v for v in row])
        buffer = io.BytesIO()
        book.save(buffer)
        response = HttpResponse(buffer.getvalue(),
                                content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    else:
        response = HttpResponse(content_type='text/csv')
        writer = csv.writer(response)
        writer.writerow(HEADERS)
        for row in _member_rows(status):
            writer.writerow([_safe(v) if isinstance(v, str) else v for v in row])
    response['Content-Disposition'] = f'attachment; filename="{name}"'
    return response


@pastor_or_clerk
def export_page(request):
    return render(request, 'reports/export.html', {
        'statuses': [(value, label, Member.objects.filter(status=value).count())
                     for value, label in Member.Status.choices],
        'total': Member.objects.count()})
