from datetime import timedelta

from django.db import migrations, models


def fill_end_dates(apps, schema_editor):
    bookings = apps.get_model('travel', 'Booking').objects.using(schema_editor.connection.alias)
    for booking in bookings.select_related('trip__tour'):
        end = booking.trip.departure_date + timedelta(days=booking.trip.tour.duration - 1)
        bookings.filter(pk=booking.pk).update(end_date=end)


class Migration(migrations.Migration):
    dependencies = [('travel', '0003_schedule')]

    operations = [
        migrations.AddField(
            model_name='booking', name='end_date',
            field=models.DateField('Дата окончания', editable=False, null=True),
        ),
        migrations.RunPython(fill_end_dates, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='booking', name='end_date',
            field=models.DateField('Дата окончания', editable=False),
        ),
    ]
