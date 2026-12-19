import re

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_GET

from .models import Booking, Category, Country, Tour, TourDate


class TourForm(forms.ModelForm):
    image = forms.ChoiceField(label='Фотография тура')

    class Meta:
        model = Tour
        fields = ('title', 'country', 'category', 'price', 'duration', 'image',
                  'description', 'included', 'source_url')
        labels = {'country': 'Страна'}
        widgets = {'description': forms.Textarea(attrs={'rows': 4}),
                   'included': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        images = sorted(p for p in (settings.BASE_DIR / 'static/images').iterdir()
                        if p.suffix.lower() in {'.jpg', '.jpeg', '.webp', '.png'}
                        and p.stem not in {'logo', 'safari-avatars'})
        self.fields['image'].choices = [('images/' + p.name, p.name) for p in images]
        if self.instance.pk and self.instance.departures.filter(bookings__status='new').exists():
            for field in ('duration', 'country'):
                self.fields[field].disabled = True
                self.fields[field].help_text = 'Нельзя менять при активных заявках.'

    def clean_source_url(self):
        value = self.cleaned_data['source_url']
        if not value.lower().startswith(('https://', 'http://')):
            raise forms.ValidationError('Укажите ссылку HTTP или HTTPS.')
        return value


class DateForm(forms.ModelForm):
    class Meta:
        model = TourDate
        fields = ('tour', 'departure_date', 'capacity')
        labels = {'tour': 'Тур'}
        widgets = {'departure_date': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields['tour'].disabled = True
            self.fields['departure_date'].disabled = self.instance.bookings.exists()

    def clean_departure_date(self):
        value = self.cleaned_data['departure_date']
        if value < timezone.localdate():
            raise forms.ValidationError('Выберите сегодняшнюю или будущую дату.')
        return value


class CancelForm(forms.ModelForm):
    reason = forms.CharField(label='Причина отмены для туриста', max_length=400,
                                          widget=forms.Textarea(attrs={'rows': 3}))

    class Meta:
        model = Booking
        fields = ()


SECTIONS = {
    'bookings': (Booking, 'Заявки', CancelForm),
    'tours': (Tour, 'Туры', TourForm),
    'dates': (TourDate, 'Расписание', DateForm),
    'countries': (Country, 'Страны', forms.modelform_factory(
        Country, fields=('name', 'slug', 'description'), labels={'slug': 'Код латиницей'})),
    'categories': (Category, 'Категории', forms.modelform_factory(Category, fields=('name', 'slug'))),
}


def allowed(user, model, action):
    return user.is_staff and user.has_perm(f'travel.{action}_{model._meta.model_name}')


def sections(user):
    return {key: title for key, (model, title, _) in SECTIONS.items()
            if allowed(user, model, 'view') or allowed(user, model, 'change')}


@login_required
@require_GET
def listing(request, section):
    tabs = sections(request.user)
    if section not in tabs:
        raise PermissionDenied
    model, title, _ = SECTIONS[section]
    items = model.objects.all()
    query = request.GET.get('q', '').strip()[:100]
    # SQLite LIKE не различает регистр только для ASCII. Ищем буквальный текст.
    pattern = re.escape(query)
    status = request.GET.get('status', '')
    if model is Booking:
        items = items.select_related('trip__tour').order_by('-created_at')
        if status in ('new', 'cancelled'):
            items = items.filter(status=status)
        if query:
            items = items.filter(Q(name__iregex=pattern) | Q(email__iregex=pattern)
                                 | Q(trip__tour__title__iregex=pattern))
    elif model is TourDate:
        items = items.filter(departure_date__gte=timezone.localdate()).select_related('tour')
        if query:
            items = items.filter(tour__title__iregex=pattern)
    elif model is Tour:
        items = items.select_related('country', 'category').order_by('title')
        if query:
            items = items.filter(title__iregex=pattern)
    else:
        items = items.order_by('name')
        if query:
            items = items.filter(name__iregex=pattern)
    return render(request, 'travel/office.html', {
        'tabs': tabs, 'section': section, 'title': title, 'q': query, 'status': status,
        'page': Paginator(items, 15).get_page(request.GET.get('page')),
        'can_add': model is not Booking and allowed(request.user, model, 'add'),
        'can_edit': allowed(request.user, model, 'change'),
    })


@login_required
@require_http_methods(['GET', 'POST'])
@transaction.atomic
def edit(request, section, pk=None):
    tabs = sections(request.user)
    if section not in tabs:
        raise PermissionDenied
    model, title, form_class = SECTIONS[section]
    if not allowed(request.user, model, 'change' if pk is not None else 'add'):
        raise PermissionDenied
    instance = get_object_or_404(model, pk=pk) if pk is not None else None
    if model is Booking and (not instance or instance.status != 'new'):
        raise Http404
    form = form_class(request.POST if request.method == 'POST' else None, instance=instance)
    if instance and model in (Category, Country):
        form.fields['slug'].disabled = True
    for field in form.fields.values():
        field.widget.attrs['class'] = 'form-select' if isinstance(field.widget, forms.Select) else 'form-control'
    if form.is_valid():
        if model is Booking:
            instance.status = 'cancelled'
            instance.cancellation_reason = form.cleaned_data['reason']
            instance.save(update_fields=['status', 'cancellation_reason'])
            messages.success(request, 'Заявка отменена. Причина доступна в кабинете туриста.')
        else:
            obj = form.save()
            if model is Tour and pk is None:
                if 'dates' not in tabs or not allowed(request.user, TourDate, 'add'):
                    messages.success(request, 'Тур создан. Для добавления выездов обратитесь к администратору.')
                    return redirect('office', section='tours')
                messages.success(request, 'Тур создан. Добавьте дату первого выезда.')
                return redirect(f"{reverse('office_add', args=['dates'])}?tour={obj.pk}")
            messages.success(request, 'Изменения сохранены.')
        return redirect('office', section=section)
    if model is TourDate and not instance:
        form.initial['tour'] = request.GET.get('tour')
    return render(request, 'travel/office.html', {
        'tabs': tabs, 'section': section, 'title': title, 'form': form, 'item': instance,
    })
