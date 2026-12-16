"""Turn a database outage into a JSON 503 instead of Django's HTML 500.

When Supabase is paused or unreachable, every view's first query raises
OperationalError (or InterfaceError on a dead connection). Without this the
browser gets an HTML 500 it cannot parse, and the desktop worker a page of
markup. Registered directly after CorsMiddleware so the 503 still carries
Access-Control-Allow-Origin and the frontend can read it.

Only these two exceptions are caught: IntegrityError, ProgrammingError and
other errors are bugs, not outages, and keep Django's normal handling.
"""

import logging

from django.db import InterfaceError, OperationalError
from django.http import JsonResponse

logger = logging.getLogger(__name__)

RETRY_AFTER_SECONDS = 10


class DatabaseUnavailableMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        if not isinstance(exception, (OperationalError, InterfaceError)):
            return None

        # The class name only: the message can contain the database host.
        logger.warning(
            'Database unavailable on %s %s: %s',
            request.method,
            request.path,
            exception.__class__.__name__,
        )
        response = JsonResponse(
            {
                'detail': 'Service temporarily unavailable. Please retry shortly.',
                'code': 'database_unavailable',
            },
            status=503,
        )
        response['Retry-After'] = str(RETRY_AFTER_SECONDS)
        response['Cache-Control'] = 'no-store'
        return response
