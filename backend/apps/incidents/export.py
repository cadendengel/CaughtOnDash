"""The evidence package: one zip an insurer or the police can be handed.

Modelled on the 2026-09-26 case folder that worked by hand: a readable
summary, the images, and SHA-256 sums for every file, so each can be checked
against what the site recorded. The video itself is not included -- the
owner uploaded it and holds it -- but its fingerprint is, so it can be
matched, and the report says where the original should be preserved.

Every automated reading is labelled as one. The summary is a starting point
for a person, and says so.
"""

from __future__ import annotations

import hashlib
import json
import logging
import tempfile
import time
import zipfile
from datetime import datetime, timezone

from apps.incidents import report_pdf

logger = logging.getLogger(__name__)

# Packages up to this size stay in memory; larger ones roll over to disk.
SPOOL_MAX_BYTES = 8 * 1024 * 1024
# Artifacts are compressed in slices of this size (see _write_entry).
WRITE_CHUNK_BYTES = 1 << 20

DISCLAIMER = (
    'Automated readings -- moments, overlay values, text and plate candidates -- '
    'are produced by software and can be wrong. Each is listed with how it was '
    'obtained; check them against the images before relying on them.'
)

PDF_NAME = 'report.pdf'


def _fmt(value, suffix='') -> str:
    return f'{value}{suffix}' if value not in (None, '') else '--'


def _place(lat, lon) -> str:
    if lat is None or lon is None:
        return '--'
    return f'{abs(lat):.6f}{"N" if lat >= 0 else "S"} {abs(lon):.6f}{"E" if lon >= 0 else "W"}'


def _score(value) -> str:
    try:
        return f'{float(value):.2f}'
    except (TypeError, ValueError):
        return '--'


def _latest_attempt(payload: dict):
    attempts = [a.get('attempt_number') for a in payload.get('artifacts') or []
                if a.get('kind') != 'photo' and a.get('attempt_number') is not None]
    return max(attempts) if attempts else None


def _moment_rows(moments: list[dict]) -> list[str]:
    rows = ['| Video time | Dashcam clock | Speed | Position | Score | Why |', '|---|---|---|---|---|---|']
    for moment in moments:
        seen = moment.get('overlay') or {}
        speed = f"{seen['speed']} {seen.get('speed_unit', '')}".strip() if 'speed' in seen else '--'
        rows.append('| {t:.1f}s | {clock} | {speed} | {place} | {score} | {why} |'.format(
            t=moment.get('t_seconds', 0), clock=_fmt(seen.get('clock')), speed=speed,
            place=_place(seen.get('lat'), seen.get('lon')), score=_score(moment.get('score')),
            why='; '.join(moment.get('reasons') or []) or '--'))
    return rows


def _plate_line(plate: dict) -> str:
    doubts = ', '.join(f"position {u['index'] + 1} read {u['read']!r}, could be {'/'.join(u['could_be'])}"
                       for u in plate.get('uncertain') or [])
    return f"- Plate candidate `{plate.get('text')}` ({plate.get('reads')} reads)" + (f' -- {doubts}' if doubts else '')


