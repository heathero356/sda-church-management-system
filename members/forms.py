import re

from django import forms
from django.db.models import Q

from accounts.models import User

from .models import Member, Transfer

PHONE_PATTERN = re.compile(r'^\+?\d{9,15}$')


def _style(form):
    """Give every field its Bootstrap class."""
    for field in form.fields.values():
        if isinstance(field.widget, forms.CheckboxSelectMultiple):
            field.widget.attrs['class'] = 'form-check-input'
        elif isinstance(field.widget, forms.Select):
            field.widget.attrs['class'] = 'form-select'
        else:
            field.widget.attrs['class'] = 'form-control'


class MemberForm(forms.ModelForm):
    login_account = forms.ModelChoiceField(
        queryset=User.objects.none(), required=False, label='Login account',
        help_text='Link a Member login (created by the Administrator) so this person can see their own giving.')
    transferred_from = forms.CharField(
        required=False, max_length=150, label='Transferred from (previous church)',
        help_text='Only if this person is transferring in from another church.')

    class Meta:
        model = Member
        fields = ['first_name', 'last_name', 'gender', 'date_of_birth', 'marital_status',
                  'phone', 'email', 'residence', 'joined_date', 'baptism_date', 'departments']
        widgets = {
            'date_of_birth': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'joined_date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'baptism_date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'departments': forms.CheckboxSelectMultiple,
        }
        labels = {'joined_date': 'Date joined church', 'baptism_date': 'Baptism date',
                  'date_of_birth': 'Date of birth', 'departments': 'Ministries / departments'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            # Transfer-in is recorded only when a member is first registered
            del self.fields['transferred_from']
        else:
            self.order_fields(['first_name', 'last_name', 'gender', 'date_of_birth', 'marital_status',
                               'phone', 'email', 'residence', 'joined_date', 'baptism_date',
                               'transferred_from', 'login_account', 'departments'])
        # Only Member-role logins that are not already linked to someone else
        free = Q(role=User.Role.MEMBER) & (Q(member_profile__isnull=True) | Q(member_profile=self.instance))
        if not self.instance.pk:
            free = Q(role=User.Role.MEMBER, member_profile__isnull=True)
        self.fields['login_account'].queryset = User.objects.filter(free).order_by('username')
        self.fields['login_account'].label_from_instance = lambda u: f'{u.username} ({u.get_full_name() or "no name"})'
        if self.instance.pk:
            self.fields['login_account'].initial = self.instance.user_id
        _style(self)
        self.fields['phone'].help_text = 'e.g. 0712345678 or +254712345678'

    def clean_phone(self):
        phone = re.sub(r'[\s\-()]', '', self.cleaned_data['phone'])
        if not PHONE_PATTERN.match(phone):
            raise forms.ValidationError('Enter a valid phone number, e.g. 0712345678.')
        return phone

    def save(self, commit=True):
        member = super().save(commit=False)
        member.user = self.cleaned_data.get('login_account')
        if commit:
            member.save()
            self.save_m2m()
        return member

    def clean(self):
        """Duplicate check (FR-C02): same name AND (same phone OR same date of birth)."""
        cleaned = super().clean()
        first = cleaned.get('first_name')
        last = cleaned.get('last_name')
        if not (first and last):
            return cleaned

        others = Member.objects.filter(first_name__iexact=first, last_name__iexact=last)
        if self.instance.pk:
            others = others.exclude(pk=self.instance.pk)

        phone = cleaned.get('phone')
        dob = cleaned.get('date_of_birth')
        duplicate = None
        if phone:
            duplicate = others.filter(phone=phone).first()
        if duplicate is None and dob:
            duplicate = others.filter(date_of_birth=dob).first()
        if duplicate:
            raise forms.ValidationError(
                f'{duplicate.full_name} ({duplicate.member_number}) appears to be registered already.')
        return cleaned


class MyDetailsForm(forms.ModelForm):
    """What a member may change about themselves (FR-G02): contact details only."""

    class Meta:
        model = Member
        fields = ['phone', 'email', 'residence']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self)
        self.fields['phone'].help_text = 'e.g. 0712345678 or +254712345678'

    def clean_phone(self):
        phone = re.sub(r'[\s\-()]', '', self.cleaned_data['phone'])
        if not PHONE_PATTERN.match(phone):
            raise forms.ValidationError('Enter a valid phone number, e.g. 0712345678.')
        return phone


class MemberStatusForm(forms.ModelForm):
    """Change status. 'Transferred out' is not offered here: use the transfer form so a record is kept."""

    class Meta:
        model = Member
        fields = ['status']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self)
        keep_transferred = self.instance.status == Member.Status.TRANSFERRED
        self.fields['status'].choices = [
            c for c in Member.Status.choices
            if c[0] != Member.Status.TRANSFERRED or keep_transferred
        ]


class TransferOutForm(forms.ModelForm):
    class Meta:
        model = Transfer
        fields = ['church', 'transfer_date', 'reason']
        widgets = {'transfer_date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')}
        labels = {'church': 'Transferring to (church)', 'transfer_date': 'Transfer date',
                  'reason': 'Reason (optional)'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self)


class ImportForm(forms.Form):
    file = forms.FileField(label='Spreadsheet file (.csv or .xlsx)')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['file'].widget.attrs.update({'class': 'form-control', 'accept': '.csv,.xlsx'})

    def clean_file(self):
        upload = self.cleaned_data['file']
        if not upload.name.lower().endswith(('.csv', '.xlsx')):
            raise forms.ValidationError('Upload a .csv or .xlsx file.')
        if upload.size > 2 * 1024 * 1024:
            raise forms.ValidationError('File is too large (maximum 2 MB).')
        return upload
