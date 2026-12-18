"""Worker API authentication and authorization."""

import hashlib
import hmac
import logging
import os
from functools import wraps

from django.http import JsonResponse

logger = logging.getLogger(__name__)


def hash_worker_token(token: str) -> str:
    """Hash a worker token using SHA256."""
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def get_worker_token_from_env() -> str | None:
    """Get the worker API token from the environment, or None when it is
    unset or blank (the worker API is then not configured)."""
    token = os.getenv('WORKER_API_TOKEN')
    if not token or not token.strip():
        return None
    return token


def worker_token_configured() -> bool:
    """Whether WORKER_API_TOKEN is set to a non-blank value."""
    return get_worker_token_from_env() is not None


def get_worker_token_hash() -> str | None:
    """Get the hash of the expected worker API token, or None if not configured."""
    token = get_worker_token_from_env()
    if token is None:
        return None
    return hash_worker_token(token)


def extract_bearer_token(request) -> str | None:
    """Extract bearer token from Authorization header."""
    auth_header = request.META.get('HTTP_AUTHORIZATION', '')
    if auth_header.startswith('Bearer '):
        return auth_header[7:]  # Remove 'Bearer ' prefix
    return None


def is_valid_worker_token(token: str) -> bool:
    """Check if the provided token matches the expected worker token."""
    if not token:
        return False
    expected_hash = get_worker_token_hash()
    if expected_hash is None:
        return False
    token_hash = hash_worker_token(token)
    return hmac.compare_digest(token_hash.encode('ascii'), expected_hash.encode('ascii'))


def worker_required(view_func):
    """Decorator to require valid worker API token on a view.

    Answers 503 when WORKER_API_TOKEN is not configured, 401 when it is and the
    presented token is missing or wrong.
    """
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not worker_token_configured():
            logger.warning(
                'WORKER_API_TOKEN is not set: refusing worker API request with 503.'
            )
            return JsonResponse(
                {
                    'error': 'Service Unavailable',
                    'detail': 'The worker API is not configured on this server.',
                },
                status=503,
            )

        token = extract_bearer_token(request)

        if not is_valid_worker_token(token):
            return JsonResponse(
                {'error': 'Unauthorized', 'detail': 'Invalid or missing worker API token.'},
                status=401
            )
        
        return view_func(request, *args, **kwargs)
    
    return wrapper
