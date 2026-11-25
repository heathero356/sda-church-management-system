"""Automatic audit lines for the records that matter.

Only the NAMES of changed fields are logged, never their values, and records are identified by their
reference (member number, receipt number, M-Pesa code, username) rather than a person's name.
"""
from django.apps import apps
from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.db.models.signals import post_delete, post_save, pre_save

from .services import record

# model label -> (nice name, function giving the reference, auto-number field or None)
AUDITED = {
    'members.Member': ('Member', lambda o: o.member_number or f'#{o.pk}', 'member_number'),
    'members.Transfer': ('Transfer', lambda o: f'#{o.pk}', None),
    'members.Department': ('Department', lambda o: o.name, None),
    'finance.Contribution': ('Giving record', lambda o: o.receipt_number or f'#{o.pk}', 'receipt_number'),
    'finance.Remittance': ('Remittance', lambda o: f'#{o.pk}', None),
    'finance.Category': ('Giving category', lambda o: o.name, None),
    'finance.MpesaPayment': ('M-Pesa payment', lambda o: o.transaction_code, None),
    'attendance.Session': ('Attendance register', lambda o: f'{o.date:%Y-%m-%d} {o.get_kind_display()}', None),
    'communications.Announcement': ('Announcement', lambda o: o.title, None),
    'communications.Event': ('Event', lambda o: o.title, None),
    'accounts.User': ('User account', lambda o: o.username, None),
    'accounts.ChurchProfile': ('Church details', lambda o: 'church details', None),
}
# Fields that change on their own or are handled separately
IGNORE = {'created_at', 'updated_at', 'last_login', 'password', 'must_change_password', 'member_number',
          'receipt_number', 'published_at', 'voided_at', 'finalised_at', 'is_staff'}


def _changed_fields(instance):
    old = type(instance).objects.filter(pk=instance.pk).first()
    if old is None:
        return set(), None
    changed = set()
    for field in instance._meta.concrete_fields:
        if field.name in IGNORE or field.name == 'id':
            continue
        if getattr(old, field.attname) != getattr(instance, field.attname):
            changed.add(field.name)
    return changed, old


def _pre_save(sender, instance, raw=False, **kwargs):
    label = sender._meta.label
    if label not in AUDITED or raw:
        return
    instance._audit_changed, instance._audit_old = (set(), None) if instance.pk is None else _changed_fields(instance)


def _special_action(label, instance, changed):
    if label in ('finance.Contribution', 'finance.Remittance') and 'is_void' in changed and instance.is_void:
        return 'voided'
    if label == 'attendance.Session' and 'finalised' in changed:
        return 'approved' if instance.finalised else 'reopened'
    if label == 'communications.Announcement' and 'is_published' in changed:
        return 'published' if instance.is_published else 'withdrawn'
    if label == 'communications.Event' and 'is_cancelled' in changed and instance.is_cancelled:
        return 'cancelled'
    if label == 'finance.MpesaPayment' and 'status' in changed:
        return 'matched' if instance.status == 'matched' else 'status changed'
    if label == 'accounts.User' and 'role' in changed:
        return 'role changed'
    return None


def _post_save(sender, instance, created, raw=False, **kwargs):
    label = sender._meta.label
    if label not in AUDITED or raw:
        return
    nice, ref, number_field = AUDITED[label]
    changed = getattr(instance, '_audit_changed', set())
    old = getattr(instance, '_audit_old', None)

    if created:
        if number_field and not getattr(instance, number_field):
            return                        # logged on the save that gives it its number
        record('created', nice, ref(instance))
        return
    if number_field and old is not None and not getattr(old, number_field) and getattr(instance, number_field):
        record('created', nice, ref(instance))
        return
    if not changed:
        return
    action = _special_action(label, instance, changed)
    detail = 'fields: ' + ', '.join(sorted(changed))
    record(action or 'changed', nice, ref(instance), detail if not action else '')


def _post_delete(sender, instance, **kwargs):
    label = sender._meta.label
    if label in AUDITED:
        nice, ref, _ = AUDITED[label]
        record('deleted', nice, ref(instance))


def _logged_in(sender, request, user, **kwargs):
    record('login', 'User account', user.username, user=user, request=request)


def _logged_out(sender, request, user, **kwargs):
    if user is not None:
        record('logout', 'User account', user.username, user=user, request=request)


def _login_failed(sender, credentials, request=None, **kwargs):
    record('login failed', 'User account', str((credentials or {}).get('username', ''))[:120], request=request)


def connect():
    for label in AUDITED:
        model = apps.get_model(label)
        pre_save.connect(_pre_save, sender=model, dispatch_uid=f'audit_pre_{label}')
        post_save.connect(_post_save, sender=model, dispatch_uid=f'audit_post_{label}')
        post_delete.connect(_post_delete, sender=model, dispatch_uid=f'audit_del_{label}')
    user_logged_in.connect(_logged_in, dispatch_uid='audit_login')
    user_logged_out.connect(_logged_out, dispatch_uid='audit_logout')
    user_login_failed.connect(_login_failed, dispatch_uid='audit_login_failed')