def build_markdown(video, payload: dict, files: list[tuple[str, str]], generated_at: datetime) -> str:
    """The summary. `payload` is the incident report as the endpoint serves
    it; `files` is (zip path, sha256) for everything else in the package."""
    evidence = payload.get('evidence') or {}
    lines = [
        f'# Incident evidence -- {video.title}',
        '',
        f'Generated {generated_at.isoformat(timespec="seconds")} by CaughtOnDash.',
        '',
        f'> {DISCLAIMER}',
        '',
        '## Video',
        f'- Title: {video.title}',
        f'- Uploaded file: {_fmt(evidence.get("original_filename"))}',
        f'- SHA-256 at upload: `{_fmt(evidence.get("sha256"))}`',
        f'- Analysis custody check: {_fmt(evidence.get("custody_status"))}'
        + (f' (worker read `{evidence["worker_sha256"]}`)' if evidence.get('worker_sha256') else ''),
    ]
    for hint in (evidence.get('provenance') or {}).get('hints') or []:
        lines.append(f'- Note: {hint.get("message")}')

    moments = evidence.get('moments') or {}
    overlay = evidence.get('overlay') or {}
    lines += ['', '## Timeline']
    if overlay.get('clock'):
        lines.append(f"Dashcam clock at video start: {overlay['clock']['start']} "
                     f"(read from the overlay, time zone as the dashcam was set, +/-1 s).")
    if moments.get('moments'):
        lines += ['', '### Candidate moments', *_moment_rows(moments['moments'])]
    if moments.get('possible'):
        lines += ['', '### Weaker candidates', *_moment_rows(moments['possible'])]
    if not moments.get('moments') and not moments.get('possible'):
        lines.append('No candidate moments were found.' if moments.get('available') else
                     'Moments have not been analyzed for this video.')

    photos = [a for a in payload.get('artifacts') or [] if a.get('kind') == 'photo']
    if photos:
        lines += ['', '## Photos']
    for photo in photos:
        exif = (photo.get('metadata') or {}).get('exif') or {}
        gps = exif.get('gps') or {}
        device = exif.get('device') or {}
        lines += ['', f"### {photo.get('original_filename') or photo.get('id')}",
                  f"- SHA-256: `{photo.get('sha256')}`",
                  f"- Taken: {_fmt(exif.get('taken_at'))}",
                  f"- Position: {_place(gps.get('lat'), gps.get('lon'))}"
                  + (f" (+/-{gps['accuracy_m']} m)" if 'accuracy_m' in gps else ''),
                  f"- Facing: {_fmt(gps.get('heading_deg'), ' deg')}; moving {_fmt(gps.get('speed_kmh'), ' km/h')}",
                  f"- Camera: {' '.join(filter(None, [device.get('make'), device.get('model')])) or '--'}"
                  + (f", {exif['focal_length_35mm']} mm equivalent" if exif.get('focal_length_35mm') else '')]
        text = (photo.get('metadata') or {}).get('text') or {}
        for plate in text.get('plates') or []:
            lines.append(_plate_line(plate))
        for found in text.get('identifiers') or []:
            note = ' (may be truncated)' if found.get('may_be_truncated') else ''
            lines.append(f"- Read {found['kind']}: {found['value']}{note}")
        if text.get('legible'):
            lines.append('- Other text read: ' + ', '.join(text['legible']))

    other = payload.get('other_party') or {}
    filled = {k: v for k, v in other.items() if v and k != 'updated_at'}
    if filled:
        lines += ['', '## Other party (as entered by the owner)']
        lines += [f"- {key.replace('_', ' ').capitalize()}: {value}" for key, value in filled.items()]

    notes = (payload.get('report') or {}).get('notes')
    if notes:
        lines += ['', '## Owner notes', '', notes]

    lines += ['', '## Files', '', 'SHA-256 of every file in this package is in SHA256SUMS.txt.']
    latest = _latest_attempt(payload)
    if latest is not None:
        lines.append(f'Images from the latest analysis are in `images/attempt-{latest}/`; the timeline above '
                     f'describes that attempt. Folders for earlier attempts are kept as they were produced.')
    lines.append('')
    lines += [f'- `{path}` -- `{digest}`' for path, digest in files]
    return '\n'.join(lines) + '\n'


def _strip_urls(payload: dict) -> dict:
    """The payload without signed URLs: they expire, and would only mislead."""
    clean = json.loads(json.dumps(payload))
    for artifact in clean.get('artifacts') or []:
        artifact.pop('url', None)
        artifact.pop('original_url', None)
        artifact.pop('storage_path', None)
    clean.pop('access_log', None)
    return clean


def _write_entry(archive: zipfile.ZipFile, name: str, data: bytes) -> None:
    """Write one file into the zip in slices, so the compressed copy is never
    held whole beside the original (writestr would). Same date and mode as
    writestr sets."""
    info = zipfile.ZipInfo(name, date_time=time.localtime(time.time())[:6])
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o600 << 16
    with archive.open(info, 'w') as entry, memoryview(data) as view:
        for start in range(0, len(view), WRITE_CHUNK_BYTES):
            entry.write(view[start:start + WRITE_CHUNK_BYTES])


