import csv

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from accounts.models import User

from . import notify
from .forms import AnnouncementForm, EventForm, SendForm
from .models import Announcement, Event, EventRegistration, Notification

Role = User.Role

# The Pastor/Elder posts announcements and runs events. Everyone signed in can read them,
# and a member whose login is linked to a membership record can register for events.
pastor_only = role_required(Role.PASTOR, admin_allowed=False)


def _is_pastor(user):
    return user.role == Role.PASTOR


def _visible_announcements(user):
    """Published, not expired, and meant for this person (the whole church or one of their departments)."""
    today = timezone.localdate()
    found = Announcement.objects.filter(is_published=True).filter(
        Q(expires_on__isnull=True) | Q(expires_on__gte=today))
    if _is_pastor(user):
        return found
    member = user.linked_member
    department_ids = list(member.departments.values_list('pk', flat=True)) if member else []
    return found.filter(Q(department__isnull=True) | Q(department_id__in=department_ids))


# ---------------------------------------------------------------- announcements

@login_required
def announcement_list(request):
    if _is_pastor(request.user):
        items = Announcement.objects.select_related('department')       # the Pastor also sees drafts
    else:
        items = _visible_announcements(request.user).select_related('department')
    page_obj = Paginator(items, 10).get_page(request.GET.get('page'))
    return render(request, 'communications/announcement_list.html', {
        'page_obj': page_obj, 'can_manage': _is_pastor(request.user)})


@login_required
def announcement_detail(request, pk):
    if _is_pastor(request.user):
        announcement = get_object_or_404(Announcement.objects.select_related('department'), pk=pk)
    else:
        announcement = get_object_or_404(_visible_announcements(request.user), pk=pk)

    context = {'a': announcement, 'can_manage': _is_pastor(request.user)}
    if _is_pastor(request.user):
        audience = notify.audience_members(announcement.department)
        context.update({
            'send_form': SendForm(),
            'audience_total': audience.count(),
            'audience_email': audience.exclude(email='').count(),
            'sent_log': announcement.notifications.select_related('member')[:50],
            'sent_counts': announcement.notifications.values('channel', 'status').annotate(n=Count('id')),
        })
    return render(request, 'communications/announcement_detail.html', context)


@pastor_only
def announcement_create(request):
    form = AnnouncementForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        announcement = form.save(commit=False)
        announcement.created_by = request.user
        announcement.save()
        messages.success(request, 'Saved as a draft. Nobody sees it until you publish it.')
        return redirect('announcement_detail', pk=announcement.pk)
    return render(request, 'form_page.html', {
        'form': form, 'title': 'New announcement',
        'intro': 'It is saved as a draft first. You choose when to publish it.',
        'cancel_url': 'announcement_list', 'submit_label': 'Save draft'})


@pastor_only
def announcement_edit(request, pk):
    announcement = get_object_or_404(Announcement, pk=pk)
    if announcement.is_published:
        messages.error(request, 'A published announcement cannot be edited. Withdraw it first.')
        return redirect('announcement_detail', pk=pk)
    form = AnnouncementForm(request.POST or None, instance=announcement)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Draft updated.')
        return redirect('announcement_detail', pk=pk)
    return render(request, 'form_page.html', {
        'form': form, 'title': 'Edit announcement', 'cancel_url': 'announcement_list', 'submit_label': 'Save'})


@pastor_only
@require_POST
def announcement_publish(request, pk):
    announcement = get_object_or_404(Announcement, pk=pk)
    if announcement.is_published:
        messages.error(request, 'This announcement is already published.')
        return redirect('announcement_detail', pk=pk)
    form = SendForm(request.POST)
    form.is_valid()
    channels = form.channels

    announcement.is_published = True
    announcement.published_at = timezone.now()
    announcement.published_by = request.user
    announcement.save(update_fields=['is_published', 'published_at', 'published_by'])

    if channels:
        body = announcement.body
        footer = f'\n\n{request.user.get_full_name() or "The church office"}'
        summary = notify.send_to_members(
            notify.audience_members(announcement.department), announcement.title, body + footer,
            notify.shorten(f'{announcement.title}: {body}'), channels,
            user=request.user, announcement=announcement)
        said = notify.describe(summary)
        messages.success(request, f'Published. {said[0].upper()}{said[1:]}.')
    else:
        messages.success(request, 'Published. Members can now read it when they sign in.')
    return redirect('announcement_detail', pk=pk)


