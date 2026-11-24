from django import forms
from django.utils import timezone

from .models import Announcement, Event


def _style(form):
    for field in form.fields.values():
        widget = field.widget
        if isinstance(widget, forms.CheckboxInput):
            widget.attrs['class'] = 'form-check-input'
        elif isinstance(widget, forms.Select):
            widget.attrs['class'] = 'form-select'
        else:
            widget.attrs['class'] = 'form-control'


class AnnouncementForm(forms.ModelForm):
    class Meta:
        model = Announcement
        fields = ['title', 'body', 'department', 'expires_on']
        widgets = {
            'body': forms.Textarea(attrs={'rows': 6}),
            'expires_on': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
        }
        labels = {'body': 'Message', 'department': 'Send to', 'expires_on': 'Hide after (optional)'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['department'].empty_label = 'Whole church'
        _style(self)


class EventForm(forms.ModelForm):
    starts_at = forms.DateTimeField(
        label='Date and time',
        widget=forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
        input_formats=['%Y-%m-%dT%H:%M'])

    class Meta:
        model = Event
        fields = ['title', 'description', 'location', 'starts_at', 'department',
                  'needs_registration', 'capacity', 'is_public']
        widgets = {'description': forms.Textarea(attrs={'rows': 4}),
                   'capacity': forms.NumberInput(attrs={'min': 1})}
        labels = {'department': 'For', 'needs_registration': 'Members register on the site',
                  'is_public': 'Show on the public homepage'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['department'].empty_label = 'Whole church'
        _style(self)

    def clean_starts_at(self):
        starts_at = self.cleaned_data['starts_at']
        if not self.instance.pk and starts_at < timezone.now():
            raise forms.ValidationError('A new event must be in the future.')
        return starts_at

    def clean_capacity(self):
        capacity = self.cleaned_data.get('capacity')
        if capacity is not None and capacity < 1:
            raise forms.ValidationError('Capacity must be at least 1.')
        if capacity is not None and self.instance.pk and capacity < self.instance.registered_count:
            raise forms.ValidationError(
                f'{self.instance.registered_count} people have already registered. Capacity cannot be lower.')
        return capacity


class SendForm(forms.Form):
    """Which channels to use when publishing an announcement or sending a reminder."""
    send_email = forms.BooleanField(required=False, label='Also send by email')
    send_sms = forms.BooleanField(required=False, label='Also send by SMS')
    note = forms.CharField(required=False, max_length=120, label='Extra note (optional)')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self)

    @property
    def channels(self):
        chosen = []
        if self.cleaned_data.get('send_email'):
            chosen.append('email')
        if self.cleaned_data.get('send_sms'):
            chosen.append('sms')
        return chosen
