from django import forms
from django.utils import timezone

from .models import Session


class SessionForm(forms.ModelForm):
    class Meta:
        model = Session
        fields = ['kind', 'title', 'date', 'notes']
        widgets = {'date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')}
        labels = {'kind': 'Type', 'title': 'Title (optional)', 'date': 'Date', 'notes': 'Notes (optional)'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-select' if isinstance(field.widget, forms.Select) else 'form-control'
        self.fields['title'].help_text = 'e.g. "Communion Sabbath". Leave blank to use the type.'

    def clean_date(self):
        date = self.cleaned_data['date']
        if date > timezone.localdate():
            raise forms.ValidationError('You cannot take attendance for a future date.')
        return date

    def clean(self):
        cleaned = super().clean()
        kind, date = cleaned.get('kind'), cleaned.get('date')
        if kind and date:
            same = Session.objects.filter(kind=kind, date=date, title=cleaned.get('title', ''))
            if same.exists():
                raise forms.ValidationError('A session of this type already exists for that date.')
        return cleaned
