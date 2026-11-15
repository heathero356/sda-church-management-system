"""Import existing member lists from a spreadsheet (FR-C03).

Each row is checked with the same rules as the registration form, so phone numbers are
validated and duplicates are skipped. Good rows are saved; bad rows are reported.
"""
import csv
import datetime
import io
import re

from django.db import transaction

from .forms import MemberForm

MAX_ROWS = 1000

HEADER_ALIASES = {
    'firstname': 'first_name', 'first': 'first_name', 'given_name': 'first_name',
    'lastname': 'last_name', 'last': 'last_name', 'surname': 'last_name', 'family_name': 'last_name',
    'sex': 'gender',
    'dob': 'date_of_birth', 'birth_date': 'date_of_birth', 'date_of_birth': 'date_of_birth',
    'marital': 'marital_status',
    'mobile': 'phone', 'phone_number': 'phone', 'telephone': 'phone', 'tel': 'phone',
    'address': 'residence', 'location': 'residence', 'area': 'residence',
    'date_joined': 'joined_date', 'joined': 'joined_date',
    'baptism': 'baptism_date', 'date_of_baptism': 'baptism_date', 'baptised': 'baptism_date',
}
FIELDS = ['first_name', 'last_name', 'gender', 'date_of_birth', 'marital_status', 'phone',
          'email', 'residence', 'joined_date', 'baptism_date']

TEMPLATE_HEADER = FIELDS
TEMPLATE_EXAMPLE = ['Grace', 'Mwangi', 'F', '1985-03-14', 'married', '0712345678',
                    'grace@example.com', 'Kasarani', '2015-06-20', '2014-12-06']

DATE_FORMATS = ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%d.%m.%Y', '%d/%m/%y')


class ImportFileError(Exception):
    """The file itself could not be read."""


def _normalise_header(text):
    key = re.sub(r'[\s\-]+', '_', str(text or '').strip().lower())
    return HEADER_ALIASES.get(key, key)


def _read_csv(upload):
    text = upload.read().decode('utf-8-sig', errors='replace')
    reader = csv.reader(io.StringIO(text))
    return list(reader)


def _read_xlsx(upload):
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ImportFileError('Excel files need the openpyxl package. Run "pip install openpyxl", '
                           'or upload a .csv file instead.') from exc
    try:
        workbook = load_workbook(upload, read_only=True, data_only=True)
    except Exception as exc:
        raise ImportFileError('That file could not be read as an Excel workbook.') from exc
    return [list(row) for row in workbook.active.iter_rows(values_only=True)]


def _clean_date(value):
    if isinstance(value, datetime.datetime):
        return value.date().isoformat()
    if isinstance(value, datetime.date):
        return value.isoformat()
    text = str(value or '').strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return text  # let the form report it


def _clean_phone(value):
    if isinstance(value, (int, float)):
        value = str(int(value))
    text = re.sub(r'[\s\-()]', '', str(value or '').strip())
    if text.isdigit() and len(text) == 9:      # Excel drops the leading zero
        text = '0' + text
    return text


def _clean_row(raw):
    data = {key: ('' if value is None else value) for key, value in raw.items()}
    for key in ('date_of_birth', 'joined_date', 'baptism_date'):
        if key in data:
            data[key] = _clean_date(data[key])
    if 'phone' in data:
        data['phone'] = _clean_phone(data['phone'])

    gender = str(data.get('gender', '')).strip().lower()
    data['gender'] = {'m': 'M', 'male': 'M', 'man': 'M', 'f': 'F', 'female': 'F', 'woman': 'F'}.get(gender, gender)

    marital = str(data.get('marital_status', '')).strip().lower()
    data['marital_status'] = marital or 'single'

    if not str(data.get('joined_date', '')).strip():
        data['joined_date'] = datetime.date.today().isoformat()

    return {k: (v.strip() if isinstance(v, str) else v) for k, v in data.items()}


def _error_text(form):
    parts = []
    for field, errors in form.errors.items():
        label = '' if field == '__all__' else f'{field.replace("_", " ")}: '
        parts.extend(f'{label}{e}' for e in errors)
    return '; '.join(parts)


def import_members(upload):
    """Return {'created': int, 'skipped': [(row_number, name, reason), ...]}."""
    rows = _read_xlsx(upload) if upload.name.lower().endswith('.xlsx') else _read_csv(upload)
    rows = [r for r in rows if any(cell not in (None, '') for cell in r)]
    if not rows:
        raise ImportFileError('The file is empty.')

    headers = [_normalise_header(h) for h in rows[0]]
    missing = [f for f in ('first_name', 'last_name', 'gender', 'phone') if f not in headers]
    if missing:
        raise ImportFileError('Missing required column(s): ' + ', '.join(m.replace('_', ' ') for m in missing)
                           + '. Download the template to see the expected columns.')
    if len(rows) - 1 > MAX_ROWS:
        raise ImportFileError(f'Too many rows (maximum {MAX_ROWS} per file).')

    created = 0
    skipped = []
    with transaction.atomic():
        for offset, row in enumerate(rows[1:], start=2):   # row 1 is the header
            raw = {h: v for h, v in zip(headers, row) if h in FIELDS}
            data = _clean_row(raw)
            form = MemberForm(data)
            if form.is_valid():
                form.save()
                created += 1
            else:
                name = f"{data.get('first_name', '')} {data.get('last_name', '')}".strip() or '(no name)'
                skipped.append((offset, name, _error_text(form)))
    return {'created': created, 'skipped': skipped}
