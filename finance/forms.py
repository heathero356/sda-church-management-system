import re

from django import forms
from django.utils import timezone

from members.models import Member

from .models import Category, Contribution, MpesaPayment, Remittance


def _style(form):
    for field in form.fields.values():
        css = 'form-select' if isinstance(field.widget, forms.Select) else 'form-control'
        field.widget.attrs['class'] = css


class MemberChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, member):
        return f'{member.member_number} - {member.full_name}'


def _possible_givers():
    return Member.objects.exclude(status__in=[Member.Status.TRANSFERRED, Member.Status.DECEASED])


class ContributionForm(forms.ModelForm):
    member = MemberChoiceField(queryset=Member.objects.none())

    class Meta:
        model = Contribution
        fields = ['member', 'category', 'amount', 'date_given', 'notes']
        widgets = {
            'date_given': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'amount': forms.NumberInput(attrs={'step': '0.01', 'min': '0.01'}),
        }
        labels = {'amount': 'Amount (KES)', 'date_given': 'Date given', 'notes': 'Notes (optional)'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['member'].queryset = _possible_givers()
        self.fields['category'].queryset = Category.objects.filter(is_active=True)
        _style(self)

    def clean_date_given(self):
        date = self.cleaned_data['date_given']
        if date > timezone.localdate():
            raise forms.ValidationError('The date cannot be in the future.')
        return date


class VoidForm(forms.Form):
    reason = forms.CharField(max_length=200, label='Reason for voiding',
                             widget=forms.Textarea(attrs={'rows': 2, 'class': 'form-control'}))


class MpesaPaymentForm(forms.Form):
    """Enter one M-Pesa payment by hand, e.g. copied from the paybill message or statement."""

    transaction_code = forms.CharField(max_length=15, label='M-Pesa transaction code',
                                       help_text='e.g. SJK4A1B2C3')
    phone = forms.CharField(max_length=20, required=False, label='Sender phone number')
    payer_name = forms.CharField(max_length=100, required=False, label='Sender name (optional)')
    amount = forms.DecimalField(max_digits=10, decimal_places=2, min_value=0.01, label='Amount (KES)')
    paid_at = forms.DateTimeField(
        label='Date and time paid',
        widget=forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
        input_formats=['%Y-%m-%dT%H:%M'])
    account_reference = forms.CharField(max_length=40, required=False, label='Account reference (giving code)',
                                        help_text='e.g. TITHE. Leave blank if the sender gave none.')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self)

    def clean_transaction_code(self):
        code = self.cleaned_data['transaction_code'].strip().upper()
        if not re.fullmatch(r'[A-Z0-9]{8,15}', code):
            raise forms.ValidationError('Use the letters and numbers of the M-Pesa code, 8 to 15 characters.')
        if MpesaPayment.objects.filter(transaction_code=code).exists():
            raise forms.ValidationError('This payment has already been recorded.')
        return code

    def clean_paid_at(self):
        paid_at = self.cleaned_data['paid_at']
        if paid_at > timezone.now():
            raise forms.ValidationError('The date and time cannot be in the future.')
        return paid_at


class MatchForm(forms.Form):
    member = MemberChoiceField(queryset=Member.objects.none())
    category = forms.ModelChoiceField(queryset=Category.objects.none())

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['member'].queryset = _possible_givers()
        self.fields['category'].queryset = Category.objects.filter(is_active=True)
        _style(self)


class RemittanceForm(forms.ModelForm):
    class Meta:
        model = Remittance
        fields = ['category', 'amount', 'date_sent', 'sent_to', 'reference', 'notes']
        widgets = {
            'date_sent': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'amount': forms.NumberInput(attrs={'step': '0.01', 'min': '0.01'}),
        }
        labels = {'amount': 'Amount (KES)', 'date_sent': 'Date sent', 'sent_to': 'Sent to',
                  'reference': 'Reference (optional)', 'notes': 'Notes (optional)'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['category'].queryset = Category.objects.filter(is_active=True)
        _style(self)

    def clean_date_sent(self):
        date = self.cleaned_data['date_sent']
        if date > timezone.localdate():
            raise forms.ValidationError('The date cannot be in the future.')
        return date
