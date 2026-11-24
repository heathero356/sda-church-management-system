import datetime

from django.core.paginator import Paginator
from django.shortcuts import render

from accounts.decorators import role_required

from .models import AuditEntry

# Only Administrators (role_required with no roles lets just them in)
admin_only = role_required()


@admin_only
def audit_log(request):
    entries = AuditEntry.objects.all()
    action = request.GET.get('action', '').strip()
    who = request.GET.get('user', '').strip()
    start = request.GET.get('from', '').strip()
    end = request.GET.get('to', '').strip()
    if action:
        entries = entries.filter(action=action)
    if who:
        entries = entries.filter(username__icontains=who)
    for value, lookup in ((start, 'created_at__date__gte'), (end, 'created_at__date__lte')):
        try:
            entries = entries.filter(**{lookup: datetime.date.fromisoformat(value)}) if value else entries
        except ValueError:
            pass
    actions = AuditEntry.objects.order_by().values_list('action', flat=True).distinct()
    page_obj = Paginator(entries, 50).get_page(request.GET.get('page'))
    query = request.GET.copy()
    query.pop('page', None)
    return render(request, 'audit/audit_log.html', {
        'page_obj': page_obj, 'actions': sorted(actions), 'action': action, 'who': who,
        'start': start, 'end': end, 'query': query.urlencode()})
