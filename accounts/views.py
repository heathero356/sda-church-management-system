from django.conf import settings
from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.core.cache import cache
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.crypto import get_random_string
from django.views.decorators.http import require_POST
from django.utils import timezone
from django.urls import reverse, reverse_lazy

from .church import church_info, format_service_times
from . import lockout
from .decorators import role_required
from .forms import ChurchProfileForm
from .models import ChurchProfile, User

Role = User.Role

# The Administrator manages accounts only, never member or finance data
admin_only = role_required()


def _pages():
    """What each role's dashboard shows. 'url': None means the module is not built yet."""
    return {
        Role.MEMBER: {
            'title': 'Member Dashboard',
            'intro': 'Your personal church records and updates.',
            'cards': [
                {'title': 'My Profile', 'text': 'View and update your contact details.',
                 'url': reverse('my_profile')},
                {'title': 'My Giving History', 'text': 'See your tithes and offerings.',
                 'url': reverse('my_giving')},
                {'title': 'Give by M-Pesa', 'text': 'Pay your tithe or offering from your phone.',
                 'url': reverse('give_online')},
                {'title': 'My Giving Statement', 'text': 'A printable yearly statement.',
                 'url': reverse('my_statement')},
                {'title': 'Announcements', 'text': 'News and notices from the church.',
                 'url': reverse('announcement_list')},
                {'title': 'Events', 'text': 'Upcoming events and registration.',
                 'url': reverse('event_list')},
            ],
        },
        Role.CLERK: {
            'title': 'Clerk Dashboard',
            'intro': 'Maintain membership and attendance records.',
            'cards': [
                {'title': 'Member Records', 'text': 'Add, edit and search church members.',
                 'url': reverse('member_list')},
                {'title': 'Follow-up List', 'text': 'Members who have stopped attending.',
                 'url': reverse('attendance_followup')},
                {'title': 'Quarterly Report', 'text': 'Membership and attendance for conference.',
                 'url': reverse('quarterly_report')},
                {'title': 'Export Members', 'text': 'Download the membership list (Excel or CSV).',
                 'url': reverse('members_export_page')},
                {'title': 'Announcements', 'text': 'News and notices from the church.',
                 'url': reverse('announcement_list')},
                {'title': 'Events', 'text': 'Upcoming events and registration.',
                 'url': reverse('event_list')},
            ],
        },
        Role.TREASURER: {
            'title': 'Treasurer Dashboard',
            'intro': 'Manage tithes, offerings and church finances.',
            'cards': [
                {'title': 'Finance Summary', 'text': 'Totals for this month and this year.',
                 'url': reverse('finance_home')},
                {'title': 'Record Giving', 'text': 'Enter cash tithes and offerings.',
                 'url': reverse('contribution_create')},
                {'title': 'M-Pesa Payments', 'text': 'Review and match mobile payments.',
                 'url': reverse('mpesa_list')},
                {'title': 'Payment Prompts', 'text': 'Send an M-Pesa prompt to a member\'s phone.',
                 'url': reverse('prompt_list')},
                {'title': 'Giving Records', 'text': 'Search receipts and past giving.',
                 'url': reverse('contribution_list')},
                {'title': 'Member Directory', 'text': 'Look up members (view only).',
                 'url': reverse('member_list')},
                {'title': 'Financial Reports', 'text': 'Giving by category, month and method, with download.',
                 'url': reverse('finance_report')},
                {'title': 'Remittances', 'text': 'Record money sent on to the Conference.',
                 'url': reverse('remittance_list')},
                {'title': 'Reconciliation', 'text': 'Check M-Pesa payments against giving records.',
                 'url': reverse('reconciliation')},
                {'title': 'Member Statements', 'text': 'Printable yearly giving statement for a member.',
                 'url': reverse('statement_search')},
                {'title': 'Announcements', 'text': 'News and notices from the church.',
                 'url': reverse('announcement_list')},
                {'title': 'Events', 'text': 'Upcoming events and registration.',
                 'url': reverse('event_list')},
            ],
        },
        Role.PASTOR: {
            'title': 'Pastor / Elder Dashboard',
            'intro': 'Oversight of church life and growth.',
            'cards': [
                {'title': 'Member Directory', 'text': 'Look up members (view only).',
                 'url': reverse('member_list')},
                {'title': 'Church Overview', 'text': 'Membership, attendance and giving at a glance.',
                 'url': reverse('church_overview')},
                {'title': 'Quarterly Report', 'text': 'Membership and attendance for conference.',
                 'url': reverse('quarterly_report')},
                {'title': 'Export Members', 'text': 'Download the membership list (Excel or CSV).',
                 'url': reverse('members_export_page')},
                {'title': 'Take Attendance', 'text': 'Record who was present at services and meetings.',
                 'url': reverse('session_list')},
                {'title': 'Attendance Reports', 'text': 'Attendance trends and member engagement.',
                 'url': reverse('attendance_report')},
                {'title': 'Follow-up List', 'text': 'Members who have stopped attending.',
                 'url': reverse('attendance_followup')},
                {'title': 'Announcements', 'text': 'Post news and notices, and email or text the church.',
                 'url': reverse('announcement_list')},
                {'title': 'Events', 'text': 'Create events and see who has registered.',
                 'url': reverse('event_list')},
                {'title': 'Sent Messages', 'text': 'Emails and texts sent to members, and whether they arrived.',
                 'url': reverse('message_history')},
                {'title': 'Financial Summary', 'text': 'Giving totals by category and month (no names).',
                 'url': reverse('finance_report')},
            ],
        },
        Role.ADMIN: {
            'title': 'Administrator Dashboard',
            'intro': 'Manage user accounts and system settings.',
            'cards': [
                {'title': 'User Accounts', 'text': 'Create users and assign roles.',
                 'url': reverse('admin:accounts_user_changelist')},
                {'title': 'Reset a Password', 'text': 'Give someone a temporary password.',
                 'url': reverse('user_list')},
                {'title': 'Audit Log', 'text': 'Who did what, and when.', 'url': reverse('audit_log')},
                {'title': 'M-Pesa Connection', 'text': 'Connect and test Safaricom Daraja.',
                 'url': reverse('daraja_status')},
                {'title': 'Backup & Restore', 'text': 'Save and restore a full copy of the church data.',
                 'url': reverse('backup_home')},
            ],
        },
    }


