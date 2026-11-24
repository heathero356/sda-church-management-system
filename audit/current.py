"""Remembers which request is running, so a saved record can be tied to the person who saved it."""
from contextvars import ContextVar

_request = ContextVar('audit_request', default=None)


class CurrentRequestMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = _request.set(request)
        try:
            return self.get_response(request)
        finally:
            _request.reset(token)


def current_request():
    return _request.get()


def current_user():
    request = _request.get()
    user = getattr(request, 'user', None)
    return user if user is not None and user.is_authenticated else None


def client_ip(request):
    if request is None:
        return None
    return request.META.get('REMOTE_ADDR') or None
