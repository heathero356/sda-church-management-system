import csv

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from accounts.models import User

from . import importer
from .forms import ImportForm, MemberForm, MemberStatusForm, MyDetailsForm, TransferOutForm
from .models import Department, Member, Transfer

Role = User.Role

# Per the proposal: only the Clerk edits membership data. The Treasurer and Pastor/Elder
# can read it. The Administrator manages accounts only and has no access to member records.
VIEW_ROLES = (Role.CLERK, Role.TREASURER, Role.PASTOR)
EDIT_ROLES = (Role.CLERK,)


def _can_edit(user):
    return user.role in EDIT_ROLES


@role_required(*VIEW_ROLES, admin_allowed=False)
def member_list(request):
    q = request.GET.get('q', '').strip()
    status = request.GET.get('status', '')
    department = request.GET.get('department', '')

    members = Member.objects.all()
    for term in q.split():
        members = members.filter(
            Q(first_name__icontains=term) | Q(last_name__icontains=term)
            | Q(member_number__icontains=term) | Q(phone__icontains=term)
        )
    if status in Member.Status.values:
        members = members.filter(status=status)
    if department.isdigit():
        members = members.filter(departments__pk=int(department))

    paginator = Paginator(members, 10)
    page_obj = paginator.get_page(request.GET.get('page'))

    params = request.GET.copy()
    params.pop('page', None)

    return render(request, 'members/member_list.html', {
        'page_obj': page_obj,
        'total': paginator.count,
        'q': q,
        'status': status,
        'department': department,
        'statuses': Member.Status.choices,
        'departments': Department.objects.all(),
        'querystring': params.urlencode(),
        'can_edit': _can_edit(request.user),
    })


@role_required(*VIEW_ROLES, admin_allowed=False)
def member_detail(request, pk):
    member = get_object_or_404(Member, pk=pk)
    can_edit = _can_edit(request.user)

    giving = None
    if request.user.role == Role.TREASURER:     # only the Treasurer sees giving on a member's page
        from django.db.models import Sum
        from django.utils import timezone
        this_year = member.contributions.filter(is_void=False, date_given__year=timezone.localdate().year)
        giving = {'total': this_year.aggregate(t=Sum('amount'))['t'] or 0, 'count': this_year.count()}

    return render(request, 'members/member_detail.html', {
        'member': member,
        'giving': giving,
        'can_edit': can_edit,
        'status_form': MemberStatusForm(instance=member) if can_edit else None,
        'transfers': member.transfers.all(),
        'can_transfer_out': can_edit and member.status in (Member.Status.ACTIVE, Member.Status.INACTIVE),
    })


@role_required(*EDIT_ROLES, admin_allowed=False)
def member_create(request):
    form = MemberForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            member = form.save()
            origin = form.cleaned_data.get('transferred_from')
            if origin:
                Transfer.objects.create(member=member, direction=Transfer.Direction.IN, church=origin,
                                        transfer_date=member.joined_date, recorded_by=request.user)
        messages.success(request, f'{member.full_name} registered with member number {member.member_number}.')
        return redirect('member_detail', pk=member.pk)
    return render(request, 'members/member_form.html', {'form': form, 'title': 'Register new member'})


@role_required(*EDIT_ROLES, admin_allowed=False)
def member_edit(request, pk):
    member = get_object_or_404(Member, pk=pk)
    form = MemberForm(request.POST or None, instance=member)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, f'{member.full_name} updated.')
        return redirect('member_detail', pk=member.pk)
    return render(request, 'members/member_form.html', {
        'form': form, 'title': f'Edit {member.full_name}', 'member': member})


@role_required(*EDIT_ROLES, admin_allowed=False)
@require_POST
def member_status(request, pk):
    member = get_object_or_404(Member, pk=pk)
    form = MemberStatusForm(request.POST, instance=member)
    if form.is_valid():
        form.save()
        messages.success(request, f'{member.full_name} is now marked {member.get_status_display().lower()}.')
    else:
        messages.error(request, 'Choose a valid status.')
    return redirect('member_detail', pk=member.pk)


@role_required(*EDIT_ROLES, admin_allowed=False)
def member_transfer_out(request, pk):
    member = get_object_or_404(Member, pk=pk)
    if member.status not in (Member.Status.ACTIVE, Member.Status.INACTIVE):
        messages.error(request, f'{member.full_name} is marked {member.get_status_display().lower()} '
                                'and cannot be transferred.')
        return redirect('member_detail', pk=member.pk)

    form = TransferOutForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            transfer = form.save(commit=False)
            transfer.member = member
            transfer.direction = Transfer.Direction.OUT
            transfer.recorded_by = request.user
            transfer.save()
            member.status = Member.Status.TRANSFERRED
            member.save(update_fields=['status', 'updated_at'])
        messages.success(request, f'Transfer recorded. {member.full_name} is now marked transferred out.')
        return redirect('transfer_letter', pk=transfer.pk)
    return render(request, 'members/transfer_form.html', {'form': form, 'member': member})


@role_required(*EDIT_ROLES, admin_allowed=False)
def transfer_letter(request, pk):
    transfer = get_object_or_404(Transfer, pk=pk, direction=Transfer.Direction.OUT)
    return render(request, 'members/transfer_letter.html', {
        'transfer': transfer,
        'member': transfer.member,
        'church_name': __import__('accounts.church', fromlist=['church_name']).church_name(),
    })


@role_required(*EDIT_ROLES, admin_allowed=False)
def member_import(request):
    form = ImportForm(request.POST or None, request.FILES or None)
    result = None
    if request.method == 'POST' and form.is_valid():
        try:
            result = importer.import_members(form.cleaned_data['file'])
        except importer.ImportFileError as exc:
            form.add_error('file', str(exc))
        else:
            if result['created']:
                messages.success(request, f"{result['created']} member(s) imported.")
    return render(request, 'members/member_import.html', {'form': form, 'result': result})


@role_required(*EDIT_ROLES, admin_allowed=False)
def member_import_template(request):
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="member_import_template.csv"'
    writer = csv.writer(response)
    writer.writerow(importer.TEMPLATE_HEADER)
    writer.writerow(importer.TEMPLATE_EXAMPLE)
    return response


# ---------------------------------------------------------------- A member's own details

@login_required
def my_profile(request):
    member = request.user.linked_member
    if member is None:
        return render(request, 'members/not_linked.html')
    return render(request, 'members/my_profile.html', {'member': member})


@login_required
def my_profile_edit(request):
    member = request.user.linked_member
    if member is None:
        return render(request, 'members/not_linked.html')
    form = MyDetailsForm(request.POST or None, instance=member)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Your details have been updated.')
        return redirect('my_profile')
    return render(request, 'form_page.html', {
        'form': form, 'title': 'Update my contact details',
        'intro': 'You can change your phone number, email and residence. To change anything else, ask the Clerk.',
        'cancel_url': 'my_profile', 'submit_label': 'Save'})
