from django.db import migrations, models


def transfer(apps, schema_editor):
    db = schema_editor.connection.alias
    tours = apps.get_model('travel', 'Tour').objects.using(db)
    categories = apps.get_model('travel', 'Category').objects.using(db)
    labels = {'safari': 'Сафари', 'beach': 'Пляж', 'culture': 'Культура'}
    for slug in tours.order_by().values_list('category', flat=True).distinct():
        labels.setdefault(slug, slug)
    for slug, name in labels.items():
        category = categories.create(slug=slug, name=name)
        tours.filter(category=slug).update(new_category_id=category.pk)


def restore(apps, schema_editor):
    db = schema_editor.connection.alias
    tours = apps.get_model('travel', 'Tour').objects.using(db)
    for category in apps.get_model('travel', 'Category').objects.using(db):
        tours.filter(new_category_id=category.pk).update(category=category.slug)


class Migration(migrations.Migration):
    dependencies = [('travel', '0001_initial')]

    operations = [
        migrations.CreateModel(
            name='Category',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True,
                                           serialize=False, verbose_name='ID')),
                ('name', models.CharField('Название', max_length=80, unique=True)),
                ('slug', models.SlugField('Код', max_length=20, unique=True, allow_unicode=True)),
            ],
            options={'verbose_name': 'Категория', 'verbose_name_plural': 'Категории',
                     'ordering': ['id']},
        ),
        migrations.AddField(
            model_name='tour', name='new_category',
            field=models.ForeignKey('travel.Category', on_delete=models.PROTECT, null=True),
        ),
        # При откате сначала возвращаем пустой столбец, затем заполняем его.
        migrations.AlterField(
            model_name='tour', name='category', field=models.CharField(max_length=20, null=True),
        ),
        migrations.RunPython(transfer, restore),
        migrations.RemoveField(model_name='tour', name='category'),
        migrations.RenameField(model_name='tour', old_name='new_category', new_name='category'),
        migrations.AlterField(
            model_name='tour', name='category',
            field=models.ForeignKey('travel.Category', verbose_name='Тип',
                                    on_delete=models.PROTECT, related_name='tours'),
        ),
    ]
