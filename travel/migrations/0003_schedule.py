from django.core.validators import MinValueValidator
from django.db import migrations, models

from travel.schedule_seed import seed_departures


def populate(apps, schema_editor):
    db = schema_editor.connection.alias
    dates = apps.get_model('travel', 'TourDate').objects.using(db)
    bookings = apps.get_model('travel', 'Booking').objects.using(db)
    for tour in apps.get_model('travel', 'Tour').objects.using(db).select_related('category'):
        seed_departures(tour, dates)
    for row in bookings.order_by().values('tour_id', 'departure').annotate(n=models.Sum('travelers')):
        trip, _ = dates.get_or_create(
            tour_id=row['tour_id'], departure_date=row['departure'],
            defaults={'capacity': row['n'], 'is_active': False},
        )
        if trip.capacity < row['n']:
            dates.filter(pk=trip.pk).update(capacity=row['n'])
        bookings.filter(tour_id=row['tour_id'], departure=row['departure']).update(trip_id=trip.pk)


def restore(apps, schema_editor):
    db = schema_editor.connection.alias
    bookings = apps.get_model('travel', 'Booking').objects.using(db)
    for trip in apps.get_model('travel', 'TourDate').objects.using(db):
        bookings.filter(trip_id=trip.pk).update(tour_id=trip.tour_id, departure=trip.departure_date)


class Migration(migrations.Migration):
    dependencies = [('travel', '0002_category')]
    operations = [
        migrations.CreateModel(
            name='TourDate',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True,
                                           serialize=False, verbose_name='ID')),
                ('departure_date', models.DateField('Дата выезда')),
                ('capacity', models.PositiveSmallIntegerField('Мест', validators=[MinValueValidator(1)])),
                ('is_active', models.BooleanField('Открыт', default=True)),
                ('tour', models.ForeignKey('travel.Tour', on_delete=models.CASCADE, related_name='departures')),
            ],
            options={
                'ordering': ['departure_date'], 'verbose_name': 'Выезд', 'verbose_name_plural': 'Выезды',
                'constraints': [
                    models.UniqueConstraint(fields=['tour', 'departure_date'], name='unique_departure'),
                    models.CheckConstraint(condition=models.Q(capacity__gt=0), name='positive_capacity'),
                ],
            },
        ),
        migrations.AddField('booking', 'trip', models.ForeignKey(
            'travel.TourDate', on_delete=models.PROTECT, null=True, related_name='bookings')),
        migrations.AlterField('booking', 'tour', models.ForeignKey(
            'travel.Tour', on_delete=models.PROTECT, null=True)),
        migrations.AlterField('booking', 'departure', models.DateField(null=True)),
        migrations.RunPython(populate, restore),
        migrations.RemoveField('booking', 'tour'),
        migrations.RemoveField('booking', 'departure'),
        migrations.AlterField('booking', 'trip', models.ForeignKey(
            'travel.TourDate', on_delete=models.PROTECT, related_name='bookings', verbose_name='Выезд')),
    ]
