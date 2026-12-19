from django.contrib import admin
from .models import Category, Country, Tour, TourDate, Booking
admin.site.register(Country)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ['name', 'slug']
    search_fields = ['name', 'slug']

    def get_readonly_fields(self, request, obj=None):
        # Сохранённые ссылки на фильтры используют код категории.
        return ('slug',) if obj else ()


class DepartureInline(admin.TabularInline):
    model = TourDate
    extra = 0
    readonly_fields = ('taken', 'remaining')

    @admin.display(description='Занято')
    def taken(self, obj):
        return obj.occupied if obj.pk else '—'

    @admin.display(description='Свободно')
    def remaining(self, obj):
        return obj.available if obj.pk else '—'


@admin.register(Tour)
class TourAdmin(admin.ModelAdmin):
    inlines = [DepartureInline]
    list_display = ['title', 'country', 'category', 'price', 'duration']
    list_filter = ['country', 'category']
    search_fields = ['title']


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = ['id', 'name', 'trip', 'end_date', 'travelers', 'total', 'status']
    list_select_related = ('trip__tour',)
    readonly_fields = ('cancellation_reason', 'user', 'name', 'email', 'trip', 'end_date', 'travelers', 'total', 'created_at')
    exclude = ('owner',)

    def has_add_permission(self, request):
        return False

    def get_readonly_fields(self, request, obj=None):
        if obj and obj.status == 'cancelled':
            return (*self.readonly_fields, 'status')
        return self.readonly_fields

    list_filter = ['status', 'trip']
