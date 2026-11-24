from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils import timezone
from django.urls import reverse

from .decorators import role_required
from .models import User

Role = User.Role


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
                {'title': 'Giving Records', 'text': 'Search receipts and past giving.',
                 'url': reverse('contribution_list')},
                {'title': 'Member Directory', 'text': 'Look up members (view only).',
                 'url': reverse('member_list')},
                {'title': 'Financial Reports', 'text': 'Giving summaries and remittances.', 'url': None},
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
                {'title': 'Church Overview', 'text': 'Membership and growth statistics.', 'url': None},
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
                {'title': 'Financial Summary', 'text': 'High-level view of giving.', 'url': None},
            ],
        },
        Role.ADMIN: {
            'title': 'Administrator Dashboard',
            'intro': 'Manage user accounts and system settings.',
            'cards': [
                {'title': 'User Accounts', 'text': 'Create users and assign roles.',
                 'url': reverse('admin:accounts_user_changelist')},
                {'title': 'Audit Log', 'text': 'Who did what, and when.', 'url': None},
                {'title': 'Backup & Restore', 'text': 'Protect the church data.', 'url': None},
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
    contact = getattr(settings, 'CHURCH_CONTACT', {})
    from communications.models import Event
    events = Event.objects.filter(is_public=True, is_cancelled=False, starts_at__gte=timezone.now())[:3]
    return render(request, 'landing.html', {
        'events': events,
        'church_name': getattr(settings, 'CHURCH_NAME', 'Seventh-day Adventist Church'),
        'service_times': getattr(settings, 'CHURCH_SERVICE_TIMES', []),
        'contact': {key: value for key, value in contact.items() if value},
    })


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


@role_required(Role.ADMIN)
def admin_dashboard(request):
    return _show(request, Role.ADMIN)
