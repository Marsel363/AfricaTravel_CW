from django import forms
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .models import Booking, Favorite, Profile
from .departures import management_context
from .office import sections


class ProfileForm(forms.Form):
    first_name = forms.CharField(label='Имя', min_length=2, max_length=80)
    email = forms.EmailField(label='Электронная почта', max_length=150)
    avatar = forms.TypedChoiceField(label='Аватар', coerce=int, initial=1,
                                    choices=Profile._meta.get_field('avatar').choices,
                                    widget=forms.RadioSelect)

    def __init__(self, *args, user=None, **kwargs):
        self.user = user or User()
        super().__init__(*args, **kwargs)
        if self.user.is_superuser:
            self.fields.pop('avatar')

    def clean_email(self):
        email = User.normalize_username(self.cleaned_data['email']).lower()
        others = User.objects.exclude(pk=self.user.pk)
        if others.filter(Q(username__iexact=email) | Q(email__iexact=email)).exists():
            raise forms.ValidationError('Эта почта уже используется.')
        return email

    def save(self):
        user = self.user
        if not user.pk or user.username == user.email:
            user.username = self.cleaned_data['email']
        user.email = self.cleaned_data['email']
        user.first_name = self.cleaned_data['first_name']
        user.save()
        if 'avatar' in self.cleaned_data:
            Profile.objects.update_or_create(user=user, defaults={'avatar': self.cleaned_data['avatar']})
        return user


class RegisterForm(ProfileForm):
    password1 = forms.CharField(label='Пароль', strip=False, widget=forms.PasswordInput,
                                help_text='От 8 символов. Используйте буквы и цифры.')
    password2 = forms.CharField(label='Повторите пароль', strip=False, widget=forms.PasswordInput)

    def clean(self):
        data = super().clean()
        password = data.get('password1')
        if password and data.get('password2'):
            if password != data['password2']:
                self.add_error('password2', 'Пароли не совпадают.')
            else:
                candidate = User(first_name=data.get('first_name', ''), email=data.get('email', ''))
                try:
                    validate_password(password, candidate)
                except ValidationError as error:
                    self.add_error('password1', error)
        return data

    def save(self):
        self.user.set_password(self.cleaned_data['password1'])
        return super().save()


class LoginForm(forms.Form):
    email = forms.CharField(label='Электронная почта или логин администратора', max_length=150,
                            widget=forms.TextInput(attrs={'autocomplete': 'username'}))
    password = forms.CharField(label='Пароль', strip=False, widget=forms.PasswordInput)


def destination(request):
    target = request.GET.get('next', '')
    if target.startswith('/') and url_has_allowed_host_and_scheme(target, set()):
        return target
    return ''


def finish_login(request, user):
    key = request.session.session_key
    if key:
        guest = Favorite.objects.filter(owner=key, user=None)
        for tour_id in list(guest.values_list('tour_id', flat=True)):
            Favorite.objects.get_or_create(user=user, tour_id=tour_id)
        guest.delete()
        Booking.objects.filter(owner=key, user=None).update(user=user, owner=None)
    login(request, user)
    return redirect(destination(request) or 'account')


def form_page(request, form, title, action):
    for field in form.fields.values():
        if not isinstance(field.widget, forms.RadioSelect):
            field.widget.attrs['class'] = 'form-control'
    return render(request, 'travel/account_form.html', {
        'form': form, 'title': title, 'action': action, 'next': destination(request),
    })


@transaction.atomic
def register(request):
    if request.user.is_authenticated:
        return redirect('account')
    form = RegisterForm(request.POST if request.method == 'POST' else None)
    if form.is_valid():
        return finish_login(request, form.save())
    return form_page(request, form, 'Регистрация', 'Создать аккаунт')


def sign_in(request):
    if request.user.is_authenticated:
        return redirect('account')
    form = LoginForm(request.POST if request.method == 'POST' else None)
    if form.is_valid():
        identifier = User.normalize_username(form.cleaned_data['email'])
        username = identifier.lower() if '@' in identifier else identifier
        user = authenticate(request, username=username, password=form.cleaned_data['password'])
        if user and (user.is_staff or user.email.lower() == username):
            with transaction.atomic():
                return finish_login(request, user)
        form.add_error(None, 'Проверьте логин и пароль.')
    return form_page(request, form, 'Вход', 'Войти')


@require_POST
def sign_out(request):
    logout(request)
    return redirect('home')


@login_required
def dashboard(request):
    active = Booking.objects.filter(user=request.user, status='new')
    upcoming = active.filter(trip__departure_date__gte=timezone.localdate())
    return render(request, 'travel/account.html', {
        'tabs': sections(request.user),
        'management': management_context(request),
        'notices': Booking.objects.filter(user=request.user, status='cancelled',
            trip__departure_date__gte=timezone.localdate()).exclude(cancellation_reason='').select_related('trip__tour'),
        'active_count': active.count(),
        'upcoming': upcoming.select_related('trip__tour').order_by('trip__departure_date').first(),
    })


@login_required
@transaction.atomic
def edit_profile(request):
    user = request.user
    form = ProfileForm(request.POST if request.method == 'POST' else None, user=user, initial={
        'first_name': user.first_name, 'email': user.email,
        'avatar': getattr(getattr(user, 'profile', None), 'avatar', 1),
    })
    if form.is_valid():
        form.save()
        return redirect('account')
    return form_page(request, form, 'Редактирование профиля', 'Сохранить')


@login_required
def password(request):
    form = PasswordChangeForm(request.user, request.POST if request.method == 'POST' else None)
    if form.is_valid():
        update_session_auth_hash(request, form.save())
        return redirect('account')
    return form_page(request, form, 'Смена пароля', 'Изменить пароль')
