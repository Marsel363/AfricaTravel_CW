from django import forms
from .models import Booking, Tour


class BookingForm(forms.ModelForm):
    tour = forms.ModelChoiceField(queryset=Tour.objects.all())
    departure = forms.DateField(input_formats=['%Y-%m-%d'])
    consent = forms.BooleanField(required=True)

    class Meta:
        model = Booking
        fields = ['tour', 'name', 'email', 'departure', 'travelers']

    def clean_name(self):
        value = self.cleaned_data['name'].strip()
        if len(value) < 2:
            raise forms.ValidationError('Укажите имя не короче двух символов.')
        return value
