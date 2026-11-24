from django import forms

from .church import parse_service_times
from .models import ChurchProfile


class ChurchProfileForm(forms.ModelForm):
    class Meta:
        model = ChurchProfile
        fields = ['name', 'address', 'phone', 'email', 'service_times']
        widgets = {'service_times': forms.Textarea(attrs={'rows': 5})}
        labels = {'name': 'Church name', 'email': 'Church email', 'service_times': 'Service times'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-control'

    def clean_service_times(self):
        text = self.cleaned_data['service_times']
        bad = [line for line in text.splitlines() if line.strip() and '|' not in line]
        if bad:
            raise forms.ValidationError(f'Put a | between the name and the time on this line: "{bad[0]}"')
        parse_service_times(text)
        return text