@pastor_only
@require_POST
def announcement_unpublish(request, pk):
    announcement = get_object_or_404(Announcement, pk=pk)
    if announcement.is_published:
        announcement.is_published = False
        announcement.save(update_fields=['is_published'])
        messages.success(request, 'Withdrawn. It is a draft again. Emails and texts already sent cannot be recalled.')
    return redirect('announcement_detail', pk=pk)


@pastor_only
@require_POST
def announcement_pin(request, pk):
    announcement = get_object_or_404(Announcement, pk=pk)
    announcement.is_pinned = not announcement.is_pinned
    announcement.save(update_fields=['is_pinned'])
    messages.success(request, 'Pinned. It now shows at the top.' if announcement.is_pinned else 'Unpinned.')
    return redirect('announcement_detail', pk=pk)


# ---------------------------------------------------------------- sent messages

@pastor_only
def message_history(request):
    """Everything the system has emailed or texted, newest first, so the Pastor can check delivery."""
    channel = request.GET.get('channel', '')
    status = request.GET.get('status', '')
    items = Notification.objects.select_related('member', 'announcement', 'event')
    if channel in Notification.Channel.values:
        items = items.filter(channel=channel)
    else:
        channel = ''
    if status in Notification.Status.values:
        items = items.filter(status=status)
    else:
        status = ''
    totals = {row['status']: row['n'] for row in Notification.objects.values('status').annotate(n=Count('id'))}
    page_obj = Paginator(items.order_by('-created_at', '-pk'), 25).get_page(request.GET.get('page'))
    return render(request, 'communications/message_history.html', {
        'page_obj': page_obj, 'channel': channel, 'status': status,
        'total_sent': totals.get('sent', 0), 'total_failed': totals.get('failed', 0)})


# ---------------------------------------------------------------- events

def _event_state(event, member):
    """What this person can do about an event."""
    registered = bool(member) and event.registrations.filter(member=member).exists()
    problem = event.registration_problem()
    return {
        'registered': registered,
        'can_register': bool(member) and not registered and problem is None,
        'problem': None if (registered or problem is None) else problem,
        'no_member': member is None and problem is None,
    }


@login_required
def event_list(request):
    show = 'past' if request.GET.get('show') == 'past' else 'upcoming'
    now = timezone.now()
    events = Event.objects.select_related('department').annotate(n_registered=Count('registrations'))
    events = events.filter(starts_at__lt=now).order_by('-starts_at') if show == 'past' \
        else events.filter(starts_at__gte=now).order_by('starts_at')

    member = request.user.linked_member
    registered_ids = set(member.event_registrations.values_list('event_id', flat=True)) if member else set()
    page_obj = Paginator(events, 10).get_page(request.GET.get('page'))
    for event in page_obj:
        event.i_registered = event.pk in registered_ids
    return render(request, 'communications/event_list.html', {
        'page_obj': page_obj, 'show': show, 'can_manage': _is_pastor(request.user)})


@login_required
def event_detail(request, pk):
    event = get_object_or_404(Event.objects.select_related('department'), pk=pk)
    member = request.user.linked_member
    context = {'event': event, 'can_manage': _is_pastor(request.user), **_event_state(event, member)}
    if _is_pastor(request.user):
        registrations = list(event.registrations.select_related('member'))
        context.update({'registrations': registrations, 'checked_in': sum(1 for r in registrations if r.attended),
                        'send_form': SendForm(),
                        'sent_log': event.notifications.select_related('member')[:30]})
    return render(request, 'communications/event_detail.html', context)