def _show(request, role):
    page = _pages()[role]
    # Only show sections that are built (they have a link)
    page['cards'] = [card for card in page['cards'] if card['url']]
    return render(request, 'dashboard.html', {'page': page, 'dashboard_role': role})


def home(request):
    """The public front page. Signed-in people go straight to the dashboard for their role."""
    if request.user.is_authenticated:
        return redirect(request.user.dashboard_url_name)
    from communications.models import Event
    events = Event.objects.filter(is_public=True, is_cancelled=False, starts_at__gte=timezone.now())[:3]
    info = church_info()
    return render(request, 'landing.html', {
        'events': events, 'church_name': info['name'],
        'service_times': info['service_times'], 'contact': info['contact']})


@role_required(Role.MEMBER)
def member_dashboard(request):
    return _show(request, Role.MEMBER)


@role_required(Role.CLERK)
def clerk_dashboard(request):
    return _show(request, Role.CLERK)


@role_required(Role.TREASURER)
def treasurer_dashboard(request):
    return _show(request, Role.TREASURER)


@role_required(Role.PASTOR)
def pastor_dashboard(request):
    return _show(request, Role.PASTOR)


# What each role can open. Shown to the Administrator so they know what they are granting.
ROLE_ACCESS = {
    Role.MEMBER: ['Their own profile', 'Their own giving history and receipts', 'Announcements', 'Events and registration'],
    Role.CLERK: ['Member records (add, edit, transfers)', 'Follow-up list', 'Quarterly report', 'Member export',
                 'Announcements and events (read)', 'Linking a login to a member record'],
    Role.TREASURER: ['Giving records and receipts', 'M-Pesa payments', 'Finance summary',
                     'Member directory (view only)', 'Announcements and events (read)'],
    Role.PASTOR: ['Attendance registers and reports', 'Church overview', 'Member directory (view only)',
                  'Announcements, events and messaging', 'Quarterly report and member export'],
    Role.ADMIN: ['User accounts and roles', 'Password resets', 'Audit log', 'Church details',
                 'Does NOT see member or giving records'],
}


def _last_backup():
    from backups.services import list_backups
    found = [b for b in list_backups() if b['kind'] in ('backup', 'uploaded')]
    return found[0]['made'] if found else None


