from .current import client_ip, current_request, current_user
from .models import AuditEntry


def record(action, target_type='', target_label='', detail='', user=None, request=None):
    """Add a line to the audit log. Never raises: a logging problem must not break the page."""
    try:
        request = request or current_request()
        user = user or current_user()
        AuditEntry.objects.create(
            user=user if user is not None and getattr(user, 'pk', None) else None,
            username=getattr(user, 'username', '') or '',
            action=action[:30], target_type=target_type[:40], target_label=str(target_label)[:120],
            detail=detail[:200], ip_address=client_ip(request))
    except Exception:       # pragma: no cover  (a failed log line must never stop real work)
        pass
