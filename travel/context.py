from .models import Favorite


def favorite_owner(request):
    if request.user.is_authenticated:
        return {'user': request.user}
    if not request.session.session_key:
        request.session.create()
    return {'owner': request.session.session_key, 'user': None}


def navigation(request):
    count = 0
    if request.user.is_authenticated or request.session.session_key:
        count = Favorite.objects.filter(**favorite_owner(request)).count()
    return {'favorite_count': count}
