import shutil
import uuid

from django.contrib import messages
from django.contrib.auth import logout
from django.http import FileResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from audit.services import record

from . import services

admin_only = role_required()
CONFIRM_WORD = 'RESTORE'


@admin_only
def backup_home(request):
    rows = services.list_backups()
    for row in rows:
        row['size_text'] = services.human_size(row['size'])
    return render(request, 'backups/backup_home.html', {
        'backups': rows, 'confirm_word': CONFIRM_WORD, 'folder': services.backup_dir()})


@admin_only
@require_POST
def backup_create(request):
    path = services.create_backup('backup')
    record('backup created', 'Backup', path.name)
    messages.success(request, f'Backup saved: {path.name}. Download a copy and keep it somewhere safe.')
    return redirect('backup_home')


@admin_only
def backup_download(request, name):
    try:
        path = services.backup_path(name)
    except services.BackupError as error:
        messages.error(request, str(error))
        return redirect('backup_home')
    record('backup downloaded', 'Backup', name)
    return FileResponse(open(path, 'rb'), as_attachment=True, filename=name, content_type='application/json')


def _confirmed(request):
    return request.POST.get('confirm', '').strip() == CONFIRM_WORD


def _finish_restore(request, path, label):
    try:
        count, safety = services.restore_backup(path)
    except services.BackupError as error:
        record('restore failed', 'Backup', label, str(error)[:150])
        messages.error(request, str(error))
        return redirect('backup_home')
    record('restored', 'Backup', label, f'{count} records; safety copy {safety}')
    logout(request)         # every session was replaced, so everyone signs in again
    messages.success(request, f'Restore complete: {count} records put back. A copy of the data from just before '
                              f'the restore was saved as {safety}. Please sign in again.')
    return redirect('login')


@admin_only
@require_POST
def backup_restore(request, name):
    if not _confirmed(request):
        messages.error(request, f'Nothing was restored. Type {CONFIRM_WORD} in capital letters to confirm.')
        return redirect('backup_home')
    try:
        path = services.backup_path(name)
    except services.BackupError as error:
        messages.error(request, str(error))
        return redirect('backup_home')
    return _finish_restore(request, path, name)


@admin_only
@require_POST
def backup_upload_restore(request):
    """Restore from a backup file the Administrator uploads, e.g. one moved over from another computer."""
    if not _confirmed(request):
        messages.error(request, f'Nothing was restored. Type {CONFIRM_WORD} in capital letters to confirm.')
        return redirect('backup_home')
    upload = request.FILES.get('file')
    if upload is None:
        messages.error(request, 'Choose a backup file first.')
        return redirect('backup_home')
    if upload.size > services.MAX_UPLOAD:
        messages.error(request, 'That file is too large to be a backup.')
        return redirect('backup_home')
    stamp = timezone.localtime().strftime('%Y%m%d-%H%M%S')
    path = services.backup_dir() / f'uploaded-{stamp}.json'
    counter = 1
    while path.exists():
        path = services.backup_dir() / f'uploaded-{stamp}-{counter}.json'
        counter += 1
    with open(path, 'wb') as out:
        for chunk in upload.chunks():
            out.write(chunk)
    try:
        services.check_backup_file(path)
    except services.BackupError as error:
        path.unlink(missing_ok=True)
        messages.error(request, str(error))
        return redirect('backup_home')
    return _finish_restore(request, path, path.name)
