from datetime import timedelta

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
        other = Client()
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
