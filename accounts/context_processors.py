from .church import church_name


def church(request):
    """Make the church's name available to every template as {{ church_name }}."""
    return {'church_name': church_name()}
