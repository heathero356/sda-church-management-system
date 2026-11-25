"""Locks an account after too many wrong passwords in a row.

The count comes from the audit log (it already records every failed sign-in), so no extra table is needed.
Failures only count since the person's last good sign-in or the last time an Administrator unlocked them.
"""
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from audit.models import AuditEntry


def _since(username):
    window = timezone.now() - timedelta(minutes=settings.LOGIN_LOCKOUT_MINUTES)
    last_reset = AuditEntry.objects.filter(target_label__iexact=username, action__in=['login', 'unlocked']) \
        .order_by('-created_at').values_list('created_at', flat=True).first()
    return max(window, last_reset) if last_reset else window


def failures(username):
    username = (username or '').strip()
    if not username:
        return 0
    return AuditEntry.objects.filter(action='login failed', target_label__iexact=username,
                                     created_at__gte=_since(username)).count()


def is_locked(username):
    return failures(username) >= settings.LOGIN_MAX_FAILURES


def locked_usernames(usernames):
    return {name for name in usernames if is_locked(name)}
