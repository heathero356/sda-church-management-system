from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Max
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from accounts.models import User
from members.models import Member

from .forms import SessionForm
from .models import AttendanceRecord, Session

Role = User.Role

# Per the proposal the Pastor/Elder records and approves attendance. The Clerk may see the
# follow-up list so inactive members can be marked. Nobody else, including members, can change it.
pastor_only = role_required(Role.PASTOR, admin_allowed=False)
pastor_or_clerk = role_required(Role.PASTOR, Role.CLERK, admin_allowed=False)

WINDOWS = (3, 4, 6, 8)


def _kind(request):
    kind = request.GET.get('kind', Session.Kind.SERVICE)
    return kind if kind in Session.Kind.values else Session.Kind.SERVICE


# ---------------------------------------------------------------- sessions

@pastor_only
def session_list(request):
    kind = request.GET.get('kind', '')
    sessions = Session.objects.annotate(present=Count('records')).order_by('-date', '-id')
    if kind in Session.Kind.values:
        sessions = sessions.filter(kind=kind)
    page_obj = Paginator(sessions, 12).get_page(request.GET.get('page'))
    return render(request, 'attendance/session_list.html', {
        'page_obj': page_obj, 'kind': kind, 'kinds': Session.Kind.choices})


@pastor_only
def session_create(request):
    form = SessionForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        session = form.save(commit=False)
        session.created_by = request.user
        session.save()
        messages.success(request, 'Session created. Mark who was present.')
        return redirect('session_take', pk=session.pk)
    return render(request, 'form_page.html', {
        'form': form, 'title': 'New session',
        'intro': 'Create the service or meeting first, then mark who was present.',
        'cancel_url': 'session_list', 'submit_label': 'Create and take attendance'})


@pastor_only
def session_detail(request, pk):
    session = get_object_or_404(Session, pk=pk)
    present_ids = set(session.records.values_list('member_id', flat=True))
    eligible = list(session.eligible_members())
    present = [m for m in eligible if m.pk in present_ids]
    absent = [m for m in eligible if m.pk not in present_ids]
    return render(request, 'attendance/session_detail.html', {
        'session': session, 'present': present, 'absent': absent,
        'eligible_count': len(eligible),
        'percent': round(100 * len(present) / len(eligible)) if eligible else 0,
    })


@pastor_only
def session_take(request, pk):
    session = get_object_or_404(Session, pk=pk)
    if session.finalised:
        messages.error(request, 'This register has been approved and is locked. Reopen it to make changes.')
        return redirect('session_detail', pk=session.pk)

    members = list(session.eligible_members())
    allowed = {m.pk for m in members}

    if request.method == 'POST':
        ids = {int(i) for i in request.POST.getlist('present') if i.isdigit()} & allowed
        try:
            visitors = max(0, min(int(request.POST.get('visitors') or 0), 10000))
        except ValueError:
            visitors = 0
        with transaction.atomic():
            session.records.exclude(member_id__in=ids).delete()
            existing = set(session.records.values_list('member_id', flat=True))
            AttendanceRecord.objects.bulk_create(
                [AttendanceRecord(session=session, member_id=i) for i in ids - existing])
            session.visitors = visitors
            session.save(update_fields=['visitors'])
        messages.success(request, f'Attendance saved: {len(ids)} members present.')
        return redirect('session_detail', pk=session.pk)

    return render(request, 'attendance/session_take.html', {
        'session': session, 'members': members,
        'present_ids': set(session.records.values_list('member_id', flat=True))})


@pastor_only
@require_POST
def session_finalise(request, pk):
    session = get_object_or_404(Session, pk=pk)
    if not session.finalised:
        session.finalised, session.finalised_by, session.finalised_at = True, request.user, timezone.now()
        session.save(update_fields=['finalised', 'finalised_by', 'finalised_at'])
        messages.success(request, 'Register approved and locked. It now counts in the reports.')
    return redirect('session_detail', pk=session.pk)


@pastor_only
@require_POST
def session_reopen(request, pk):
    session = get_object_or_404(Session, pk=pk)
    if session.finalised:
        session.finalised, session.finalised_by, session.finalised_at = False, None, None
        session.save(update_fields=['finalised', 'finalised_by', 'finalised_at'])
        messages.success(request, 'Register reopened. It will not count in reports until approved again.')
    return redirect('session_detail', pk=session.pk)


# ---------------------------------------------------------------- reports

def _current_members():
    return Member.objects.exclude(status__in=[Member.Status.TRANSFERRED, Member.Status.DECEASED])


@pastor_only
def attendance_report(request):
    kind = _kind(request)
    sessions = list(Session.objects.filter(finalised=True, kind=kind).annotate(present=Count('records'))
                    .order_by('date'))
    recent = sessions[-12:]

    trend = []
    for s in recent:
        eligible = s.eligible_members().count()
        trend.append({'session': s, 'present': s.present, 'eligible': eligible,
                      'percent': round(100 * s.present / eligible) if eligible else 0})

    summary = None
    if sessions:
        counts = [s.present for s in sessions]
        summary = {'sessions': len(sessions), 'average': round(sum(counts) / len(counts), 1),
                   'highest': max(counts), 'lowest': min(counts),
                   'visitors': sum(s.visitors for s in sessions)}

    # Each member's attendance rate across these sessions
    attended = dict(AttendanceRecord.objects.filter(session__in=sessions)
                    .values_list('member').annotate(n=Count('id')))
    engagement = []
    for m in _current_members():
        possible = sum(1 for s in sessions if s.date >= m.joined_date)
        if possible:
            got = attended.get(m.pk, 0)
            engagement.append({'member': m, 'attended': got, 'possible': possible,
                               'percent': round(100 * got / possible)})
    engagement.sort(key=lambda row: (row['percent'], row['member'].last_name))

    return render(request, 'attendance/report.html', {
        'kind': kind, 'kinds': Session.Kind.choices, 'trend': trend, 'summary': summary,
        'engagement': engagement[:100]})


@pastor_or_clerk
def attendance_followup(request):
    """Active members who attended none of the last N approved sessions since they joined."""
    kind = _kind(request)
    try:
        window = int(request.GET.get('last', 4))
    except ValueError:
        window = 4
    window = window if window in WINDOWS else 4

    sessions = list(Session.objects.filter(finalised=True, kind=kind).order_by('-date')[:window])
    flagged = []
    if len(sessions) == window:
        present = set(AttendanceRecord.objects.filter(session__in=sessions).values_list('member_id', flat=True))
        last_seen = dict(AttendanceRecord.objects.values_list('member').annotate(d=Max('session__date')))
        for m in Member.objects.filter(status__in=[Member.Status.ACTIVE, Member.Status.INACTIVE]):
            full_window = all(s.date >= m.joined_date for s in sessions)   # joined before all of them
            if full_window and m.pk not in present:
                flagged.append({'member': m, 'last_seen': last_seen.get(m.pk)})
        flagged.sort(key=lambda row: row['member'].last_name)

    return render(request, 'attendance/followup.html', {
        'kind': kind, 'kinds': Session.Kind.choices, 'window': window, 'windows': WINDOWS,
        'sessions_found': len(sessions), 'flagged': flagged,
        'from_date': sessions[-1].date if sessions else None, 'to_date': sessions[0].date if sessions else None,
        'can_edit_members': request.user.role == Role.CLERK})
