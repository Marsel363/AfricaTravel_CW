from secrets import token_urlsafe

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import Booking, Tour, TourDate


def can_manage(user):
    return user.is_staff and user.has_perms(('travel.change_tourdate', 'travel.change_booking'))


def management_context(request):
    if not can_manage(request.user):
        return None
    tours = list(Tour.objects.order_by('title'))
    selected = next((t for t in tours if str(t.pk) == request.GET.get('tour')), None)
    if not selected and tours:
        selected = tours[0]
    active = Q(bookings__status='new')
    trips = TourDate.objects.filter(tour=selected, departure_date__gte=timezone.localdate()).annotate(
        reserved=Sum('bookings__travelers', filter=active, default=0),
        active_count=Count('bookings', filter=active),
    ).order_by('departure_date')
    return {'tours': tours, 'selected': selected, 'trips': trips}


class Selection(forms.Form):
    tour = forms.ModelChoiceField(Tour.objects.all())
    trips = forms.ModelMultipleChoiceField(TourDate.objects.all())
    action = forms.ChoiceField(choices=[('close', 'Закрыть'), ('open', 'Открыть')])
    reason = forms.CharField(max_length=400, required=False)


@login_required
@require_POST
@transaction.atomic
def manage(request):
    if not can_manage(request.user):
        raise PermissionDenied
    back = reverse('account')

    def reject(message):
        messages.error(request, message)
        return redirect(back + '#departures')

    pending = request.session.pop('departure_preview', None)
    confirming = 'token' in request.POST
    if confirming:
        if not pending or pending['token'] != request.POST['token'] or pending['user'] != request.user.pk:
            return reject('Подтверждение устарело. Выберите даты ещё раз.')
        data = pending['data']
    else:
        data = request.POST
    form = Selection(data)
    if not form.is_valid():
        return reject('Проверьте выбор тура и дат. Причина должна содержать до 400 символов.')
    selection = form.cleaned_data
    tour = selection['tour']
    back += f'?tour={tour.pk}'
    closing = selection['action'] == 'close'
    reason = selection['reason'] if closing else ''
    if closing and not reason:
        return reject('Укажите причину отмены для туристов.')
    trips = list(selection['trips'].select_related('tour').order_by('departure_date'))
    if any(t.tour_id != tour.pk or t.departure_date < timezone.localdate()
           or t.is_active != closing for t in trips):
        return reject('Выберите только открытые даты для закрытия или только закрытые для открытия.')

    ids = [t.pk for t in trips]
    bookings = Booking.objects.filter(trip_id__in=ids, status='new')
    rows = list(bookings.order_by('pk').values_list('pk', 'trip_id', 'travelers'))
    snapshot = {'periods': [t.period for t in trips], 'bookings': [list(row) for row in rows],
                'title': tour.title}
    if not confirming:
        token = token_urlsafe()
        request.session['departure_preview'] = {
            'user': request.user.pk, 'token': token, 'snapshot': snapshot,
            'data': {'tour': tour.pk, 'trips': ids, 'action': selection['action'], 'reason': reason},
        }
        return render(request, 'travel/confirm_departures.html', {
            'tour': tour, 'trips': trips, 'closing': closing, 'reason': reason,
            'count': len(rows), 'people': sum(row[2] for row in rows), 'token': token,
        })
    if pending['snapshot'] != snapshot:
        return reject('Расписание или заявки изменились. Проверьте даты ещё раз.')
    if closing:
        bookings.update(status='cancelled', cancellation_reason=reason)
        messages.success(request, f'Закрыто выездов: {len(ids)}. Отменено заявок: {len(rows)}.')
    else:
        messages.success(request, f'Открыто выездов: {len(ids)}.')
    TourDate.objects.filter(pk__in=ids).update(is_active=not closing, closure_reason=reason)
    return redirect(back + '#departures')
