from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db.models import Q


class Country(models.Model):
    name = models.CharField('Название', max_length=80, unique=True)
    slug = models.SlugField(unique=True)
    description = models.TextField('Описание')

    class Meta:
        verbose_name = 'Страна'
        verbose_name_plural = 'Страны'

    def __str__(self):
        return self.name


class Category(models.Model):
    name = models.CharField('Название', max_length=80, unique=True)
    slug = models.SlugField('Код', max_length=20, unique=True, allow_unicode=True)

    class Meta:
        verbose_name = 'Категория'
        verbose_name_plural = 'Категории'
        ordering = ['id']

    def __str__(self):
        return self.name


class Tour(models.Model):
    country = models.ForeignKey(Country, on_delete=models.PROTECT, related_name='tours')
    title = models.CharField('Название', max_length=160)
    category = models.ForeignKey(
        Category, verbose_name='Тип', on_delete=models.PROTECT, related_name='tours'
    )
    description = models.TextField('Программа')
    duration = models.PositiveSmallIntegerField('Дней', validators=[MinValueValidator(1)])
    price = models.PositiveIntegerField('Цена за человека', validators=[MinValueValidator(1)])
    image = models.CharField('Изображение в static', max_length=200)
    included = models.TextField('Включено в стоимость')
    source_url = models.URLField('Источник о направлении')

    class Meta:
        verbose_name = 'Тур'
        verbose_name_plural = 'Туры'
        constraints = [
            models.CheckConstraint(condition=Q(price__gt=0), name='tour_positive_price'),
            models.CheckConstraint(condition=Q(duration__gt=0), name='tour_positive_duration')
        ]

    def __str__(self):
        return self.title


class Profile(models.Model):
    user = models.OneToOneField('auth.User', on_delete=models.CASCADE)
    avatar = models.PositiveSmallIntegerField(default=1, choices=[
        (1, 'Лев'), (2, 'Слон'), (3, 'Жираф'), (4, 'Носорог'), (5, 'Леопард'),
    ])


class Favorite(models.Model):
    owner = models.CharField(max_length=32, db_index=True, null=True, blank=True)
    user = models.ForeignKey('auth.User', on_delete=models.PROTECT, null=True, blank=True)
    tour = models.ForeignKey(Tour, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['owner', 'tour'], name='unique_favorite'),
            models.UniqueConstraint(fields=['user', 'tour'], name='unique_user_favorite'),
        ]


class TourDate(models.Model):
    tour = models.ForeignKey(Tour, on_delete=models.CASCADE, related_name='departures')
    departure_date = models.DateField('Дата выезда')
    capacity = models.PositiveSmallIntegerField('Мест', validators=[MinValueValidator(1)])
    is_active = models.BooleanField('Открыт', default=True)
    closure_reason = models.CharField('Причина закрытия', max_length=400, blank=True, editable=False)

    class Meta:
        ordering = ['departure_date']
        verbose_name = 'Выезд'
        verbose_name_plural = 'Выезды'
        constraints = [
            models.UniqueConstraint(fields=['tour', 'departure_date'], name='unique_departure'),
            models.CheckConstraint(condition=Q(capacity__gt=0), name='positive_capacity'),
        ]

    def __str__(self):
        return f'{self.tour.title} · {self.departure_date:%d.%m.%Y}'

    @classmethod
    def upcoming(cls):
        return cls.objects.filter(is_active=True, departure_date__gte=timezone.localdate()).annotate(
            reserved=models.Sum('bookings__travelers', filter=Q(bookings__status='new'), default=0)
        )

    @property
    def occupied(self):
        if hasattr(self, 'reserved'):
            return self.reserved
        return self.bookings.filter(status='new').aggregate(n=models.Sum('travelers', default=0))['n']

    @property
    def available(self):
        return self.capacity - self.occupied

    @property
    def end_date(self):
        return self.departure_date + timedelta(days=self.tour.duration - 1)

    @property
    def period(self):
        return f'{self.departure_date:%d.%m.%Y} – {self.end_date:%d.%m.%Y}'

    def clean(self):
        if self.pk and self.bookings.exists():
            if self.capacity is not None and self.capacity < self.occupied:
                raise ValidationError({'capacity': 'Уже занято больше мест.'})
            if not TourDate.objects.filter(pk=self.pk, departure_date=self.departure_date).exists():
                raise ValidationError({'departure_date': 'У выезда уже есть заявки.'})


class Booking(models.Model):
    owner = models.CharField(max_length=32, db_index=True, null=True, blank=True)
    user = models.ForeignKey('auth.User', on_delete=models.PROTECT, null=True, blank=True)
    cancellation_reason = models.CharField('Причина отмены организатором', max_length=400, blank=True, editable=False)
    trip = models.ForeignKey(TourDate, on_delete=models.PROTECT, related_name='bookings', verbose_name='Выезд')
    name = models.CharField('Имя', max_length=80)
    email = models.EmailField('Email')
    travelers = models.PositiveSmallIntegerField(
        'Туристов', validators=[MinValueValidator(1), MaxValueValidator(10)])
    end_date = models.DateField('Дата окончания', editable=False)
    total = models.PositiveIntegerField('Стоимость')
    status = models.CharField(
        'Статус',
        max_length=20,
        default='new',
        choices=[
            ('new', 'Новая'),
            ('cancelled', 'Отменена'),
        ],
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if self._state.adding:
            self.end_date = self.trip.end_date
        super().save(*args, **kwargs)

    @property
    def period(self):
        return f'{self.trip.departure_date:%d.%m.%Y} – {self.end_date:%d.%m.%Y}'

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Заявка'
        verbose_name_plural = 'Заявки'
        constraints = [
            models.CheckConstraint(condition=Q(
                travelers__gte=1, travelers__lte=10), name='booking_travelers_range'),
            models.CheckConstraint(condition=Q(total__gt=0), name='booking_positive_total')
        ]
