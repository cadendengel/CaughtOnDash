"""Supabase Storage helper functions.

This module uploads files to Supabase Storage using the service_role key
from the environment. It returns public playback URLs for uploaded objects.
"""
from __future__ import annotations

import hashlib
import os
from io import BytesIO
from typing import Tuple
from urllib.parse import quote

import requests
from urllib3.filepost import encode_multipart_formdata

SUPABASE_URL = os.getenv('SUPABASE_URL')
SUPABASE_SERVICE_KEY = os.getenv('SUPABASE_SERVICE_KEY') or os.getenv('SUPABASE_SERVICE_ROLE_KEY')
SUPABASE_BUCKET = os.getenv('SUPABASE_BUCKET', 'videos')
SUPABASE_PROJECT_REF = SUPABASE_URL.rstrip('/').split('://', 1)[-1].split('.', 1)[0] if SUPABASE_URL else ''

# (connect, read) seconds, so a stalled Supabase call cannot hold a thread forever.
UPLOAD_TIMEOUT = (5, 120)
SIGN_TIMEOUT = (5, 15)


def _base_url() -> str:
    """The Supabase project URL without a trailing slash. Read at call time, never cached."""
    if not SUPABASE_URL:
        raise RuntimeError('SUPABASE_URL is not configured')
    return SUPABASE_URL.rstrip('/')


def _auth_headers() -> dict[str, str]:
    """A new Authorization header dict for the service key. Read at call time, never cached."""
    if SUPABASE_SERVICE_KEY is None:
        raise RuntimeError('SUPABASE_SERVICE_KEY is not configured')
    return {'Authorization': f'Bearer {SUPABASE_SERVICE_KEY}'}


def _encode_path(object_path: str) -> str:
    """Percent-encode each '/'-separated part of an object path."""
    return '/'.join(quote(part, safe='') for part in object_path.split('/'))


def _storage_upload_endpoint(bucket: str, object_path: str) -> str:
    return f"{_base_url()}/storage/v1/object/{bucket}/{_encode_path(object_path)}"


def _upload_body(object_path: str, data: bytes, content_type: str | None) -> tuple[BytesIO, str]:
    """The multipart body as a file object, and its Content-Type header.

    urllib3 applies the connect timeout while it sends a request body. A file
    object is sent in small blocks, each with its own allowance; passed as
    `files=`, the whole video would have to be sent within those 5 seconds.
    """
    body, header = encode_multipart_formdata(
        {'file': (object_path, data, content_type or 'application/octet-stream')}
    )
    return BytesIO(body), header


def public_object_url(bucket: str, object_path: str) -> str:
    """Return the public URL for an object in a public bucket."""
    return f"{_base_url()}/storage/v1/object/public/{bucket}/{object_path}"


def upload_bytes_to_supabase(object_path: str, data: bytes, content_type: str | None = None) -> str:
    """Upload bytes to the configured Supabase bucket and return the public URL.

    object_path: path inside bucket, e.g. 'videos/<uuid>/file.mp4'
    """
    headers = _auth_headers()

    endpoint = _storage_upload_endpoint(SUPABASE_BUCKET, object_path)
    body, body_type = _upload_body(object_path, data, content_type)
    headers['Content-Type'] = body_type

    resp = requests.post(endpoint, headers=headers, data=body, timeout=UPLOAD_TIMEOUT)
    try:
        resp.raise_for_status()
    except Exception as exc:
        raise RuntimeError(
            f'Failed uploading to Supabase Storage bucket "{SUPABASE_BUCKET}" '
            f'for project "{SUPABASE_PROJECT_REF}": '
            f'{resp.status_code} {resp.text}'
        ) from exc

    return public_object_url(SUPABASE_BUCKET, object_path)


# Private evidence bucket. Separate from SUPABASE_BUCKET, which is public: frames
# and crops of other people's vehicles must not be one guessable URL away. The
# bucket has to be created as *private* in Supabase; objects in it are only
# reachable through the signed URLs below.
SUPABASE_EVIDENCE_BUCKET = os.getenv('SUPABASE_EVIDENCE_BUCKET', 'evidence')

