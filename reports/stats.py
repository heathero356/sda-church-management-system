"""Numbers for the Pastor's overview and the quarterly report. Nothing here changes any data."""
import datetime
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.utils import timezone

from attendance.models import Session
from finance.models import Contribution
from members.models import Department, Member, Transfer

AGE_BANDS = [('Children (0-12)', 0, 12), ('Teens (13-17)', 13, 17), ('Young adults (18-35)', 18, 35),
             ('Adults (36-59)', 36, 59), ('Seniors (60+)', 60, 200)]


def age_on(born, today):
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def quarter_bounds(year, quarter):
    first_month = 3 * (quarter - 1) + 1
    start = datetime.date(year, first_month, 1)
    end_month = first_month + 2
    end = datetime.date(year + (end_month == 12), (end_month % 12) + 1, 1) - datetime.timedelta(days=1)
    return start, end


def current_quarter(today=None):
    today = today or timezone.localdate()
    return today.year, (today.month - 1) // 3 + 1


def attendance_summary(sessions):
    """Per-session present counts for approved registers, plus the average."""
    rows = []
    for s in sessions.annotate(present=Count('records')):
        rows.append({'session': s, 'present': s.present, 'visitors': s.visitors, 'total': s.present + s.visitors})
    average = round(sum(r['present'] for r in rows) / len(rows)) if rows else None
    return rows, average


def overview(today=None):
    today = today or timezone.localdate()
    members = Member.objects.all()
    by_status = {row['status']: row['n'] for row in members.values('status').annotate(n=Count('id'))}
    active = members.filter(status=Member.Status.ACTIVE)

    gender = {row['gender']: row['n'] for row in active.values('gender').annotate(n=Count('id'))}

    bands = {label: 0 for label, _, _ in AGE_BANDS}
    unknown_age = 0
    for born in active.values_list('date_of_birth', flat=True):
        if born is None:
            unknown_age += 1
            continue
        age = age_on(born, today)
        for label, low, high in AGE_BANDS:
            if low <= age <= high:
                bands[label] += 1
                break

    year_start = datetime.date(today.year, 1, 1)
    sessions = Session.objects.filter(finalised=True).order_by('-date', '-id')[:8]
    rows, average = attendance_summary(Session.objects.filter(pk__in=[s.pk for s in sessions]).order_by('-date', '-id'))

    # Giving is shown as totals only. The Pastor does not see who gave what.
    gifts = Contribution.objects.filter(is_void=False)
    months = []
    year, month = today.year, today.month
    for _ in range(6):
        total = gifts.filter(date_given__year=year, date_given__month=month).aggregate(t=Sum('amount'))['t'] or Decimal('0')
        months.append({'label': datetime.date(year, month, 1).strftime('%b %Y'), 'total': total})
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    months.reverse()

    departments = Department.objects.annotate(
        n=Count('members', filter=Q(members__status=Member.Status.ACTIVE))
    ).order_by('-n', 'name')

    return {
        'today': today,
        'total_records': members.count(),
        'active': active.count(),
        'by_status': [(label, by_status.get(value, 0)) for value, label in Member.Status.choices],
        'male': gender.get('M', 0), 'female': gender.get('F', 0),
        'bands': list(bands.items()), 'unknown_age': unknown_age,
        'joined_this_year': members.filter(joined_date__gte=year_start).count(),
        'baptised_this_year': members.filter(baptism_date__gte=year_start).count(),
        'transfers_in': Transfer.objects.filter(direction='in', transfer_date__gte=year_start).count(),
        'transfers_out': Transfer.objects.filter(direction='out', transfer_date__gte=year_start).count(),
        'attendance_rows': rows, 'attendance_average': average,
        'giving_months': months,
        'giving_year': gifts.filter(date_given__year=today.year).aggregate(t=Sum('amount'))['t'] or Decimal('0'),
        'departments': departments,
    }


def quarterly(year, quarter):
    start, end = quarter_bounds(year, quarter)
    members = Member.objects.all()
    sessions = Session.objects.filter(finalised=True, date__range=(start, end)).order_by('date', 'id')
    rows, average = attendance_summary(sessions)
    return {
        'year': year, 'quarter': quarter, 'start': start, 'end': end,
        'active_now': members.filter(status=Member.Status.ACTIVE).count(),
        'new_members': members.filter(joined_date__range=(start, end)).order_by('joined_date'),
        'baptisms': members.filter(baptism_date__range=(start, end)).order_by('baptism_date'),
        'transfers_in': Transfer.objects.filter(direction='in', transfer_date__range=(start, end)).select_related('member'),
        'transfers_out': Transfer.objects.filter(direction='out', transfer_date__range=(start, end)).select_related('member'),
        'attendance_rows': rows, 'attendance_average': average,
        'sessions_counted': len(rows),
        'sessions_waiting': Session.objects.filter(finalised=False, date__range=(start, end)).count(),
    }
