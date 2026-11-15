from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied


def role_required(*allowed_roles, admin_allowed=True):
    """Allow a view only for the listed roles.

    - Not signed in  -> sent to the login page.
    - Wrong role     -> 403 "access denied" page.
    - admin_allowed  -> if True (default) administrators may open the page too.
                        Pages holding membership or financial data pass False,
                        because the Administrator must not touch that data.
    """

    def decorator(view_func):
        @login_required
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            user = request.user
            if (admin_allowed and user.is_church_admin) or user.role in allowed_roles:
                return view_func(request, *args, **kwargs)
            raise PermissionDenied

        return wrapper

    return decorator
