import re

from django.db.models import Case, Max, Min, Q, When
from django.http import HttpResponseRedirect, JsonResponse
from django.templatetags.static import static
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .models import Category, Country, Tour, TourDate
from .views import favorite_ids
from .templatetags.quantities import days, free_seats

# Редакционный порядок тура в каталоге. Новые маршруты идут после подборки.
POPULAR_TOURS = (
    "Южная Африка", "Сафари в Кении", "Пляжи Занзибара",
    "Египет море и история", "На лодке по реке Чобе", "Лагуны Маврикия",
    "Марракеш и сады Менара", "Сафари в парке Этоша", "Тунис и древний Карфаген",
)
ORDERINGS = {"popular", "departure", "price", "-price", "duration", "-duration"}
PAGE_SIZE = 3


def explore(request):
    """Сохранённые ссылки ведут в единый каталог с теми же параметрами."""
    query = request.META.get('QUERY_STRING', '')
    url = reverse('catalog')
    return HttpResponseRedirect(url + ('?' + query if query else ''))


def summary(tour, trip=None):
    return {
        "id": tour.pk,
        "next_date": trip.departure_date if trip else None,
        "available": trip.available if trip else 0,
        "title": tour.title,
        "country": {"name": tour.country.name, "slug": tour.country.slug},
        "category": tour.category.slug,
        "category_label": tour.category.name,
        "duration": tour.duration,
        "duration_label": days(tour.duration),
        "seats_label": free_seats(trip.available if trip else 0),
        "price": tour.price,
        "image_url": static(tour.image),
    }


@require_GET
@never_cache
def tour_list(request):
    qs = Tour.objects.select_related("country", "category")
    search = request.GET.get("search", "").strip()[:100]
    country = request.GET.get("country", "")
    category = request.GET.get("category", "")
    ordering = request.GET.get("ordering", "popular")
    if ordering not in ORDERINGS:
        return JsonResponse({"error": "Неизвестный порядок сортировки."}, status=400)
    categories = dict(Category.objects.values_list("slug", "name"))
    if category and category not in categories:
        return JsonResponse({"error": "Неизвестный тип отдыха."}, status=400)
    if search:
        pattern = re.escape(search)
        qs = qs.filter(Q(title__iregex=pattern) | Q(description__iregex=pattern)
                       | Q(country__name__iregex=pattern))
    if country:
        qs = qs.filter(country__slug=country)
    if category:
        qs = qs.filter(category__slug=category)
    try:
        page = int(request.GET.get("page", "1"))
        if not 1 <= page <= 1_000_000:
            raise ValueError
        budget = request.GET.get("max_price", "")
        if budget:
            budget = int(budget)
            if not 0 <= budget <= 1_000_000_000:
                raise ValueError
            qs = qs.filter(price__lte=budget)
    except (ValueError, TypeError):
        return JsonResponse({"error": "Проверьте бюджет и номер страницы."}, status=400)

    month = request.GET.get("month", "")
    if month and not re.fullmatch(r"[1-9][0-9]{3}-(0[1-9]|1[0-2])", month):
        return JsonResponse({"error": "Проверьте месяц поездки."}, status=400)
    dates = TourDate.upcoming()
    if month:
        year, number = map(int, month.split("-"))
        dates = dates.filter(departure_date__year=year, departure_date__month=number)
    nearest = {}
    for trip in dates:
        if trip.available > 0:
            nearest.setdefault(trip.tour_id, trip)
    if month:
        qs = qs.filter(pk__in=nearest.keys())

    totals = qs.aggregate(min_price=Min("price"), max_price=Max("price"))
    count = qs.count()
    if ordering == "popular":
        ordering = Case(
            *(When(title=title, then=index) for index, title in enumerate(POPULAR_TOURS)),
            default=len(POPULAR_TOURS),
        )
    elif ordering == "departure":
        # Используем ту же дату со свободными местами, что и в карточке тура.
        ordering = Case(
            *(When(pk=pk, then=trip.departure_date) for pk, trip in nearest.items()),
        ).asc(nulls_last=True) if nearest else "pk"
    qs = qs.order_by(ordering, "pk")
    # Старые клиенты API могут явно запросить отдельную страницу.
    page_size = PAGE_SIZE if "page" in request.GET else max(count, 1)
    pages = max(1, (count + page_size - 1) // page_size)
    page = min(page, pages)
    start = (page - 1) * page_size
    results = [summary(t, nearest.get(t.pk)) for t in qs[start:start + page_size]]
    return JsonResponse({
        "count": count,
        "page": page,
        "pages": pages,
        "page_size": page_size,
        "results": results,
        "stats": totals,
        "filters": {
            "countries": list(Country.objects.order_by("name").values("name", "slug")),
            "categories": [{"value": value, "label": label} for value, label
                           in categories.items()],
        },
    })


@require_GET
@never_cache
def tour_detail(request, pk):
    tour = Tour.objects.select_related("country", "category").filter(pk=pk).first()
    if tour is None:
        return JsonResponse({"error": "Этот тур больше не доступен. Обновите список."}, status=404)
    trips = TourDate.upcoming().filter(tour=tour)
    data = summary(tour, next((t for t in trips if t.available > 0), None))
    data.update({
        "description": tour.description,
        "country_description": tour.country.description,
        "included": tour.included,
        "source_url": tour.source_url,
        "booking_url": reverse("detail", args=[tour.pk]),
        "favorite": tour.pk in favorite_ids(request),
    })
    return JsonResponse(data)
