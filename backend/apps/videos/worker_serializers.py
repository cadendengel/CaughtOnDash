"""Serializers for worker API endpoints."""

from rest_framework import serializers

from apps.videos.media import media_urls
from apps.videos.models import Video, Worker


def _video_urls(video) -> dict:
    """Links to the uploaded video and its thumbnail, signed when they are private.

    The original, not the visitors' copy: the analysis and the custody check
    are about the file that was uploaded.

    Uses urls the view already signed in one batch (video.media_urls) when
    present, so a long list makes one signing request rather than one per row.
    Always strings, never None: the desktop worker's models expect strings.
    """
    return getattr(video, 'media_urls', None) or media_urls(video, original=True)


class WorkerStatusSerializer(serializers.ModelSerializer):
    """Serializer for worker status responses."""
    
    worker_id = serializers.CharField(source='id', read_only=True)
    
    class Meta:
        model = Worker
        fields = ['worker_id', 'status', 'last_seen_at', 'current_job']
        read_only_fields = fields


class WorkerHeartbeatSerializer(serializers.Serializer):
    """Serializer for worker heartbeat requests."""
    
    worker_id = serializers.CharField(max_length=255)
    worker_name = serializers.CharField(max_length=255)
    status = serializers.ChoiceField(choices=['idle', 'processing', 'error'])
    current_job_id = serializers.UUIDField(required=False, allow_null=True)
    # An idle worker legitimately has no stage, so blank must be accepted.
    stage = serializers.CharField(max_length=25, required=False, allow_blank=True)
    progress = serializers.IntegerField(min_value=0, max_value=100, required=False, default=0)


class JobDto(serializers.Serializer):
    """Serializer for a job (video) pending analysis."""
    
    job_id = serializers.UUIDField(source='id', read_only=True)
    video_id = serializers.UUIDField(source='id', read_only=True)
    title = serializers.CharField(read_only=True)
    description = serializers.CharField(read_only=True)
    video_url = serializers.SerializerMethodField()
    created_at = serializers.DateTimeField(read_only=True)
    analysis_status = serializers.CharField(read_only=True)

    def get_video_url(self, video) -> str:
        return _video_urls(video)['playback_url']


class QueueEntrySerializer(serializers.Serializer):
    """A row in the worker's queue or review table.

    Richer than JobDto because this drives a table a person reads before
    deciding whether to spend compute on the video: how long it is, whether it
    has been analyzed before, and what the last attempt concluded.
    """

    video_id = serializers.UUIDField(source='id', read_only=True)
    title = serializers.CharField(read_only=True)
    description = serializers.CharField(read_only=True)
    video_url = serializers.SerializerMethodField()
    thumbnail_url = serializers.SerializerMethodField()
    duration_seconds = serializers.IntegerField(read_only=True)
    owner_clerk_user_id = serializers.CharField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)

    approval_status = serializers.CharField(read_only=True)
    analysis_status = serializers.CharField(read_only=True)
    analysis_priority = serializers.IntegerField(read_only=True)
    analysis_requested_at = serializers.DateTimeField(read_only=True)

    # The raw fields above are kept for callers that already read them; `state`
    # is the one a UI should show. See Video.state for why three fields cannot
    # be displayed as-is.
    state = serializers.CharField(read_only=True)
    state_label = serializers.CharField(read_only=True)
    analysis_stage = serializers.CharField(read_only=True)
    analysis_progress = serializers.IntegerField(read_only=True)
    # Which analyzer produced the current results: after a version bump this is
    # how you tell what has been re-run and what is still stale.
    analyzer_version = serializers.CharField(read_only=True)

    attempt_number = serializers.SerializerMethodField()
    previous_attempts = serializers.SerializerMethodField()
    last_result = serializers.SerializerMethodField()

    def get_video_url(self, video) -> str:
        return _video_urls(video)['playback_url']

    def get_thumbnail_url(self, video) -> str:
        return _video_urls(video)['thumbnail_url']

    def get_attempt_number(self, video) -> int:
        """Which attempt this would be -- 3 means it is back for a third look."""
        runs = getattr(video, 'prefetched_runs', None)
        if runs is None:
            return 1
        return runs[0].attempt_number if runs else 1

    def get_previous_attempts(self, video) -> int:
        runs = getattr(video, 'prefetched_runs', None)
        if not runs:
            return 0
        return max(0, len(runs) - 1)

    def get_last_result(self, video):
        """What the most recent finished attempt concluded, if any.

        This is the context that makes a re-review meaningful: you can see the
        model already called it a parking lot before deciding to run it again.
        """
        runs = getattr(video, 'prefetched_runs', None) or []
        for run in runs:
            if run.status in ('complete', 'failed'):
                return {
                    'attempt_number': run.attempt_number,
                    'status': run.status,
                    'summary': run.summary,
                    'tags': run.tags,
                    'error': run.error,
                    'finished_at': run.finished_at.isoformat() if run.finished_at else None,
                }
        return None


class JobClaimSerializer(serializers.Serializer):
    """Serializer for job claim requests."""
    
    worker_id = serializers.CharField(max_length=255)
    worker_name = serializers.CharField(max_length=255)


class JobProgressSerializer(serializers.Serializer):
    """Serializer for job progress updates."""
    
    worker_id = serializers.CharField(max_length=255)
    stage = serializers.CharField(max_length=25)
    progress = serializers.IntegerField(min_value=0, max_value=100)


class AnalysisEventSerializer(serializers.Serializer):
    """Serializer for an analysis event detected in the video."""
    
    timestamp_seconds = serializers.FloatField()
    label = serializers.CharField(max_length=255)
    description = serializers.CharField()
    confidence = serializers.FloatField(min_value=0.0, max_value=1.0)


class JobCompleteSerializer(serializers.Serializer):
    """Serializer for job completion with analysis results."""
    
    worker_id = serializers.CharField(max_length=255)
    summary = serializers.CharField()
    tags = serializers.ListField(child=serializers.CharField(), required=False, default=list)
    events = AnalysisEventSerializer(many=True, required=False, default=list)
    metadata = serializers.JSONField(required=False, default=dict)
    # SHA-256 of the downloaded file, for the chain of custody. Optional so a
    # worker built before it existed can still complete jobs.
    source_sha256 = serializers.RegexField(
        r'^[0-9a-fA-F]{64}$', required=False, allow_blank=True, default='')
    # The analyzer's private output -- file provenance, which can include GPS.
    # Its own field so it can never be mistaken for, or merged into, metadata.
    private = serializers.JSONField(required=False, default=dict)


class JobFailSerializer(serializers.Serializer):
    """Serializer for job failure requests."""
    
    worker_id = serializers.CharField(max_length=255)
    error = serializers.CharField()
    stage = serializers.CharField(max_length=25, required=False)


class JobCancelSerializer(serializers.Serializer):
    """Serializer for job cancellation requests."""
    
    worker_id = serializers.CharField(max_length=255)
    reason = serializers.CharField(required=False, default='')
