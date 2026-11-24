"""One place that answers "what is the church called, when are services, how do we reach it?".

The Administrator's saved details win. Before anything is saved (or before the database has the table)
the values in churchms/church_details.py are used, so the site always has something to show.
"""
from django.conf import settings
from django.db.utils import OperationalError, ProgrammingError

DEFAULT_NAME = 'Seventh-day Adventist Church'


def parse_service_times(text):
    rows = []
    for line in (text or '').splitlines():
        if '|' in line:
            name, _, when = line.partition('|')
            if name.strip() and when.strip():
                rows.append((name.strip(), when.strip()))
    return rows


def format_service_times(rows):
    return '\n'.join(f'{name} | {when}' for name, when in rows)


def saved_profile():
    from .models import ChurchProfile
    try:
        return ChurchProfile.objects.filter(pk=1).first()
    except (OperationalError, ProgrammingError):
        return None


def church_info():
    profile = saved_profile()
    if profile is not None:
        contact = {'address': profile.address, 'phone': profile.phone, 'email': profile.email}
        return {'name': profile.name, 'service_times': parse_service_times(profile.service_times),
                'contact': {k: v for k, v in contact.items() if v}}
    contact = getattr(settings, 'CHURCH_CONTACT', {})
    return {'name': getattr(settings, 'CHURCH_NAME', DEFAULT_NAME),
            'service_times': list(getattr(settings, 'CHURCH_SERVICE_TIMES', [])),
            'contact': {k: v for k, v in contact.items() if v}}


def church_name():
    return church_info()['name']
