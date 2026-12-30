"""Root URL configuration for the backend.

Keep this file as the top-level router and include app URL modules below.
"""

from django.contrib import admin
from django.urls import include, path

from apps.incidents.views import (
    incident_export_view,
    incident_moment_label_view,
    incident_photo_delete_view,
    incident_photos_view,
    incident_plates_view,
    incident_view,
)
from apps.incidents.worker_views import (
    claim_plates_view,
    fail_plates_view,
    upload_artifact_view,
    upload_plates_view,
)
from caughtondash.health import health

urlpatterns = [
    path('admin/', admin.site.urls),
    # Not under an app prefix: it reports on the deployment, not on a feature.
    path('api/health/', health, name='health'),
    path('api/auth/', include('apps.accounts.urls')),
    # Before the videos include only for readability; the paths do not overlap.
    path('api/videos/<uuid:video_id>/incident/', incident_view, name='video-incident'),
    path('api/videos/<uuid:video_id>/incident/photos/', incident_photos_view, name='video-incident-photos'),
    path('api/videos/<uuid:video_id>/incident/photos/<uuid:artifact_id>/', incident_photo_delete_view,
         name='video-incident-photo-delete'),
    path('api/videos/<uuid:video_id>/incident/plates/', incident_plates_view, name='video-incident-plates'),
    path('api/videos/<uuid:video_id>/incident/export/', incident_export_view, name='video-incident-export'),
    path('api/videos/<uuid:video_id>/incident/moments/label/', incident_moment_label_view,
         name='video-incident-moment-label'),
    path('api/videos/worker/jobs/<uuid:job_id>/artifacts/', upload_artifact_view, name='worker-job-artifacts'),
    path('api/videos/worker/plates/claim/', claim_plates_view, name='worker-plates-claim'),
    path('api/videos/worker/plates/<uuid:video_id>/', upload_plates_view, name='worker-plates-upload'),
    path('api/videos/worker/plates/<uuid:video_id>/fail/', fail_plates_view, name='worker-plates-fail'),
    path('api/videos/', include('apps.videos.urls')),
    path('api/feed/', include('apps.feed.urls')),
]
