from django.http import JsonResponse
from django.test import SimpleTestCase, override_settings
from django.urls import path


def _outage_view(request):
    return JsonResponse(
        {'code': 'service_unavailable'}, status=503, headers={'Retry-After': '10'}
    )


urlpatterns = [path('api/feed/', _outage_view)]


@override_settings(ROOT_URLCONF=__name__)
class RetryAfterExposedCrossOriginTests(SimpleTestCase):
    """The frontend runs on another origin; without Access-Control-Expose-Headers
    the browser hides Retry-After and the feed falls back to its own backoff."""

    def test_cross_origin_503_exposes_retry_after(self):
        response = self.client.get('/api/feed/', HTTP_ORIGIN='http://localhost:5173')

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response['Retry-After'], '10')
        self.assertEqual(response['Access-Control-Allow-Origin'], 'http://localhost:5173')
        exposed = [h.strip().lower() for h in response['Access-Control-Expose-Headers'].split(',')]
        self.assertIn('retry-after', exposed)