def build_zip(video, payload: dict, fetch, now: datetime | None = None, include=frozenset()
              ) -> tuple[tempfile.SpooledTemporaryFile, list[str]]:
    """The package as a file rewound to its start, and any files that could
    not be included. The caller closes the file.

    `fetch(storage_path) -> bytes` reads from the private bucket; it is a
    parameter so the package can be built and tested without storage. Each
    file goes into the zip as soon as it is fetched and checked, so about one
    file is in memory at a time; a package past SPOOL_MAX_BYTES is on disk.

    `include` holds what the owner ticked for report.pdf (report_pdf.CHOICES).
    It changes that file only; the rest of the package always has everything.
    """
    now = now or datetime.now(timezone.utc)
    out = tempfile.SpooledTemporaryFile(max_size=SPOOL_MAX_BYTES)
    try:
        missing = _write_package(out, video, payload, fetch, now, include)
        out.seek(0)
    except BaseException:
        out.close()
        raise
    return out, missing


def _write_package(out, video, payload: dict, fetch, now: datetime, include) -> list[str]:
    digests: list[tuple[str, str]] = []
    missing: list[str] = []
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as archive:
        stills = report_pdf.Stills(payload, _latest_attempt(payload), include)
        _write_artifacts(archive, payload, fetch, digests, missing, stills)

        # Before report.md, which says so when there is no PDF.
        pdf = _build_pdf(video, payload, stills, now)
        if pdf is not None:
            archive.writestr(PDF_NAME, pdf)
            digests.append((PDF_NAME, hashlib.sha256(pdf).hexdigest()))

        evidence = json.dumps(_strip_urls(payload), indent=2, sort_keys=True).encode()
        archive.writestr('evidence.json', evidence)
        digests.append(('evidence.json', hashlib.sha256(evidence).hexdigest()))

        report = build_markdown(video, payload, digests, now)
        left_out = [f'- `{name}` -- could not be fetched or no longer matched its recorded SHA-256' for name in missing]
        if pdf is None:
            left_out.append(f'- `{PDF_NAME}` -- the printable report could not be made this time')
        if left_out:
            report += '\n## Not included\n\n' + '\n'.join(left_out) + '\n'
        report_bytes = report.encode()
        archive.writestr('report.md', report_bytes)

        listed = [('report.md', hashlib.sha256(report_bytes).hexdigest()), *digests]
        archive.writestr('SHA256SUMS.txt', ''.join(f'{digest}  {name}\n' for name, digest in listed))
    return missing


def _build_pdf(video, payload: dict, stills: report_pdf.Stills, now: datetime) -> bytes | None:
    """report.pdf, or None: the package is still good without it."""
    try:
        return report_pdf.build_pdf(payload, stills, getattr(video, 'ai_summary', ''), now)
    except Exception as exc:   # its text can quote the report, so only the kind is logged
        said = (getattr(exc, 'stderr', None) or b'').decode('utf-8', 'replace').strip().splitlines()
        logger.warning('No report.pdf in this package: %s %s', type(exc).__name__,
                       said[-1].split(':')[0] if said else '')
        return None


def _write_artifacts(archive: zipfile.ZipFile, payload: dict, fetch, digests: list[tuple[str, str]],
                     missing: list[str], stills: report_pdf.Stills) -> None:
    for artifact in payload.get('artifacts') or []:
        path = artifact.get('storage_path')
        if not path:
            continue
        extension = path.rsplit('.', 1)[-1]
        # Images are grouped by the analysis attempt that made them: a re-run
        # produces a second burst and contact sheet, and mixed together the
        # two could not be told apart. Photos are the owner's, not a run's.
        if artifact.get('kind') == 'photo':
            folder = 'photos'
        elif artifact.get('attempt_number') is not None:
            folder = f"images/attempt-{artifact['attempt_number']}"
        else:
            folder = 'images'
        name = f"{folder}/{artifact.get('kind')}_{artifact.get('id')}.{extension}"
        try:
            data = fetch(path)
        except Exception:
            missing.append(name)
            continue
        digest = hashlib.sha256(data).hexdigest()
        if artifact.get('sha256') and digest != artifact['sha256']:
            # Not the file that was recorded: leave it out rather than ship it
            # under a fingerprint it does not match.
            del data
            missing.append(name)
            continue
        _write_entry(archive, name, data)
        stills.take(artifact, data)
        del data   # before the next fetch: one file in memory at a time
        digests.append((name, digest))