def _admin_stats():
    from django.db.models import Count, Q
    from audit.models import AuditEntry
    from members.models import Member

    accounts = User.objects.all()
    active = accounts.filter(is_active=True)
    day_ago = timezone.now() - timezone.timedelta(hours=24)
    by_role = {row['role']: row['n'] for row in accounts.values('role').annotate(n=Count('id'))}
    active_by_role = {row['role']: row['n'] for row in active.values('role').annotate(n=Count('id'))}
    roles = [{'code': role.value, 'label': role.label, 'total': by_role.get(role.value, 0),
              'active': active_by_role.get(role.value, 0), 'access': ROLE_ACCESS[role]} for role in Role]
    linked_ids = set(Member.objects.exclude(user__isnull=True).values_list('user_id', flat=True))
    unlinked = [a for a in active.filter(role=Role.MEMBER) if a.pk not in linked_ids]
    return {
        'total': accounts.count(), 'active': active.count(), 'inactive': accounts.filter(is_active=False).count(),
        'never_signed_in': active.filter(last_login__isnull=True).count(),
        'must_change': active.filter(must_change_password=True).count(),
        'no_email': active.filter(Q(email='') | Q(email__isnull=True)).count(),
        'unlinked_members': len(unlinked),
        'roles': roles,
        'recent_logins': accounts.filter(last_login__isnull=False).order_by('-last_login')[:6],
        'failed_24h': AuditEntry.objects.filter(action='login failed', created_at__gte=day_ago).count(),
        'locked': lockout.locked_usernames(accounts.filter(is_active=True).values_list('username', flat=True)),
        'recent_activity': AuditEntry.objects.all()[:8],
        'last_backup': _last_backup(),
    }


def _sms_balance():
    from communications.sms import ping_balance
    cached = cache.get('ping_balance')
    if cached is None:
        cached = ping_balance()
        if cached is not None:
            cache.set('ping_balance', cached, 600)
    return cached


def _daraja_summary():
    from finance import daraja
    return {'configured': daraja.is_configured(), 'env': daraja.environment()}


def _system_info():
    from django.db import connection
    backend = settings.MAILERS['default']['BACKEND'].rsplit('.', 2)[-2] if hasattr(settings, 'MAILERS') else ''
    return {
        'database': connection.vendor.replace('mysql', 'MySQL').replace('sqlite', 'SQLite'),
        'debug': settings.DEBUG,
        'email': 'Real email is on' if backend == 'smtp' else 'Email is only printed in the terminal (test mode)',
        'email_real': backend == 'smtp',
        'sms': 'Real SMS is on' if settings.SMS_BACKEND != 'console' else 'SMS is only printed in the terminal (test mode)',
        'sms_real': settings.SMS_BACKEND != 'console',
        'sms_balance': _sms_balance(),
        'daraja': _daraja_summary(),
    }


@role_required(Role.ADMIN)
def admin_dashboard(request):
    from .church import saved_profile
    info = church_info()
    return render(request, 'accounts/admin_dashboard.html', {
        'stats': _admin_stats(), 'system': _system_info(), 'church': info,
        'church_saved': saved_profile() is not None})


@admin_only
def church_details_edit(request):
    from audit.services import record
    profile = ChurchProfile.objects.filter(pk=1).first()
    if profile is None:                    # first time: start from what is in church_details.py
        info = church_info()
        profile = ChurchProfile(name=info['name'], address=info['contact'].get('address', ''),
                                phone=info['contact'].get('phone', ''), email=info['contact'].get('email', ''),
                                service_times=format_service_times(info['service_times']))
    form = ChurchProfileForm(request.POST or None, instance=profile)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Church details saved. The home page and receipts now use them.')
        return redirect('dashboard_admin')
    return render(request, 'accounts/church_details_form.html', {'form': form})


# ---------------------------------------------------------------- passwords

class ChangePasswordView(auth_views.PasswordChangeView):
    """Anyone signed in can choose a new password. It is compulsory after an Administrator reset."""
    template_name = 'form_page.html'
    success_url = '/'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        forced = self.request.user.must_change_password
        context.update({
            'title': 'Choose a new password',
            'intro': ('An Administrator gave you a temporary password. Please choose your own now.'
                      if forced else 'Pick a password that is hard to guess and that you have not used elsewhere.'),
            'submit_label': 'Change password', 'no_cancel': forced, 'cancel_url': 'home'})
        return context

    def form_valid(self, form):
        from audit.services import record
        response = super().form_valid(form)
        user = self.request.user
        if user.must_change_password:
            user.must_change_password = False
            user.save(update_fields=['must_change_password'])
        record('password changed', 'User account', user.username, user=user)
        messages.success(self.request, 'Your password has been changed.')
        return response


TEMP_PASSWORD_CHARS = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'      # no look-alike characters


@admin_only
def user_list(request):
    from members.models import Member
    linked = set(Member.objects.exclude(user__isnull=True).values_list('user_id', flat=True))
    query = request.GET.get('q', '').strip()
    role = request.GET.get('role', '').strip()
    accounts = User.objects.order_by('role', 'username')
    if query:
        accounts = accounts.filter(username__icontains=query) | accounts.filter(first_name__icontains=query) \
            | accounts.filter(last_name__icontains=query)
    if role in Role.values:
        accounts = accounts.filter(role=role)
    rows = [{'a': a, 'has_email': bool(a.email), 'access': ROLE_ACCESS.get(a.role, []),
             'unlinked': a.role == Role.MEMBER and a.pk not in linked,
             'locked': lockout.is_locked(a.username)} for a in accounts]
    return render(request, 'accounts/user_list.html', {
        'rows': rows, 'q': query, 'role': role, 'roles': Role.choices})