# Long enough to view a report and open its images, short enough that a link
# copied out of the page stops working the same day.
SIGNED_URL_SECONDS = 15 * 60

# Private and unlisted videos live in a private bucket too. It defaults to the
# evidence bucket so no new bucket is needed; video paths start with 'videos/'
# and cannot collide with evidence paths, which start with a video UUID.
SUPABASE_PRIVATE_VIDEO_BUCKET = os.getenv('SUPABASE_PRIVATE_VIDEO_BUCKET') or SUPABASE_EVIDENCE_BUCKET

# Longer than evidence links: a clip opened near expiry must still play and seek.
VIDEO_SIGNED_URL_SECONDS = 60 * 60


def upload_private_bytes(
    object_path: str, data: bytes, content_type: str | None = None, *, bucket: str | None = None,
) -> str:
    """Upload to a private bucket (the evidence bucket by default). Returns the object path, not a URL.

    There is no lasting URL to return: callers store the path and sign it at
    read time.
    """
    bucket = bucket or SUPABASE_EVIDENCE_BUCKET
    headers = _auth_headers()

    body, body_type = _upload_body(object_path, data, content_type)
    headers['Content-Type'] = body_type
    resp = requests.post(
        _storage_upload_endpoint(bucket, object_path),
        headers=headers,
        data=body,
        timeout=UPLOAD_TIMEOUT,
    )
    if not resp.ok:
        raise RuntimeError(
            f'Failed uploading to private bucket "{bucket}": '
            f'{resp.status_code} {resp.text}'
        )
    return object_path


def signed_object_url(object_path: str, expires_in: int = SIGNED_URL_SECONDS, *, bucket: str | None = None) -> str:
    """A time-limited URL for one object in a private bucket (the evidence bucket by default)."""
    bucket = bucket or SUPABASE_EVIDENCE_BUCKET
    base = _base_url()
    headers = _auth_headers()

    resp = requests.post(
        f"{base}/storage/v1/object/sign/{bucket}/{_encode_path(object_path)}",
        headers=headers,
        json={'expiresIn': expires_in},
        timeout=SIGN_TIMEOUT,
    )
    if not resp.ok:
        raise RuntimeError(f'Could not sign {object_path}: {resp.status_code} {resp.text}')

    # Supabase answers with a path relative to /storage/v1.
    return f"{base}/storage/v1{resp.json()['signedURL']}"


def delete_private_objects(object_paths: list[str], *, bucket: str | None = None) -> None:
    """Remove objects from a private bucket (the evidence bucket by default). Raises on failure.

    Supabase deletes by prefix list in one call; an object that is already
    gone is not an error.
    """
    bucket = bucket or SUPABASE_EVIDENCE_BUCKET
    paths = [path for path in object_paths if path]
    if not paths:
        return
    base = _base_url()
    headers = _auth_headers()

    resp = requests.delete(
        f"{base}/storage/v1/object/{bucket}",
        headers=headers,
        json={'prefixes': paths},
        timeout=60,
    )
    if not resp.ok:
        raise RuntimeError(f'Could not delete {len(paths)} object(s): {resp.status_code} {resp.text}')


def signed_object_urls(object_paths: list[str], *, bucket: str, expires_in: int) -> dict[str, str]:
    """Sign many objects of one bucket in a single request.

    Returns {path: full signed URL} for each path Supabase signed; a path it
    answered with an error for is left out. Blank paths are skipped, and no
    paths means no request.
    """
    paths = [path for path in object_paths if path]
    if not paths:
        return {}
    base = _base_url()
    headers = _auth_headers()

    resp = requests.post(
        f"{base}/storage/v1/object/sign/{bucket}",
        headers=headers,
        json={'expiresIn': expires_in, 'paths': paths},
        timeout=30,
    )
    if not resp.ok:
        raise RuntimeError(f'Could not sign {len(paths)} object(s): {resp.status_code} {resp.text}')

    signed = {}
    for entry in resp.json() or []:
        if not isinstance(entry, dict):
            continue
        path, url = entry.get('path'), entry.get('signedURL')
        if path and url and not entry.get('error'):
            # Like the single sign, signedURL is relative to /storage/v1.
            signed[path] = f"{base}/storage/v1{url}"
    return signed


