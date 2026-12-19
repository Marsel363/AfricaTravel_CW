from datetime import timedelta

from django.contrib.auth.models import Permission, User
from django.forms.models import model_to_dict
from django.core.management import call_command
from django.db.models import ProtectedError
from django.test import Client, TestCase
from django.utils import timezone

from .models import Booking, Category, Favorite, Tour


class TravelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_data")
        cls.tour = Tour.objects.get(country__slug="kenya")
        cls.detail = f"/api/v1/tours/{cls.tour.pk}/"
        cls.favorite = f"/api/favorites/{cls.tour.pk}/"

    def catalog(self, **params):
        return self.client.get("/api/v1/tours/", params)

    def setUp(self):
        from django.contrib.auth.models import User
        self.user = User.objects.create_user(username='anna@example.com', email='anna@example.com')
        self.client.force_login(self.user)

    def book(self, **changes):
        data = {
            "tour": self.tour.pk, "travelers": 2, "name": "Анна",
            "email": "anna@example.com", "consent": "on",
            "departure": self.tour.departures.first().departure_date,
        }
        return self.client.post("/api/bookings/", {**data, **changes})

    def test_pages(self):
        for path in ["/", "/tours/", f"/tours/{self.tour.pk}/",
                     "/favorites/", "/bookings/", "/contacts/"]:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)

    def test_default_catalog_order(self):
        results = self.catalog().json()["results"]
        self.assertEqual(len(results), Tour.objects.count())
        self.assertEqual([tour["title"] for tour in results[:4]], [
            "Южная Африка", "Сафари в Кении", "Пляжи Занзибара", "Египет море и история",
        ])

    def test_pages_cover_catalog_once(self):
        ids = []
        for page in range(1, 4):
            data = self.catalog(page=page).json()
            self.assertEqual((data["pages"], len(data["results"])), (3, 3))
            ids.extend(item["id"] for item in data["results"])
        self.assertCountEqual(ids, Tour.objects.values_list("id", flat=True))

    def test_combined_filters(self):
        data = self.catalog(search="кЕнИя", category="safari", max_price=360000).json()
        self.assertEqual([x["id"] for x in data["results"]], [self.tour.pk])

    def test_budget(self):
        self.assertEqual(self.catalog(max_price=1).json()["results"], [])

    def test_order_by_available_departure(self):
        self.tour.departures.update(is_active=False)
        results = self.catalog(ordering="departure").json()["results"]
        dates = [item["next_date"] for item in results if item["next_date"]]
        self.assertTrue(dates)
        self.assertEqual(dates, sorted(dates))
        self.assertEqual(results[-1]["id"], self.tour.pk)
        self.assertIsNone(results[-1]["next_date"])
        month = dates[0][:7]
        filtered = self.catalog(ordering="departure", month=month).json()["results"]
        self.assertEqual([item["next_date"] for item in filtered],
                         [d for d in dates if d.startswith(month)])

    def test_price_order(self):
        results = self.catalog(ordering="-price").json()["results"]
        expected = Tour.objects.order_by("-price").values_list("price", flat=True)
        self.assertEqual([item["price"] for item in results], list(expected))

    def test_invalid_filters(self):
        for params in [{"page": 0}, {"max_price": -1}, {"category": "unknown"}]:
            with self.subTest(params=params):
                self.assertEqual(self.catalog(**params).status_code, 400)

    def test_detail(self):
        self.assertEqual(self.client.get(self.detail).json()["title"], self.tour.title)
        self.assertEqual(self.client.get("/api/v1/tours/0/").status_code, 404)

    def test_favorite_is_private_and_not_duplicated(self):
        for _ in range(2):
            self.assertEqual(self.client.post(self.favorite, {"active": 1}).json()["count"], 1)
        self.assertTrue(self.client.get(self.detail).json()["favorite"])
        self.assertFalse(Client().get(self.detail).json()["favorite"])
        self.client.post(self.favorite, {"active": 0})
        self.assertFalse(Favorite.objects.exists())

    def test_quote(self):
        data = {"tour": self.tour.pk, "travelers": 2}
        self.assertEqual(self.client.post("/api/quote/", data).json()["total"], 720000)

    def test_invalid_party_size(self):
        for size in (0, 11):
            data = {"tour": self.tour.pk, "travelers": size}
            self.assertEqual(self.client.post("/api/quote/", data).status_code, 400)
            self.assertEqual(self.book(travelers=size).status_code, 400)
        self.assertFalse(Booking.objects.exists())

    def test_booking_uses_server_price(self):
        response = self.book(total=1)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Booking.objects.get(pk=response.json()["id"]).total, 720000)

    def test_booking_keeps_original_dates_after_duration_edit(self):
        original = self.book().json()
        self.tour.duration += 1
        self.tour.save(update_fields=['duration'])
        booking = Booking.objects.get(pk=original['id'])
        self.assertNotEqual(booking.trip.period, original['period'])
        self.assertContains(self.client.get('/bookings/'), original['period'])
        self.client.post(f'/api/bookings/{booking.pk}/cancel/')
        self.assertContains(self.client.get('/bookings/'), original['period'])
        self.assertEqual(self.book().json()['period'], booking.trip.period)

    def test_invalid_dates(self):
        for days in (-1, 731):
            response = self.book(departure=timezone.localdate() + timedelta(days=days))
            self.assertEqual(response.status_code, 400)
        self.assertFalse(Booking.objects.exists())

    def test_required_fields(self):
        for field in ("consent", "email", "name"):
            response = self.book(**{field: ""})
            self.assertIn(field, response.json()["errors"])
        self.assertFalse(Booking.objects.exists())

    def test_cancel(self):
        pk = self.book().json()["id"]
        response = self.client.post(f"/api/bookings/{pk}/cancel/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Booking.objects.get(pk=pk).status, "cancelled")

    def test_other_session_cannot_view_or_cancel(self):
        pk = self.book().json()["id"]
        from django.contrib.auth.models import User
        other = Client()
        other.force_login(User.objects.create_user(username='other'))
        self.assertNotContains(other.get("/bookings/"), "anna@example.com")
        self.assertEqual(other.post(f"/api/bookings/{pk}/cancel/").status_code, 404)
        self.assertEqual(Booking.objects.get(pk=pk).status, "new")

    def test_dynamic_category(self):
        category = Category.objects.create(slug='hiking', name='Походы')
        self.tour.category = category
        self.tour.save()
        data = self.catalog(category='hiking').json()
        self.assertIn({'value': 'hiking', 'label': 'Походы'}, data['filters']['categories'])
        self.assertEqual([x['id'] for x in data['results']], [self.tour.pk])
        category.name = 'Пешие маршруты'
        category.save()
        self.assertEqual(self.client.get(self.detail).json()['category_label'], category.name)
        self.assertContains(self.client.get(f'/tours/{self.tour.pk}/'), category.name)
        self.assertEqual(self.client.get('/api/tours/', {'category': 'hiking'}).json()['count'], 1)

    def test_category_in_use_is_protected(self):
        with self.assertRaises(ProtectedError):
            self.tour.category.delete()

    def test_schedule_and_month(self):
        dates = self.tour.departures.all()
        self.assertEqual(dates.count(), 6)
        month = dates.last().departure_date.strftime('%Y-%m')
        data = self.catalog(country='kenya', month=month).json()
        self.assertEqual(data['count'], 1)
        self.assertTrue(data['results'][0]['next_date'].startswith(month))
        self.assertEqual(self.catalog(month='2027-13').status_code, 400)
        page = self.client.get(f'/tours/{self.tour.pk}/', {'month': month})
        self.assertEqual(page.context['chosen'].departure_date.isoformat(), data['results'][0]['next_date'])

    def test_capacity_and_cancellation(self):
        trip = self.tour.departures.first()
        trip.capacity = 2
        trip.save()
        response = self.book()
        self.assertEqual(response.status_code, 201)
        self.assertContains(self.client.get('/bookings/'), trip.period)
        self.assertEqual(self.book(travelers=1).status_code, 409)
        self.assertEqual(trip.available, 0)
        pk = response.json()['id']
        for _ in range(2):
            self.client.post(f'/api/bookings/{pk}/cancel/')
        self.assertEqual(trip.available, 2)
        self.assertEqual(self.book().status_code, 201)

    def test_return_to_closed_departure_requires_reselection(self):
        trip = self.tour.departures.first()
        trip.is_active = False
        trip.save()
        url = f'/tours/{self.tour.pk}/'
        params = {'departure': trip.departure_date.isoformat(), 'travelers': 4}
        response = self.client.get(url, params)
        self.assertIsNone(response.context['chosen'])
        self.assertContains(response, 'Выбранный выезд больше недоступен')
        self.assertContains(response, 'id="booking-form"')
        self.assertEqual(response.context['travelers'], 4)
        self.tour.departures.update(is_active=False)
        response = self.client.get(url, params)
        self.assertNotContains(response, 'id="booking-form"')
        self.assertContains(response, 'Выбранный выезд больше недоступен')

    def test_return_preserves_party_size_if_availability_changes(self):
        trip = self.tour.departures.last()
        trip.capacity = 2
        trip.save()
        response = self.client.get(f'/tours/{self.tour.pk}/', {
            'departure': trip.departure_date.isoformat(), 'travelers': 4,
        })
        self.assertEqual(response.context['chosen'], trip)
        self.assertEqual(response.context['travelers'], 4)
        self.assertContains(response, 'осталось 2 свободных места')
        self.assertEqual(self.book(departure=trip.departure_date, travelers=4).status_code, 409)
        self.assertFalse(Booking.objects.exists())

    def test_closed_departures(self):
        trip = self.tour.departures.first()
        self.tour.departures.update(is_active=False)
        self.assertEqual(self.book().status_code, 400)
        month = trip.departure_date.strftime('%Y-%m')
        self.assertEqual(self.catalog(country='kenya', month=month).json()['count'], 0)
        self.assertNotContains(self.client.get(f'/tours/{self.tour.pk}/'), 'id="booking-form"')

    def test_schedule_admin(self):
        from django.contrib.auth import get_user_model
        from django.core.exceptions import ValidationError

        self.client.force_login(get_user_model().objects.create_superuser('staff'))
        self.assertContains(self.client.get(f'/admin/travel/tour/{self.tour.pk}/change/'), 'Свободно')
        self.book()
        trip = self.tour.departures.first()
        trip.capacity = 1
        with self.assertRaises(ValidationError):
            trip.full_clean()
        with self.assertRaises(ProtectedError):
            trip.delete()
        self.assertContains(self.client.get('/admin/travel/booking/'), self.tour.title)


class AccountTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('seed_data')
        cls.tour = Tour.objects.first()
        cls.credentials = {'email': 'anna@example.com', 'password': 'Safar1-Example-97'}

    def register(self, **changes):
        data = dict(first_name='Анна', avatar=4, email='Anna@Example.com',
                    password1=self.credentials['password'], password2=self.credentials['password'])
        return self.client.post('/register/', {**data, **changes})

    def test_guest_access(self):
        self.assertEqual(self.client.post('/api/bookings/').status_code, 401)
        self.assertEqual(self.client.post('/api/bookings/1/cancel/').status_code, 401)
        self.assertRedirects(self.client.get('/bookings/'), '/login/?next=/bookings/')
        self.assertEqual(self.client.get('/account/').status_code, 302)
        self.assertEqual(self.client.get('/logout/').status_code, 405)

    def test_registration_validation(self):
        from django.contrib.auth.models import User
        for changes in [{'avatar': 6}, {'password2': 'wrong'}, {'email': 'invalid'},
                        {'password1': '123', 'password2': '123'}]:
            self.assertEqual(self.register(**changes).status_code, 200)
        self.assertFalse(User.objects.exists())
        self.register()
        self.client.post('/logout/')
        self.assertEqual(self.register(email='ANNA@example.com').status_code, 200)
        self.assertEqual(User.objects.count(), 1)

    def test_profile_and_password(self):
        self.assertRedirects(self.register(), '/account/')
        self.assertContains(self.client.get('/account/'), 'data-icon="4"')
        self.assertContains(self.client.get(f'/tours/{self.tour.pk}/'), 'value="anna@example.com"')
        self.assertRedirects(self.client.post('/account/edit/', {
            'first_name': 'Мария', 'email': 'maria@example.com', 'avatar': 5}), '/account/')
        new = 'Holiday-test-95!'
        self.assertRedirects(self.client.post('/account/password/', {
            'old_password': self.credentials['password'], 'new_password1': new, 'new_password2': new
        }), '/account/')
        self.assertContains(self.client.get('/account/'), 'Мария')
        self.client.post('/logout/')
        self.assertEqual(self.client.post('/login/', self.credentials).status_code, 200)
        self.assertRedirects(self.client.post('/login/?next=//example.org/', {
            'email': 'MARIA@example.com', 'password': new}), '/account/')

    def test_guest_transfer_and_second_device(self):
        url = f'/api/favorites/{self.tour.pk}/'
        self.client.post(url, {'active': 1})
        key = self.client.session.session_key
        booking = Booking.objects.create(trip=self.tour.departures.first(), owner=key,
                                         name='Анна', email='anna@example.com', travelers=1,
                                         total=self.tour.price)
        self.register()
        booking.refresh_from_db()
        self.assertIsNone(booking.owner)
        self.assertEqual(booking.user.email, self.credentials['email'])
        other = Client()
        other.post(url, {'active': 1})
        self.assertRedirects(other.post('/login/', self.credentials), '/account/')
        self.assertEqual(Favorite.objects.count(), 1)
        self.assertContains(other.get('/bookings/'), booking.email)
        self.assertContains(other.get('/favorites/'), self.tour.title)


class DepartureManagementTests(TestCase):
    url = '/account/departures/'

    @classmethod
    def setUpTestData(cls):
        call_command('seed_data')
        cls.admin = User.objects.create_superuser(username='manager', password='Test12345!')
        cls.visitor = User.objects.create_user(username='tourist@example.org')
        cls.tour = Tour.objects.get(country__slug='kenya')
        cls.trips = list(cls.tour.departures.all()[:2])
        cls.data = {'tour': cls.tour.pk, 'trips': [t.pk for t in cls.trips],
                    'action': 'close', 'reason': 'Отменён рейс'}
        cls.booking = Booking.objects.create(trip=cls.trips[0], user=cls.visitor,
                                             travelers=2, total=cls.tour.price * 2)

    def test_admin_avatar(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get('/account/'), 'data-icon="admin"', count=2)
        self.assertNotContains(self.client.get('/account/edit/'), 'name="avatar"')
        self.client.force_login(self.visitor)
        self.assertNotContains(self.client.get('/account/'), 'data-icon="admin"')
        self.assertContains(self.client.get('/account/edit/'), 'name="avatar"', count=5)

    def test_staff_login_and_access(self):
        self.assertEqual(self.client.post(self.url, self.data).status_code, 302)
        self.client.force_login(self.visitor)
        self.assertNotContains(self.client.get('/account/'), 'Управление выездами')
        self.assertEqual(self.client.post(self.url, self.data).status_code, 403)
        self.visitor.is_staff = True
        self.visitor.save()
        self.assertEqual(self.client.post(self.url, self.data).status_code, 403)
        self.client.logout()
        response = self.client.post('/login/', {'email': 'manager', 'password': 'Test12345!'}, follow=True)
        self.assertContains(response, 'Управление выездами')

    def test_close_notice_and_reopen(self):
        self.client.force_login(self.admin)
        old = Booking.objects.create(trip=self.trips[1], user=self.visitor, travelers=1,
                                     total=self.tour.price, status='cancelled')
        preview = self.client.post(self.url, self.data)
        self.assertEqual(preview.context['people'], 2)
        self.assertTrue(self.tour.departures.get(pk=self.trips[0].pk).is_active)
        response = self.client.post(self.url, {'token': preview.context['token']}, follow=True)
        self.assertContains(response, 'Отменено заявок: 1')
        self.assertFalse(self.tour.departures.filter(pk__in=self.data['trips'], is_active=True).exists())
        old.refresh_from_db()
        self.assertFalse(old.cancellation_reason)
        tourist = Client()
        tourist.force_login(self.visitor)
        for page in ['/account/', '/bookings/']:
            self.assertContains(tourist.get(page), self.data['reason'])
        preview = self.client.post(self.url, dict(self.data, action='open'))
        self.client.post(self.url, {'token': preview.context['token']})
        self.assertTrue(self.tour.departures.get(pk=self.trips[0].pk).is_active)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, 'cancelled')
        self.assertEqual(self.booking.cancellation_reason, self.data['reason'])

    def test_changed_bookings_block_confirmation(self):
        self.client.force_login(self.admin)
        preview = self.client.post(self.url, self.data)
        Booking.objects.filter(pk=self.booking.pk).update(travelers=3)
        response = self.client.post(self.url, {'token': preview.context['token']}, follow=True)
        self.assertContains(response, 'заявки изменились')
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, 'new')

    def test_invalid_selection(self):
        self.client.force_login(self.admin)
        other = Tour.objects.exclude(pk=self.tour.pk).first()
        for values in [{'tour': other.pk}, {'reason': '  '}, {'trips': []}, {'token': 'invalid'}]:
            self.assertEqual(self.client.post(self.url, dict(self.data, **values)).status_code, 302)
        self.assertTrue(self.tour.departures.get(pk=self.trips[0].pk).is_active)

    def test_office_access(self):
        self.client.force_login(self.visitor)
        for key in ('countries', 'categories', 'bookings', 'dates', 'tours'):
            url = f'/account/manage/{key}/'
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.post(url + 'add/').status_code, 403)
        self.client.force_login(self.admin)
        for key in ('countries', 'categories', 'bookings', 'dates', 'tours'):
            url = f'/account/manage/{key}/'
            self.assertEqual(self.client.get(url).status_code, 200)
            if key != 'bookings':
                self.assertEqual(self.client.get(url + 'add/').status_code, 200)

    def test_cancel_one(self):
        self.client.force_login(self.admin)
        url = f'/account/manage/bookings/{self.booking.pk}/'
        self.assertEqual(self.client.post(url, {'reason': '  '}).status_code, 200)
        self.assertEqual(self.client.post(url, {'reason': 'Перенос'}).status_code, 302)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.cancellation_reason, 'Перенос')
        self.assertEqual(self.booking.status, 'cancelled')
        self.assertTrue(self.booking.trip.is_active)
        self.assertEqual(self.booking.trip.occupied, 0)
        self.assertEqual(self.client.post(url, {'reason': 'Повтор'}).status_code, 404)

    def test_schedule_limits(self):
        self.client.force_login(self.admin)
        trip = self.trips[0]
        url = f'/account/manage/dates/{trip.pk}/'
        self.assertEqual(self.client.post(url, {'capacity': 1}).status_code, 200)
        self.assertEqual(self.client.post(url, {'capacity': 3}).status_code, 302)
        trip.refresh_from_db()
        self.assertEqual(trip.capacity, 3)
        data = {'tour': self.tour.pk, 'departure_date': trip.departure_date, 'capacity': 4}
        self.assertEqual(self.client.post('/account/manage/dates/add/', data).status_code, 200)
        data['departure_date'] += timedelta(days=200)
        self.assertEqual(self.client.post('/account/manage/dates/add/', data).status_code, 302)

    def test_create_tour(self):
        self.client.force_login(self.admin)
        values = model_to_dict(self.tour)
        values['title'] = 'Новый тур'
        response = self.client.post('/account/manage/tours/add/', values, follow=True)
        self.assertContains(response, 'Тур создан')
        self.assertTrue(Tour.objects.filter(title='Новый тур').exists())
        created = Tour.objects.get(title=values['title'])
        self.assertRedirects(response, f'/account/manage/dates/add/?tour={created.pk}')

    def test_create_tour_without_schedule_access(self):
        self.visitor.is_staff = True
        self.visitor.save()
        self.visitor.user_permissions.set(Permission.objects.filter(
            codename__in=['view_tour', 'add_tour', 'view_tourdate']))
        self.client.force_login(self.visitor)
        values = model_to_dict(self.tour)
        values['title'] = 'Тур без расписания'
        response = self.client.post('/account/manage/tours/add/', values, follow=True)
        self.assertRedirects(response, '/account/manage/tours/')
        self.assertContains(response, 'Тур создан')
        self.assertEqual(Tour.objects.filter(title=values['title']).count(), 1)
        self.assertEqual(self.client.get('/account/manage/dates/add/').status_code, 403)

    def test_office_search_cyrillic_and_literal_text(self):
        self.client.force_login(self.admin)
        self.booking.name = 'Анна (тест)'
        self.booking.save()
        for section, term, expected in [
            ('bookings', 'аННа (', self.booking.pk),
            ('bookings', self.tour.title.upper(), self.booking.pk),
            ('dates', self.tour.title.lower(), self.trips[0].pk),
            ('countries', self.tour.country.name.upper(), self.tour.country_id),
            ('categories', self.tour.category.name.lower(), self.tour.category_id),
            ('tours', 'сафари', self.tour.pk),
        ]:
            with self.subTest(section=section, term=term):
                result = self.client.get(f'/account/manage/{section}/', {'q': term})
                self.assertIn(expected, [item.pk for item in result.context['page']])
        result = self.client.get('/account/manage/tours/', {'q': '.*'})
        self.assertEqual(result.context['page'].paginator.count, 0)