@admin_only
@require_POST
def toggle_active(request, pk):
    """Switch an account off (it can no longer sign in) or back on. Nothing is deleted."""
    account = get_object_or_404(User, pk=pk)
    if account.pk == request.user.pk:
        messages.error(request, 'You cannot switch off your own account.')
    elif account.is_active and account.is_church_admin and \
            User.objects.filter(is_active=True).filter(role=Role.ADMIN).exclude(pk=account.pk).count() == 0 and \
            not User.objects.filter(is_active=True, is_superuser=True).exclude(pk=account.pk).exists():
        messages.error(request, 'This is the last active Administrator, so it cannot be switched off.')
    else:
        account.is_active = not account.is_active
        account.save(update_fields=['is_active'])
        messages.success(request, f'{account.username} is now {"active" if account.is_active else "switched off"}.')
    return redirect('user_list')


@admin_only
@require_POST
def reset_password(request, pk):
    from audit.services import record
    account = get_object_or_404(User, pk=pk)
    temporary = get_random_string(10, TEMP_PASSWORD_CHARS)
    account.set_password(temporary)
    account.must_change_password = True
    account.save(update_fields=['password', 'must_change_password'])
    record('password reset', 'User account', account.username)
    return render(request, 'accounts/password_reset_done.html', {'account': account, 'temporary': temporary})


# ------------------------------------------- "Forgot your password?" (everyone, by email)

def _reset_key(request):
    from audit.current import client_ip
    return f'pwreset:{client_ip(request) or "unknown"}'


class ForgotPasswordView(auth_views.PasswordResetView):
    """Anyone can ask for a reset link by email. The page never says whether the email exists."""
    template_name = 'registration/password_reset_form.html'
    email_template_name = 'registration/password_reset_email.txt'
    subject_template_name = 'registration/password_reset_subject.txt'
    success_url = reverse_lazy('password_reset_done')

    def post(self, request, *args, **kwargs):
        from audit.services import record
        key = _reset_key(request)
        cache.add(key, 0, 3600)
        try:
            tries = cache.incr(key)
        except ValueError:
            cache.set(key, 1, 3600)
            tries = 1
        if tries > settings.PASSWORD_RESET_MAX_PER_HOUR:
            record('reset blocked', 'User account', '', 'too many reset requests', request=request)
            form = self.get_form()
            form.add_error(None, 'Too many requests from this computer. Please wait an hour and try again, '
                                 'or ask the Administrator to reset your password.')
            return self.render_to_response(self.get_context_data(form=form), status=429)
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        self.extra_email_context = {'church_name': church_info()['name']}
        return super().form_valid(form)


class ForgotPasswordDoneView(auth_views.PasswordResetDoneView):
    template_name = 'registration/password_reset_done.html'


class ResetPasswordConfirmView(auth_views.PasswordResetConfirmView):
    template_name = 'registration/password_reset_confirm.html'
    success_url = reverse_lazy('password_reset_complete')
    post_reset_login = False

    def form_valid(self, form):
        from audit.services import record
        response = super().form_valid(form)
        user = form.user
        if user.must_change_password:
            user.must_change_password = False
            user.save(update_fields=['must_change_password'])
        record('password reset', 'User account', user.username, 'by the user, using an emailed link', user=user)
        return response


class ResetPasswordCompleteView(auth_views.PasswordResetCompleteView):
    template_name = 'registration/password_reset_complete.html'


# ------------------------------------------------------------------ sign-in protection

class SecureLoginView(auth_views.LoginView):
    """The normal sign-in page, but an account with too many wrong passwords is locked for a while."""
    redirect_authenticated_user = True

    def post(self, request, *args, **kwargs):
        from audit.services import record
        username = request.POST.get('username', '')
        if lockout.is_locked(username):
            record('login blocked', 'User account', username.strip()[:120], 'account locked', request=request)
            form = self.get_form()
            form.add_error(None, 'locked')
            context = self.get_context_data(form=form)
            context['locked'] = True
            context['lock_minutes'] = settings.LOGIN_LOCKOUT_MINUTES
            return self.render_to_response(context, status=429)
        return super().post(request, *args, **kwargs)


@admin_only
@require_POST
def unlock_account(request, pk):
    from audit.services import record
    account = get_object_or_404(User, pk=pk)
    record('unlocked', 'User account', account.username)
    messages.success(request, f'{account.username} can sign in again.')
    return redirect('user_list')


def csrf_failure(request, reason=''):
    """A friendly page instead of Django's bare 403 when a form's security token is missing or old."""
    return render(request, 'csrf_failure.html', status=403)