def move_object(source_bucket: str, source_path: str, destination_bucket: str, destination_path: str) -> None:
    """Move one object, possibly into another bucket. Raises on failure."""
    base = _base_url()
    headers = _auth_headers()

    resp = requests.post(
        f"{base}/storage/v1/object/move",
        headers=headers,
        json={
            'bucketId': source_bucket,
            'sourceKey': source_path,
            'destinationBucket': destination_bucket,
            'destinationKey': destination_path,
        },
        timeout=120,
    )
    if not resp.ok:
        raise RuntimeError(
            f'Could not move {source_bucket}/{source_path} to {destination_bucket}/{destination_path}: '
            f'{resp.status_code} {resp.text}'
        )


def copy_object(source_bucket: str, source_path: str, destination_bucket: str, destination_path: str) -> None:
    """Copy one object, possibly into another bucket; the source stays. Raises on failure."""
    base = _base_url()
    headers = _auth_headers()

    resp = requests.post(
        f"{base}/storage/v1/object/copy",
        headers=headers,
        json={
            'bucketId': source_bucket,
            'sourceKey': source_path,
            'destinationBucket': destination_bucket,
            'destinationKey': destination_path,
        },
        timeout=120,
    )
    if not resp.ok:
        raise RuntimeError(
            f'Could not copy {source_bucket}/{source_path} to {destination_bucket}/{destination_path}: '
            f'{resp.status_code} {resp.text}'
        )


def private_object_sha256(object_path: str, *, bucket: str) -> str:
    """SHA-256 of an object in a private bucket, read in pieces and never held whole."""
    digest = hashlib.sha256()
    with requests.get(
        _storage_upload_endpoint(bucket, object_path), headers=_auth_headers(), timeout=60, stream=True,
    ) as resp:
        if not resp.ok:
            raise RuntimeError(f'Could not fetch {object_path}: {resp.status_code}')
        for piece in resp.iter_content(1024 * 1024):
            digest.update(piece)
    return digest.hexdigest()


def object_path_from_public_url(url: str, bucket: str) -> str:
    """The raw object path of a public URL in `bucket`, or '' for any other URL.

    The path is returned exactly as written after the bucket marker: not
    percent-decoded and not cut at '?' or '#'.
    """
    if not url or not bucket:
        return ''
    marker = f'/storage/v1/object/public/{bucket}/'
    url = str(url)
    if marker not in url:
        return ''
    prefix, path = url.split(marker, 1)
    if '?' in prefix or '#' in prefix:
        # The marker sits in a query or fragment, not in the URL's path.
        return ''
    # public_object_url writes the object path raw (not percent-encoded), so
    # everything after the marker is the object key as stored. Parsing it as
    # a URL would cut a name at '?' or '#' and turn a literal '%20' into a space.
    return path


def delete_public_objects(object_paths: list[str]) -> None:
    """Remove objects from the public video bucket (SUPABASE_BUCKET). Raises on failure.

    Same request shape as delete_private_objects: one call with a prefix list,
    and an object that is already gone is not an error.
    """
    paths = [path for path in object_paths if path]
    if not paths:
        return
    base = _base_url()
    headers = _auth_headers()

    resp = requests.delete(
        f"{base}/storage/v1/object/{SUPABASE_BUCKET}",
        headers=headers,
        json={'prefixes': paths},
        timeout=60,
    )
    if not resp.ok:
        raise RuntimeError(f'Could not delete {len(paths)} public object(s): {resp.status_code} {resp.text}')


def download_private_bytes(object_path: str) -> bytes:
    """Fetch one object from the private evidence bucket, server-side."""
    url = _storage_upload_endpoint(SUPABASE_EVIDENCE_BUCKET, object_path)
    headers = _auth_headers()

    resp = requests.get(
        url,
        headers=headers,
        timeout=60,
    )
    if not resp.ok:
        raise RuntimeError(f'Could not fetch {object_path}: {resp.status_code}')
    return resp.content
