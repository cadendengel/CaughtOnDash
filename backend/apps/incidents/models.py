"""Private incident evidence, kept apart from the public video record.

Nothing here is reachable through Video.to_dict, the feed, or the public
storage bucket. Video's ai_* fields are served to anyone who can see the video,
so anything identifying -- a plate, a location, another driver's details --
lives in these tables instead and is read only through the incident endpoint,
which admits the video's owner and admins and logs every access.
"""

import uuid

from django.db import models

from apps.incidents.crypto import EncryptedTextField
from apps.videos.models import AnalysisRun, Video


class EvidenceRecord(models.Model):
    """What was uploaded, fingerprinted as it arrived, and whether the worker
    analyzed those same bytes.

    One per video, created by the upload itself rather than on request: a
    fingerprint taken later proves nothing about what arrived.
    """

    CUSTODY_UNVERIFIED = 'unverified'
    CUSTODY_VERIFIED = 'verified'
    CUSTODY_MISMATCH = 'mismatch'

    video = models.OneToOneField(Video, on_delete=models.CASCADE, related_name='evidence_record')
    # Blank only for videos uploaded before fingerprinting existed: their
    # record is created by the first worker check, with nothing to compare to.
    sha256 = models.CharField(max_length=64, blank=True, default='', help_text='SHA-256 of the bytes received at upload')
    size_bytes = models.BigIntegerField(default=0)
    original_filename = models.CharField(max_length=255, blank=True, default='')
    content_type = models.CharField(max_length=255, blank=True, default='')
    uploaded_by = models.CharField(max_length=255, blank=True, default='')
    uploaded_at = models.DateTimeField(null=True, blank=True)
    # Earlier fingerprints, if the file was ever replaced. The upload endpoint
    # accepts a second file for the same video, so a replacement is recorded
    # rather than silently overwriting the evidence it replaced.
    history = models.JSONField(default=list, blank=True)

    worker_sha256 = models.CharField(max_length=64, blank=True, default='')
    worker_id = models.CharField(max_length=255, blank=True, default='')
    worker_checked_at = models.DateTimeField(null=True, blank=True)

    # Where the file came from, read by ffprobe on the worker: container tags,
    # codecs, and hints such as "this is an iPhone export, not the original".
    # Here rather than in ai_metadata because it can include the uploader's GPS.
    # `route` in it is what the camera stored in the file: positions, times,
    # speeds, shocks and the nearest towns. Records from before it lack the key.
    # `signs` is what road signs in the picture said and the likely state, read
    # when the file holds no route; it is missing otherwise and in old records.
    provenance = models.JSONField(default=dict, blank=True)
    provenance_at = models.DateTimeField(null=True, blank=True)

    # Candidate incident moments from the latest analysis: when a sharp sound
    # and a camera jolt suggest something happened, with the reasons. Private
    # because "something happened at 0:26" belongs with the evidence.
    moments = models.JSONField(default=dict, blank=True)
    moments_at = models.DateTimeField(null=True, blank=True)

    # What the dashcam's burned-in overlay said, read by OCR: its clock, and a
    # per-second track of the camera car's speed and position. The uploader's
    # own location and speed -- the most sensitive thing stored here.
    overlay = models.JSONField(default=dict, blank=True)
    overlay_at = models.DateTimeField(null=True, blank=True)

    # Sounds the analysis named, such as a siren, as services.clean_sounds
    # leaves them. Empty until an analysis that listened. Visitors get the list
    # only while sounds_shared is on, which is the owner's choice for this file.
    sounds = models.JSONField(default=dict, blank=True)
    sounds_at = models.DateTimeField(null=True, blank=True)
    sounds_shared = models.BooleanField(default=False)

    @property
    def custody_status(self) -> str:
        if not self.worker_sha256 or not self.sha256:
            return self.CUSTODY_UNVERIFIED
        if self.worker_sha256 == self.sha256:
            return self.CUSTODY_VERIFIED
        return self.CUSTODY_MISMATCH

    def to_dict(self) -> dict:
        return {
            'sha256': self.sha256,
            'size_bytes': self.size_bytes,
            'original_filename': self.original_filename,
            'content_type': self.content_type,
            'uploaded_at': self.uploaded_at.isoformat() if self.uploaded_at else None,
            'history': self.history,
            'custody_status': self.custody_status,
            'worker_sha256': self.worker_sha256,
            'worker_id': self.worker_id,
            'worker_checked_at': self.worker_checked_at.isoformat() if self.worker_checked_at else None,
            'provenance': self.provenance,
            'provenance_at': self.provenance_at.isoformat() if self.provenance_at else None,
            'moments': self.moments,
            'moments_at': self.moments_at.isoformat() if self.moments_at else None,
            'overlay': self.overlay,
            'overlay_at': self.overlay_at.isoformat() if self.overlay_at else None,
        }


