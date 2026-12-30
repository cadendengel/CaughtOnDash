"""Make the copy of a clip that visitors watch, and its still picture.

    python visitor_copy.py <video> --output copy.mp4 --poster copy.jpg [--max-bytes N]
                           [--mute-voices | --mute '[[start, end], ...]']
    python visitor_copy.py --check

The copy holds one picture track and at most one sound track, and nothing
else the camera wrote: no position, camera name, extra track or timestamp.
Everything is encoded again, because data can also sit inside the video stream
itself, where a plain stream copy would keep it. Before the copy is handed
over, its boxes are compared with a list of the ones a player needs: an
unknown one fails the step rather than being published.

This is the one place where the copy is made. A later change to what visitors
see or hear belongs in PICTURE_FILTERS or SOUND_FILTERS; the still is taken
from the finished copy, so it follows by itself.

With --mute-voices the parts where people talk (voices.py) are silent in the
copy, with --mute the parts given, in seconds. The finished copy is decoded
again to check that they are. The uploaded video is only read.

It is separate from analyze.py on purpose: it needs none of its packages, only
--mute-voices needs torch and silero-vad, and a clip gets its copy whether or
not it is ever analyzed. ffmpeg comes from the
imageio-ffmpeg package and runs as a program of its own. It is not put on
PATH, where moments.py and evidence.py would start to use it.

--check only says whether ffmpeg and the voice finder are there. Prints one
JSON line on success; its "muted" lists the silent parts. On failure it prints
the reason to stderr and exits with 1, with 3 when ffmpeg is not installed, or
with 4 when the voice finder is not.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
from array import array
from pathlib import Path

import voices

# What a stored file may weigh (MAX_UPLOAD_BYTES in the backend).
DEFAULT_MAX_BYTES = 50 * 1024 * 1024
# The part of the limit planned for, so that small overshoots still fit.
SIZE_MARGIN = 0.94
AUDIO_BITS_PER_SECOND = 160_000
# Above this a 1080p copy needs a higher H.264 level than older phones play.
MAX_VIDEO_BITS_PER_SECOND = 24_000_000
MIN_VIDEO_BITS_PER_SECOND = 100_000
# A copy whose length differs by more than this is not published.
MAX_LENGTH_DIFFERENCE_SECONDS = 0.5
DEFAULT_TIMEOUT_SECONDS = 1800

EXIT_FAILED = 1
EXIT_NO_FFMPEG = 3
EXIT_NO_VOICE_FINDER = 4

# Data that comes with the frames, such as HDR brightness, would be written into
# the copy in boxes that check_copy refuses. ffmpeg turns the picture before these
# filters run, so rotation is not lost. H.264 with 4:2:0 colour needs an even
# width and height.
PICTURE_FILTERS = ['sidedata=mode=delete', 'scale=trunc(iw/2)*2:trunc(ih/2)*2', 'format=yuv420p']
# Fills gaps and a late start with silence, so sound stays with the picture. It
# only gets sound from _one_format: ffmpeg starts its filters again when the
# sound changes format partway, and this one would then fill from 0 once more.
SOUND_FILTERS = ['aresample=async=1:first_pts=0']
# Added to the times in the file between two steps, which cannot hold one below 0.
SOUND_TIME_OFFSET = 10
# ffmpeg mutes whole sound frames, and at a low rate one can last 0.13 s: these
# are 10 ms.
MUTE_FRAME_SECONDS = 0.01
MUTE_FRAMES = ['aresample=48000', 'asetnsamples=n=480:p=0']
# ffmpeg refuses an expression that adds up more than 100 terms, so a long list
# of parts is spread over several filters.
MUTE_PARTS_PER_FILTER = 50
# AAC smears a sound a little into the silence beside it.
MUTE_EDGE_SECONDS = 0.05
MUTE_MAX_LEVEL = 0.001

# Only a local file in a common video container is opened: a playlist could
# name other files or addresses to read.
INPUT_LIMITS = [
    '-protocol_whitelist', 'file',
    '-format_whitelist', 'mov,matroska,avi,mpegts,mpeg,asf,flv,mjpeg',
]

# Boxes that hold other boxes, and how many bytes come before the first.
_CONTAINER_BOXES = {
    b'moov': 0, b'trak': 0, b'edts': 0, b'mdia': 0, b'minf': 0, b'dinf': 0, b'stbl': 0, b'udta': 0,
    b'stsd': 8, b'dref': 8, b'meta': 4, b'avc1': 78, b'mp4a': 28,
}
_PLAIN_BOXES = {
    b'ftyp', b'free', b'mdat', b'mvhd', b'tkhd', b'elst', b'mdhd', b'hdlr', b'vmhd', b'smhd', b'url ',
    b'stts', b'ctts', b'stss', b'stsc', b'stsz', b'stco', b'co64', b'sgpd', b'sbgp', b'sdtp',
    b'avcC', b'esds', b'pasp', b'colr', b'btrt', b'ilst',
}
# These carry their contents in the clear, so they must be empty or zero.
_EMPTY_BOXES = {b'free', b'ilst'}


class CopyError(Exception):
    """The copy could not be made, or holds something it must not."""


class NoFfmpeg(CopyError):
    """imageio-ffmpeg, or the ffmpeg program in it, is not installed."""


def ffmpeg_path() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError) as exc:
        raise NoFfmpeg('ffmpeg is not installed: pip install -r requirements.txt') from exc


def _run_bytes(arguments: list[str], timeout: float) -> bytes:
    """Run ffmpeg and return its stdout; CopyError when it fails."""
    # Below normal priority: an analysis may be running on this PC.
    flags = 0
    if os.name == 'nt':
        flags = subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW
    command = [ffmpeg_path(), '-hide_banner', '-nostdin', '-loglevel', 'error', *arguments]
    try:
        done = subprocess.run(command, capture_output=True, timeout=timeout, check=False, creationflags=flags)
    except subprocess.TimeoutExpired as exc:
        raise CopyError(f'ffmpeg did not finish within {timeout:.0f} seconds') from exc
    except OSError as exc:
        raise NoFfmpeg(f'ffmpeg could not be started: {exc}') from exc
    if done.returncode != 0:
        lines = done.stderr.decode('utf-8', 'replace').strip().splitlines()
        raise CopyError(f'ffmpeg failed: {lines[-1][:300] if lines else done.returncode}')
    return done.stdout


def _run(arguments: list[str], timeout: float) -> str:
    return _run_bytes(arguments, timeout).decode('utf-8', 'replace')


def played_seconds(path: Path, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> float:
    """How long the first picture and sound track last, read from their packets.

    The length in a file's header is not used: it can be missing, and it
    counts data tracks, which may run longer than the picture. Packets are
    stored out of order, so the end is the latest one shown, not the last one.
    """
    out = _run([
        *INPUT_LIMITS, '-i', str(path), '-map', '0:V:0', '-map', '0:a:0?', '-c', 'copy', '-f', 'framecrc', '-',
    ], timeout)
    units = {}
    end = 0.0
    for line in out.splitlines():
        unit = re.match(r'#tb (\d+): (\d+)/(\d+)', line)
        if unit:
            units[unit[1]] = int(unit[2]) / int(unit[3])
        elif line[:1].isdigit():
            track, _decoded, shown, length = (part.strip() for part in line.split(',')[:4])
            end = max(end, (int(shown) + int(length)) * units[track])
    if end <= 0:
        raise CopyError('the length of the video could not be read')
    return end


def has_sound(path: Path, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> bool:
    out = _run([
        *INPUT_LIMITS, '-i', str(path), '-map', '0:V:0', '-map', '0:a:0?', '-c', 'copy', '-t', '0.1',
        '-f', 'framecrc', '-',
    ], timeout)
    return re.search(r'^#media_type \d+: audio', out, re.MULTILINE) is not None


def _one_format(path: Path, folder: str, channels: int, rate: int, timeout: float) -> list[str]:
    """Decode the sound into one format, its times kept; returns the arguments that open the result.

    A file can change its channels or rate partway, for example when two
    recordings were joined.

    The picture is read along and thrown away: without it ffmpeg would count
    the time of some files from the first sound instead of the first picture.
    """
    decoded = str(Path(folder) / 'sound.nut')
    _run([
        '-y', *INPUT_LIMITS, '-i', str(path),
        '-map', '0:a:0', '-ac', str(channels), '-ar', str(rate), '-c:a', 'pcm_f32le', '-map_metadata', '-1',
        '-output_ts_offset', str(SOUND_TIME_OFFSET), '-f', 'nut', decoded,
        '-map', '0:V:0', '-c', 'copy', '-f', 'null', '-',
    ], timeout)
    return ['-copyts', '-itsoffset', str(-SOUND_TIME_OFFSET), '-protocol_whitelist', 'file', '-f', 'nut', '-i', decoded]


def read_sound(path: Path, timeout: float = DEFAULT_TIMEOUT_SECONDS, scratch: Path | None = None) -> array:
    """The sound as mono samples at voices.RATE, on the time scale of the copy.

    A temporary file is written in `scratch`, or in the system's folder for them.
    """
    samples = array('f')
    with tempfile.TemporaryDirectory(dir=scratch) as folder:
        samples.frombytes(_run_bytes([
            *_one_format(path, folder, 1, voices.RATE, timeout), '-af', ','.join(SOUND_FILTERS),
            '-ac', '1', '-ar', str(voices.RATE), '-f', 'f32le', '-',
        ], timeout))
    return samples


def _read_sound_in_order(path: Path, timeout: float) -> array:
    """The sound of a finished copy, one packet after the other, whatever their times say.

    Browsers play it like this, so sound whose times overlap is heard later
    than read_sound puts it.
    """
    samples = array('f')
    samples.frombytes(_run_bytes([
        *INPUT_LIMITS, '-i', str(path), '-map', '0:a:0', '-ac', '1', '-ar', str(voices.RATE), '-f', 'f32le', '-',
    ], timeout))
    return samples


def _mute_filters(muted: list) -> list[str]:
    if not muted:
        return []
    inside = [f'between(t,{start - MUTE_FRAME_SECONDS:.3f},{end:.3f})' for start, end in muted]
    return [*MUTE_FRAMES, *(
        f"volume=0:enable='{'+'.join(inside[at:at + MUTE_PARTS_PER_FILTER])}'"
        for at in range(0, len(inside), MUTE_PARTS_PER_FILTER))]


def check_muted(path: Path, muted: list, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> None:
    """Raise CopyError if any of the parts can be heard in the finished copy."""
    if not muted or not has_sound(path, timeout):
        return
    for samples in (read_sound(path, timeout, path.parent), _read_sound_in_order(path, timeout)):
        for start, end in muted:
            part = samples[int((start + MUTE_EDGE_SECONDS) * voices.RATE):
                           max(0, int((end - MUTE_EDGE_SECONDS) * voices.RATE))]
            if part and max(max(part), -min(part)) > MUTE_MAX_LEVEL:
                raise CopyError(f'the copy is not silent from {start:.2f} to {end:.2f} s')


def _bits_per_second(max_bytes: int, seconds: float) -> int:
    """The highest video rate at which a clip of this length fits max_bytes."""
    room = max_bytes * 8 * SIZE_MARGIN / max(seconds, 1.0) - AUDIO_BITS_PER_SECOND
    return int(max(MIN_VIDEO_BITS_PER_SECOND, min(room, MAX_VIDEO_BITS_PER_SECOND)))


def _encode(source: Path, output: Path, video_rate: int, timeout: float, muted: list) -> None:
    # Beside the copy, which the worker clears even after a run it had to stop.
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        # Finished sound without a header: it starts at 0 and has no gaps.
        ready, sound = str(Path(folder) / 'sound.f32'), ['-f', 'f32le', '-ar', '48000', '-ac', '2']
        opened, first, mapped = [], [], []
        if has_sound(source, timeout):
            _run([*_one_format(source, folder, 2, 48000, timeout),
                  '-af', ','.join([*SOUND_FILTERS, *_mute_filters(muted)]), *sound, ready], timeout)
            opened = [*sound, '-i', ready]
            # The video's own sound is read along and thrown away, as in _one_format.
            first = ['-map', '0:a:0', '-c', 'copy', '-f', 'null', '-']
            mapped = ['-map', '1:a:0', '-c:a', 'aac', '-b:a', str(AUDIO_BITS_PER_SECOND)]
        _run([
            '-y', *INPUT_LIMITS, '-i', str(source), *opened, *first,
            # 0:V leaves out cover pictures, which some files list as video.
            '-map', '0:V:0', *mapped, '-dn', '-sn',
            '-map_metadata', '-1', '-map_metadata:s', '-1', '-map_chapters', '-1',
            '-vf', ','.join(PICTURE_FILTERS), '-fps_mode', 'passthrough',
            '-c:v', 'libx264', '-preset', 'medium', '-crf', '20',
            '-maxrate', str(video_rate), '-bufsize', str(video_rate * 2),
            # No captions, and no SEI units: free text lives there.
            '-a53cc', '0', '-bsf:v', 'filter_units=remove_types=6',
            '-fflags', '+bitexact', '-flags:v', '+bitexact', '-flags:a', '+bitexact',
            '-write_tmcd', '0', '-movflags', '+faststart', '-f', 'mp4', str(output),
        ], timeout)


def _still(copy: Path, poster: Path, seconds: float, timeout: float) -> None:
    _run([
        '-y', '-ss', f'{min(1.0, seconds / 2):.3f}', '-i', str(copy), '-map', '0:v:0', '-frames:v', '1',
        '-vf', "scale='min(1280,iw)':-2", '-q:v', '3', '-map_metadata', '-1',
        '-fflags', '+bitexact', '-flags:v', '+bitexact', '-f', 'image2', '-update', '1', str(poster),
    ], timeout)


def _boxes(data: memoryview, start: int, end: int):
    """(type, first content byte, end) for each box between start and end."""
    while start < end:
        if end - start < 8:
            raise CopyError('the copy has a damaged box')
        size, kind = struct.unpack_from('>I4s', data, start)
        header = 8
        if size == 1:
            if end - start < 16:
                raise CopyError('the copy has a damaged box')
            size, header = struct.unpack_from('>Q', data, start + 8)[0], 16
        if size < header or start + size > end:
            raise CopyError('the copy has a damaged box')
        yield bytes(kind), start + header, start + size
        start += size


def check_copy(path: Path) -> None:
    """Raise CopyError if the MP4 holds anything beyond what a player needs."""
    data = memoryview(path.read_bytes())
    tracks: list[bytes] = []

    def walk(start: int, end: int, parent: bytes) -> None:
        for kind, first, last in _boxes(data, start, end):
            if kind in _CONTAINER_BOXES:
                walk(first + _CONTAINER_BOXES[kind], last, kind)
                continue
            if kind not in _PLAIN_BOXES:
                raise CopyError(f'the copy holds an unexpected box: {kind!r}')
            if kind in _EMPTY_BOXES and any(data[first:last]):
                raise CopyError(f'the copy holds data in its {kind.decode()} box')
            if kind in (b'mvhd', b'tkhd', b'mdhd'):
                # Version 1 uses 8 bytes for each of the two times.
                if any(data[first + 4:first + (20 if data[first] == 1 else 12)]):
                    raise CopyError('the copy holds a date')
            if kind == b'hdlr' and parent == b'mdia':
                tracks.append(bytes(data[first + 8:first + 12]))

    walk(0, len(data), b'')
    if sorted(tracks) not in ([b'vide'], [b'soun', b'vide']):
        raise CopyError(f'the copy has unexpected tracks: {tracks}')


def check_still(path: Path) -> None:
    """Raise CopyError if the JPEG has a comment or an application segment other than JFIF."""
    data = path.read_bytes()
    if data[:2] != b'\xff\xd8':
        raise CopyError('the still is not a JPEG')
    at = 2
    while at + 4 <= len(data) and data[at] == 0xFF:
        marker = data[at + 1]
        if marker == 0xDA:  # the picture itself starts here
            return
        if marker == 0xFE or (0xE0 <= marker <= 0xEF and data[at + 4:at + 9] != b'JFIF\0'):
            raise CopyError('the still holds data beside the picture')
        at += 2 + struct.unpack_from('>H', data, at + 2)[0]
    raise CopyError('the still is damaged')


def make_copy(source: Path, output: Path, poster: Path, max_bytes: int = DEFAULT_MAX_BYTES,
              timeout: float = DEFAULT_TIMEOUT_SECONDS, mute: list | tuple = (), find_voices: bool = False) -> dict:
    """Write the visitor's copy and its still. Neither is left behind on failure.

    Silent in the copy are the parts in `mute`, or with find_voices those
    where people talk.
    """
    try:
        muted = [list(part) for part in mute]
        if find_voices:
            muted = voices.find(read_sound(source, timeout, output.parent)) if has_sound(source, timeout) else []
        seconds = played_seconds(source, timeout)
        rate = _bits_per_second(max_bytes, seconds)
        _encode(source, output, rate, timeout, muted)
        size = output.stat().st_size
        if size > max_bytes:
            _encode(source, output, int(rate * max_bytes / size * 0.9), timeout, muted)
            size = output.stat().st_size
            if size > max_bytes:
                raise CopyError(f'the copy is {size} bytes, over the limit of {max_bytes}')
        check_copy(output)
        check_muted(output, muted, timeout)
        copy_seconds = played_seconds(output, timeout)
        if abs(copy_seconds - seconds) > MAX_LENGTH_DIFFERENCE_SECONDS:
            raise CopyError(f'the copy lasts {copy_seconds:.2f} s and the video {seconds:.2f} s')
        _still(output, poster, copy_seconds, timeout)
        check_still(poster)
    except BaseException:
        output.unlink(missing_ok=True)
        poster.unlink(missing_ok=True)
        raise
    return {'size_bytes': size, 'duration_seconds': round(copy_seconds, 3), 'source_seconds': round(seconds, 3),
            'muted': muted}


def _parts(text: str) -> list[list[float]]:
    """The value of --mute."""
    try:
        parts = [[float(start), float(end)] for start, end in json.loads(text)]
    except (TypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError('a list of [start, end] is needed') from exc
    if not all(math.isfinite(end) and 0 <= start < end for start, end in parts):
        raise argparse.ArgumentTypeError('each part must start at 0 or later and end after its start')
    return parts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Make the copy of a video that visitors watch.')
    parser.add_argument('video', type=Path, nargs='?')
    parser.add_argument('--check', action='store_true', help='only check that ffmpeg and the voice finder work')
    parser.add_argument('--output', type=Path, help='where to write the MP4')
    parser.add_argument('--poster', type=Path, help='where to write the still (JPEG)')
    parser.add_argument('--max-bytes', type=int, default=DEFAULT_MAX_BYTES)
    which = parser.add_mutually_exclusive_group()
    which.add_argument('--mute-voices', action='store_true', help='make the parts silent where people talk')
    which.add_argument('--mute', type=_parts, default=[], help='make these parts silent: [[start, end], ...]')
    parser.add_argument('--timeout', type=float, default=DEFAULT_TIMEOUT_SECONDS, help='seconds for each ffmpeg run')
    args = parser.parse_args(argv)

    if not args.check:
        if not (args.video and args.output and args.poster):
            parser.error('a video, --output and --poster are needed')
        if args.video.resolve() in (args.output.resolve(), args.poster.resolve()):
            parser.error('the copy must not replace the video')
    try:
        if args.check:
            _run(['-version'], 60)
            voices.load()
            return 0
        result = make_copy(args.video, args.output, args.poster, args.max_bytes, args.timeout,
                           mute=args.mute, find_voices=args.mute_voices)
    except NoFfmpeg as exc:
        print(exc, file=sys.stderr)
        return EXIT_NO_FFMPEG
    except voices.NoVoiceFinder as exc:
        print(exc, file=sys.stderr)
        return EXIT_NO_VOICE_FINDER
    except (CopyError, OSError) as exc:
        print(exc, file=sys.stderr)
        return EXIT_FAILED
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    sys.exit(main())
