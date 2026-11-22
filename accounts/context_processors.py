from django.conf import settings


def church(request):
    """Make the church's name available to every template as {{ church_name }}."""
    return {'church_name': getattr(settings, 'CHURCH_NAME', 'Seventh-day Adventist Church')}