class IncidentReport(models.Model):
    """The owner's case file for a video. Created when they first save to it."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    video = models.OneToOneField(Video, on_delete=models.CASCADE, related_name='incident_report')
    notes = EncryptedTextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def to_dict(self) -> dict:
        return {
            'id': str(self.id),
            'notes': self.notes,
            'created_at': self.created_at.isoformat(),
            'updated_at': self.updated_at.isoformat(),
        }


class OtherParty(models.Model):
    """Details of the other driver or vehicle, as the owner obtained them --
    exchanged at the scene, or from the police report or an insurer.

    Every field is encrypted. The owner types these in; nothing here is looked
    up automatically.
    """

    FIELDS = (
        'name', 'phone', 'email', 'address', 'drivers_license',
        'vehicle_plate', 'vehicle_description', 'insurer', 'policy_number',
        'claim_number', 'police_report_number', 'notes',
    )
    MAX_LENGTH = 2000

    report = models.OneToOneField(IncidentReport, on_delete=models.CASCADE, related_name='other_party')
    name = EncryptedTextField(blank=True, default='')
    phone = EncryptedTextField(blank=True, default='')
    email = EncryptedTextField(blank=True, default='')
    address = EncryptedTextField(blank=True, default='')
    drivers_license = EncryptedTextField(blank=True, default='')
    vehicle_plate = EncryptedTextField(blank=True, default='')
    vehicle_description = EncryptedTextField(blank=True, default='')
    insurer = EncryptedTextField(blank=True, default='')
    policy_number = EncryptedTextField(blank=True, default='')
    claim_number = EncryptedTextField(blank=True, default='')
    police_report_number = EncryptedTextField(blank=True, default='')
    notes = EncryptedTextField(blank=True, default='')
    updated_at = models.DateTimeField(auto_now=True)

    def to_dict(self) -> dict:
        data = {field: getattr(self, field) for field in self.FIELDS}
        data['updated_at'] = self.updated_at.isoformat()
        return data


class EvidenceArtifact(models.Model):
    """A file derived from the video -- a frame, a crop, a contact sheet.

    Stored in the private evidence bucket and served only through short-lived
    signed URLs. Keyed to the video rather than the report because the worker
    produces these whether or not the owner has opened a report yet.
    """

    KIND_CHOICES = (
        ('contact_sheet', 'Contact sheet'),
        ('frame', 'Frame'),
        ('burst', 'Burst frame'),
        ('vehicle_crop', 'Vehicle crop'),
        ('plate_crop', 'Plate crop'),
        ('text_crop', 'Text crop'),
        ('photo', 'Supplementary photo'),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    video = models.ForeignKey(Video, on_delete=models.CASCADE, related_name='evidence_artifacts')
    # Which analysis attempt produced it. Earlier runs' images are kept, not
    # replaced -- evidence is not deleted because a newer analyzer ran.
    run = models.ForeignKey(
        AnalysisRun, on_delete=models.SET_NULL, null=True, blank=True, related_name='evidence_artifacts')
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    storage_path = models.CharField(max_length=512)
    content_type = models.CharField(max_length=100, default='image/jpeg')
    sha256 = models.CharField(max_length=64)
    t_seconds = models.FloatField(null=True, blank=True, help_text='Position in the video, if any')
    bbox = models.JSONField(null=True, blank=True, help_text='[x, y, w, h] in source pixels, if a crop')
    width = models.IntegerField(default=0)
    height = models.IntegerField(default=0)
    label = models.CharField(max_length=255, blank=True, default='')
    analyzer_version = models.CharField(max_length=50, blank=True, default='')
    # For an owner's photo: the uploaded file's name, a browser-viewable JPEG
    # beside the untouched original (HEIC does not display), and what was
    # read from it -- EXIF on upload, text once a worker has looked.
    original_filename = models.CharField(max_length=255, blank=True, default='')
    preview_path = models.CharField(max_length=512, blank=True, default='')
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['t_seconds', 'created_at']


class PlateReading(models.Model):
    """Plates read from the clip because its owner asked, or the request for it.

    Apart from EvidenceArtifact on purpose: a reading is a lead and not
    evidence, so it is in neither the artifacts nor the evidence package. See
    apps.incidents.plate_readings, which is the only place that changes a row.
    """

    STATUS_CHOICES = (
        ('', 'Not asked for'),
        ('pending', 'Waiting'),
        ('processing', 'Being read'),
        ('done', 'Done'),
        ('failed', 'Failed'),
    )

    video = models.OneToOneField(Video, on_delete=models.CASCADE, related_name='plate_reading')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, blank=True, default='', db_index=True)
    requested_by = models.CharField(max_length=255, blank=True, default='')
    requested_at = models.DateTimeField(null=True, blank=True)
    # New for each claim, so a worker that lost its claim cannot hand in a result.
    claim_id = models.UUIDField(null=True, blank=True)
    claimed_by = models.CharField(max_length=255, blank=True, default='')
    claimed_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    error = models.CharField(max_length=20, blank=True, default='', help_text='A fixed code, never free text')
    # JSON with the plates and their times. Loading it needs the encryption key.
    result = EncryptedTextField(blank=True, default='')
    # Every picture that may be in the evidence bucket, readable without the key
    # so that a purge can always remove them.
    pictures = models.JSONField(default=list, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)


class IncidentAccessLog(models.Model):
    """Who read or changed a video's incident data, and when.

    Written on every access, including by admins -- the point is that nobody,
    the operator included, reads another driver's details unrecorded.
    """

    ACTION_CHOICES = (
        ('view', 'Viewed'),
        ('update', 'Updated'),
        # A download of everything, other party included: the access that
        # matters most, so it is named rather than folded into 'view'.
        ('export', 'Exported'),
        # An owner's photo removed from the report. Named so the log shows it:
        # the photo's fingerprint is gone with it, and this is the trace.
        ('delete', 'Deleted a photo'),
    )

    video = models.ForeignKey(Video, on_delete=models.CASCADE, related_name='incident_access_log')
    clerk_user_id = models.CharField(max_length=255)
    action = models.CharField(max_length=10, choices=ACTION_CHOICES)
    as_admin = models.BooleanField(default=False)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-at']
        indexes = [models.Index(fields=['video', '-at'])]

    def to_dict(self) -> dict:
        return {
            'clerk_user_id': self.clerk_user_id,
            'action': self.action,
            'as_admin': self.as_admin,
            'at': self.at.isoformat(),
        }


class MomentLabel(models.Model):
    """A person's verdict on one candidate moment: was it the incident?

    The moment thresholds were set from one confirmed incident and one
    reviewer's reading of the rest. Every verdict given on a real report is a
    labelled example to tune them against instead. Kept per analyzer version,
    because a moment is a claim a particular version made; the signals it had
    are copied in, so a label still says what it was judging after re-analysis
    replaces the moments on the evidence record.
    """

    VERDICT_CHOICES = (
        ('incident', 'This is the incident'),
        ('not_incident', 'Not an incident'),
    )

    video = models.ForeignKey(Video, on_delete=models.CASCADE, related_name='moment_labels')
    t_seconds = models.FloatField()
    analyzer_version = models.CharField(max_length=50, blank=True, default='')
    verdict = models.CharField(max_length=20, choices=VERDICT_CHOICES)
    # 'moment' or 'possible': which list the analyzer put it in.
    listed_as = models.CharField(max_length=10, default='moment')
    score = models.FloatField(null=True, blank=True)
    signals = models.JSONField(default=dict, blank=True)
    labelled_by = models.CharField(max_length=255)
    labelled_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['video', 't_seconds']
        constraints = [
            models.UniqueConstraint(fields=['video', 't_seconds', 'analyzer_version'], name='one_label_per_moment'),
        ]

    def to_dict(self) -> dict:
        return {
            't_seconds': self.t_seconds,
            'analyzer_version': self.analyzer_version,
            'verdict': self.verdict,
            'listed_as': self.listed_as,
            'labelled_by': self.labelled_by,
            'labelled_at': self.labelled_at.isoformat(),
        }
