from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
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
                {'title': 'My Profile', 'text': 'View and update your personal details.', 'url': None},
                {'title': 'My Giving History', 'text': 'See your tithes and offerings.', 'url': None},
                {'title': 'Announcements & Events', 'text': 'Latest news and upcoming programs.', 'url': None},
            ],
        },
        Role.CLERK: {
            'title': 'Clerk Dashboard',
            'intro': 'Maintain membership and attendance records.',
            'cards': [
                {'title': 'Member Records', 'text': 'Add, edit and search church members.',
                 'url': reverse('member_list')},
                {'title': 'Attendance', 'text': 'Record attendance for services and meetings.', 'url': None},
                {'title': 'Announcements & Events', 'text': 'Post notices and manage events.', 'url': None},
            ],
        },
        Role.TREASURER: {
            'title': 'Treasurer Dashboard',
            'intro': 'Manage tithes, offerings and church finances.',
            'cards': [
                {'title': 'Record Giving', 'text': 'Enter cash tithes and offerings.', 'url': None},
                {'title': 'M-Pesa Payments', 'text': 'Review and reconcile mobile payments.', 'url': None},
                {'title': 'Financial Reports', 'text': 'Giving summaries and remittances.', 'url': None},
            ],
        },
        Role.PASTOR: {
            'title': 'Pastor / Elder Dashboard',
            'intro': 'Oversight of church life and growth.',
            'cards': [
                {'title': 'Church Overview', 'text': 'Membership and growth statistics.', 'url': None},
                {'title': 'Attendance Reports', 'text': 'Attendance trends and inactive members.', 'url': None},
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

@login_required
def home(request):
    """After login, send each person to the dashboard for their role."""
    return redirect(request.user.dashboard_url_name)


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
