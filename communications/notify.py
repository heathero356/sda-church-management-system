"""Sending announcements and reminders to members by email and SMS, and keeping a record of each."""
from django.core.mail import send_mail
from django.utils import timezone

from members.models import Member

from . import sms
from .models import Notification

SMS_LIMIT = 160


def audience_members(department=None):
    """Members who should receive a church message: current members, optionally one department only."""
    members = Member.objects.filter(status__in=[Member.Status.ACTIVE, Member.Status.INACTIVE])
    if department is not None:
        members = members.filter(departments=department)
    return members.distinct()


def shorten(text, limit=SMS_LIMIT):
    text = ' '.join(text.split())
    return text if len(text) <= limit else text[:limit - 3].rstrip() + '...'


def event_when(event):
    return timezone.localtime(event.starts_at).strftime('%A %d %B %Y, %I:%M %p').replace(' 0', ' ')


def event_message(event, note=''):
    """(subject, email text, sms text) for a reminder about an event."""
    when = event_when(event)
    lines = [f'Reminder: {event.title}', f'When: {when}']
    if event.location:
        lines.append(f'Where: {event.location}')
    if note:
        lines += ['', note]
    short = f'Reminder: {event.title}, {when}' + (f' at {event.location}' if event.location else '')
    if note:
        short += f'. {note}'
    return f'Reminder: {event.title}', '\n'.join(lines), shorten(short)


def send_to_members(members, subject, email_text, sms_text, channels, user=None, announcement=None, event=None):
    """Send to each member by the chosen channels ('email', 'sms'). Returns a summary of what happened."""
    summary = {'members': 0, 'email_sent': 0, 'email_failed': 0, 'no_email': 0,
               'sms_sent': 0, 'sms_failed': 0, 'no_phone': 0}

    def log(member, channel, destination, ok, detail=''):
        Notification.objects.create(
            subject=subject[:200], member=member, channel=channel, destination=destination[:100],
            status=Notification.Status.SENT if ok else Notification.Status.FAILED, detail=detail[:200],
            announcement=announcement, event=event, created_by=user)

    for member in members:
        summary['members'] += 1
        if 'email' in channels:
            if not member.email:
                summary['no_email'] += 1
            else:
                try:
                    send_mail(subject, email_text, None, [member.email])
                except Exception as exc:       # a mail server problem must not stop the rest
                    summary['email_failed'] += 1
                    log(member, Notification.Channel.EMAIL, member.email, False, str(exc))
                else:
                    summary['email_sent'] += 1
                    log(member, Notification.Channel.EMAIL, member.email, True)
        if 'sms' in channels:
            number = sms.to_e164(member.phone)
            if not number:
                summary['no_phone'] += 1
            else:
                ok, detail = sms.send_sms(number, sms_text)
                summary['sms_sent' if ok else 'sms_failed'] += 1
                log(member, Notification.Channel.SMS, number, ok, detail)
    return summary


def describe(summary):
    """A short sentence for the success message."""
    parts = []
    if summary['email_sent'] or summary['email_failed']:
        parts.append(f"{summary['email_sent']} email(s) sent" + (f", {summary['email_failed']} failed"
                                                                  if summary['email_failed'] else ''))
    if summary['sms_sent'] or summary['sms_failed']:
        parts.append(f"{summary['sms_sent']} SMS sent" + (f", {summary['sms_failed']} failed"
                                                           if summary['sms_failed'] else ''))
    skipped = []
    if summary['no_email']:
        skipped.append(f"{summary['no_email']} without an email address")
    if summary['no_phone']:
        skipped.append(f"{summary['no_phone']} without a usable phone number")
    text = '; '.join(parts) or 'nothing was sent'
    return text + (f' (skipped: {", ".join(skipped)})' if skipped else '')