@pastor_only
def event_create(request):
    form = EventForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        event = form.save(commit=False)
        event.created_by = request.user
        event.save()
        messages.success(request, 'Event created.')
        return redirect('event_detail', pk=event.pk)
    return render(request, 'form_page.html', {
        'form': form, 'title': 'New event', 'cancel_url': 'event_list', 'submit_label': 'Create event'})


@pastor_only
def event_edit(request, pk):
    event = get_object_or_404(Event, pk=pk)
    form = EventForm(request.POST or None, instance=event)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Event updated.')
        return redirect('event_detail', pk=pk)
    return render(request, 'form_page.html', {
        'form': form, 'title': f'Edit {event.title}', 'cancel_url': 'event_list', 'submit_label': 'Save'})


@pastor_only
@require_POST
def event_cancel(request, pk):
    event = get_object_or_404(Event, pk=pk)
    if not event.is_cancelled:
        event.is_cancelled = True
        event.save(update_fields=['is_cancelled'])
        messages.success(request, 'Event cancelled. You can send the registered members a message from this page.')
    return redirect('event_detail', pk=pk)


@login_required
@require_POST
def event_register(request, pk):
    event = get_object_or_404(Event, pk=pk)
    member = request.user.linked_member
    if member is None:
        messages.error(request, 'Your login is not linked to a membership record yet. Please ask the Church Clerk.')
        return redirect('event_detail', pk=pk)
    with transaction.atomic():
        problem = event.registration_problem()
        if problem:
            messages.error(request, problem)
        elif EventRegistration.objects.filter(event=event, member=member).exists():
            messages.info(request, 'You are already registered.')
        else:
            EventRegistration.objects.create(event=event, member=member)
            messages.success(request, f'You are registered for {event.title}. See you there!')
    return redirect('event_detail', pk=pk)


@login_required
@require_POST
def event_unregister(request, pk):
    event = get_object_or_404(Event, pk=pk)
    member = request.user.linked_member
    if member is not None and event.registrations.filter(member=member).delete()[0]:
        messages.success(request, 'Your registration has been cancelled.')
    return redirect('event_detail', pk=pk)


@pastor_only
@require_POST
def event_reminder(request, pk):
    event = get_object_or_404(Event, pk=pk)
    form = SendForm(request.POST)
    form.is_valid()
    if not form.channels:
        messages.error(request, 'Tick email, SMS or both to send a reminder.')
        return redirect('event_detail', pk=pk)
    subject, email_text, sms_text = notify.event_message(event, form.cleaned_data.get('note', ''))
    members = [r.member for r in event.registrations.select_related('member')]
    if not members:
        messages.error(request, 'Nobody has registered yet, so there is nobody to remind.')
        return redirect('event_detail', pk=pk)
    summary = notify.send_to_members(members, subject, email_text, sms_text, form.channels,
                                     user=request.user, event=event)
    messages.success(request, f'Reminder to {len(members)} registered member(s): {notify.describe(summary)}.')
    return redirect('event_detail', pk=pk)


@pastor_only
@require_POST
def event_checkin(request, pk, reg_pk):
    """Tick a registered member as present on the day (press again to undo)."""
    registration = get_object_or_404(EventRegistration, pk=reg_pk, event_id=pk)
    registration.attended = not registration.attended
    registration.checked_in_at = timezone.now() if registration.attended else None
    registration.save(update_fields=['attended', 'checked_in_at'])
    return redirect('event_detail', pk=pk)


@pastor_only
def event_registrations_csv(request, pk):
    event = get_object_or_404(Event, pk=pk)
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="event-{event.pk}-registrations.csv"'
    writer = csv.writer(response)
    writer.writerow(['Member number', 'Name', 'Phone', 'Registered', 'Present'])
    for r in event.registrations.select_related('member'):
        writer.writerow([r.member.member_number, r.member.full_name, r.member.phone,
                         timezone.localtime(r.created_at).strftime('%Y-%m-%d %H:%M'), 'Yes' if r.attended else 'No'])
    return response
