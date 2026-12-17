"""Начальное расписание для миграции 0003 и загрузки демонстрационных туров."""
from datetime import timedelta

from django.utils import timezone


def seed_departures(tour, dates):
    capacity = {'safari': 12, 'beach': 20, 'culture': 16}.get(tour.category.slug, 12)
    start = timezone.localdate() + timedelta(days=7 + tour.pk % 6)
    for index in range(6):
        dates.get_or_create(
            tour=tour, departure_date=start + timedelta(days=14 * index),
            defaults={'capacity': capacity},
        )
