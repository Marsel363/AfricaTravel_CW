from django import template

register = template.Library()


def quantity(number, one, few, many):
    if 11 <= number % 100 <= 14:
        word = many
    elif number % 10 == 1:
        word = one
    elif 2 <= number % 10 <= 4:
        word = few
    else:
        word = many
    return f'{number} {word}'


@register.filter
def days(number):
    return quantity(number, 'день', 'дня', 'дней')


@register.filter
def travelers(number):
    return quantity(number, 'турист', 'туриста', 'туристов')


@register.filter
def free_seats(number):
    if not number:
        return 'Мест нет'
    return quantity(number, 'свободное место', 'свободных места', 'свободных мест')
