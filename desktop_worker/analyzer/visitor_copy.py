"""Make the copy of a clip that visitors watch, and its still picture.

    python visitor_copy.py <video> --output copy.mp4 --poster copy.jpg [--max-bytes N]
                           [--mute-voices | --mute '[[start, end], ...]']
                           [--areas areas.json |
                            --find-areas areas.json --blur-python PYTHON --blur-models DIR]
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


With --areas the places in that list, as blur_areas.py writes it, are blurred
for as long as the list says. A list that cannot be read or drawn fails the
step: a copy without its blur is never left behind. The video is only read.
With --find-areas blur_areas.py looks for faces and plates first, in a small
temporary sample of the clip; they are written to that file and blurred.

It is separate from analyze.py on purpose: it needs none of its packages, only
--mute-voices needs torch and silero-vad, and a clip gets its copy whether or
not it is ever analyzed. ffmpeg comes from the
imageio-ffmpeg package and runs as a program of its own. It is not put on
PATH, where moments.py and evidence.py would start to use it.

--check only says whether ffmpeg and the voice finder are there. Prints one
JSON line on success; its "muted" lists the silent parts. On failure it prints
the reason to stderr and exits with 1, with 3 when ffmpeg is not installed, with
4 when the voice finder is not, or with 5 when the finder of faces and plates,
its packages or its models are not.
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
import threading
from array import array
from pathlib import Path
from typing import Iterable, Iterator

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
EXIT_NO_BLUR_TOOL = 5

# Runs with a Python of its own: its packages do not go together with the analyzer's.
FINDER_SCRIPT = Path(__file__).resolve().with_name('blur_areas.py')
FINDER_EXIT_NOT_INSTALLED = 3  # blur_areas.EXIT_NOT_INSTALLED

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

# The blur: the picture is reduced to this many cells along its longer side, and
# the listed areas show that. A plate 400 of 1920 pixels wide is under 7 cells.
BLUR_CELLS = 32
# The mask that says where to blur: one cell for this many pixels, and this many
# masks a second. An area is widened to whole cells and whole masks.
MASK_CELL = 8
MASKS_PER_SECOND = 10
# Frame times are rounded in the file, so an area counts for a moment longer.
MASK_TIME_MARGIN = 0.02

# The finder counts frames and trusts the frame rate in the header, so it gets
# samples at a steady rate on the copy's own clock: picture k is what the copy
# shows at k/5 s. tpad comes first, or the last sample repeats an older picture.
SAMPLE_FILTERS = ['tpad=stop_mode=clone:stop_duration=0.4', 'fps=5:round=up:start_time=0']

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


class NoBlurTool(CopyError):
    """The finder of faces and plates cannot run on this PC, whatever the clip."""


def ffmpeg_path() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError) as exc:
        raise NoFfmpeg('ffmpeg is not installed: pip install -r requirements.txt') from exc


def _process_flags() -> int:
    """Below normal priority: an analysis may be running on this PC."""
    if os.name == 'nt':
        return subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW
    return 0


def _run_bytes(arguments: list[str], timeout: float, feed: Iterable[bytes] | None = None) -> bytes:
    """Run ffmpeg and return its stdout; CopyError when it fails. `feed` is written to its stdin."""
    flags = _process_flags()
    command = [ffmpeg_path(), '-hide_banner', '-nostdin', '-loglevel', 'error', *arguments]
    try:
        if feed is None:
            done = subprocess.run(command, capture_output=True, timeout=timeout, check=False, creationflags=flags)
        else:
            done = _run_fed(command, timeout, flags, feed)
    except subprocess.TimeoutExpired as exc:
        raise CopyError(f'ffmpeg did not finish within {timeout:.0f} seconds') from exc
    except OSError as exc:
        raise NoFfmpeg(f'ffmpeg could not be started: {exc}') from exc
    if done.returncode != 0:
        lines = done.stderr.decode('utf-8', 'replace').strip().splitlines()
        raise CopyError(f'ffmpeg failed: {lines[-1][:300] if lines else done.returncode}')
    return done.stdout


def _run(arguments: list[str], timeout: float, feed: Iterable[bytes] | None = None) -> str:
    return _run_bytes(arguments, timeout, feed).decode('utf-8', 'replace')


def _run_fed(command: list[str], timeout: float, flags: int, feed: Iterable[bytes]) -> subprocess.CompletedProcess:
    """subprocess.run that writes `feed` to stdin piece by piece while it reads the output."""
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               creationflags=flags)
    # Taken from the process, because communicate() would close it at once.
    pipe, process.stdin = process.stdin, None
    failures: list[Exception] = []

    def write() -> None:
        try:
            for piece in feed:
                try:
                    pipe.write(piece)
                except OSError:
                    break  # ffmpeg stopped reading: it is done, or its exit code says why
        except Exception as exc:
            failures.append(exc)
        finally:
            try:
                pipe.close()
            except OSError:
                pass

    writer = threading.Thread(target=write, daemon=True)
    writer.start()
    try:
        out, err = process.communicate(timeout=timeout)
    except BaseException:
        process.kill()
        process.communicate()
        raise
    finally:
        writer.join()
    if failures:
        # ffmpeg goes on with the last mask it got, so its exit code would not tell.
        raise CopyError(f'the areas to blur could not be drawn: {failures[0]!r}') from failures[0]
    return subprocess.CompletedProcess(command, process.returncode, out, err)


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


def read_areas(path: Path) -> dict:
    """The list in `path`, in the format of blur_areas.py and the backend; CopyError when it is damaged."""
    def number(value) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f'{value!r} is not a number')
        return value

    try:
        found = json.loads(path.read_text(encoding='utf-8'))
        width, height = number(found['width']), number(found['height'])
        areas = []
        if not isinstance(found['areas'], list):
            raise ValueError('areas is not a list')
        for area in found['areas']:
            start, end = number(area['start']), number(area['end'])
            x1, y1, x2, y2 = box = [number(value) for value in area['box']]
            if not (0 <= start < end and 0 <= x1 < x2 <= width and 0 <= y1 < y2 <= height):
                raise ValueError(f'{area} is not inside the video')
            areas.append({'start': start, 'end': end, 'box': box})
    except (ValueError, TypeError, KeyError, OverflowError) as exc:
        raise CopyError(f'the list of areas to blur is damaged: {str(exc)[:200]}') from exc
    return {'width': width, 'height': height, 'areas': areas}


def finder_command(python: str | None, models: str | None, cuda_libraries: str | None = None) -> list[str]:
    """How to start blur_areas.py, up to the clip and the output; NoBlurTool when it is not set up."""
    if not python or not models:
        raise NoBlurTool('finding faces and plates needs --blur-python and --blur-models')
    command = [python, str(FINDER_SCRIPT), '--models', models]
    return command + (['--cuda-libraries', cuda_libraries] if cuda_libraries else [])


def find_areas(source: Path, areas: Path, finder: list[str], timeout: float) -> None:
    """Look for faces and plates in the clip and write them to `areas`, in times and pixels of the copy."""
    samples = areas.with_name(areas.name + '.samples.mp4')
    try:
        _run([
            '-y', *INPUT_LIMITS, '-i', str(source), '-map', '0:V:0', '-map_metadata', '-1',
            '-vf', ','.join(PICTURE_FILTERS + SAMPLE_FILTERS),
            '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '10', '-f', 'mp4', str(samples),
        ], timeout)
        try:
            done = subprocess.run([*finder, '--output', str(areas), str(samples)], stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=timeout, check=False, creationflags=_process_flags())
        except subprocess.TimeoutExpired as exc:
            raise CopyError(f'finding faces and plates did not finish within {timeout:.0f} seconds') from exc
        except OSError as exc:
            raise NoBlurTool(f'the Python for finding faces and plates could not be started: {exc}') from exc
    finally:
        samples.unlink(missing_ok=True)
    if done.returncode != 0:
        lines = done.stderr.decode('utf-8', 'replace').strip().splitlines()
        reason = lines[-1][:300] if lines else f'exit code {done.returncode}'
        kind = NoBlurTool if done.returncode == FINDER_EXIT_NOT_INSTALLED else CopyError
        raise kind(f'finding faces and plates failed: {reason}')


def _copy_dimensions(source: Path, timeout: float) -> tuple[int, int]:
    """Width and height of the copy: after turning the picture and cutting an odd edge."""
    out = _run([
        *INPUT_LIMITS, '-i', str(source), '-map', '0:V:0', '-vf', ','.join(PICTURE_FILTERS),
        '-frames:v', '1', '-f', 'framecrc', '-',
    ], timeout)
    size = re.search(r'^#dimensions 0: (\d+)x(\d+)', out, re.MULTILINE)
    if not size:
        raise CopyError('the size of the video could not be read')
    return int(size[1]), int(size[2])


def _mask_size(width: int, height: int) -> tuple[int, int]:
    return -(-width // MASK_CELL), -(-height // MASK_CELL)


def _masks(blur: dict, columns: int, rows: int, seconds: float) -> Iterator[bytes]:
    """One grey picture for each tenth of a second, white where the copy is blurred.

    Mask i shows every area that is there at any time while it does. The masks
    run on for a second after the clip, so that ffmpeg never waits for one.
    """
    across, down = columns / blur['width'], rows / blur['height']
    starting: dict[int, list] = {}
    for area in blur['areas']:
        first = max(0, math.floor((area['start'] - MASK_TIME_MARGIN) * MASKS_PER_SECOND))
        last = math.floor((area['end'] + MASK_TIME_MARGIN) * MASKS_PER_SECOND)
        x1, y1, x2, y2 = area['box']
        starting.setdefault(first, []).append((
            last, math.floor(x1 * across), math.floor(y1 * down),
            min(columns, math.ceil(x2 * across)), min(rows, math.ceil(y2 * down))))

    shown: list = []
    mask = bytes(columns * rows)
    for index in range(math.ceil((seconds + 1) * MASKS_PER_SECOND)):
        now = [area for area in shown if area[0] >= index] + starting.get(index, [])
        if now != shown:
            shown = now
            drawn = bytearray(columns * rows)
            for _last, left, top, right, bottom in shown:
                line = b'\xff' * (right - left)
                for row in range(top, bottom):
                    drawn[row * columns + left:row * columns + right] = line
            mask = bytes(drawn)
        yield mask


def _blur_graph(width: int, height: int) -> str:
    """The picture filters, then a coarse version of the picture laid over it where the mask is white."""
    longer = max(width, height)
    cells = f'{max(1, round(width * BLUR_CELLS / longer))}:{max(1, round(height * BLUR_CELLS / longer))}'
    return (
        f"[0:V:0]{','.join(PICTURE_FILTERS)},split=2[sharp][copy];"
        f'[copy]scale={cells}:flags=area,scale={width}:{height}:flags=bilinear[coarse];'
        f'[1:v]scale={width}:{height}:flags=neighbor,format=gray[mask];'
        '[coarse][mask]alphamerge[patches];'
        # shortest: without it the copy gets extra frames while masks are left.
        '[sharp][patches]overlay=format=yuv420:shortest=1,format=yuv420p[v]')


def _encode(source: Path, output: Path, video_rate: int, timeout: float, muted: list,
            blur: dict | None = None, seconds: float = 0.0) -> None:
    """Write the copy, silent in the `muted` parts and with the areas of `blur`
    blurred in a clip that is `seconds` long."""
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
        # 0:V leaves out cover pictures, which some files list as video.
        masks, mask_input, track, filters = None, [], '0:V:0', ['-vf', ','.join(PICTURE_FILTERS)]
        if blur and blur['areas']:
            width, height = _copy_dimensions(source, timeout)
            columns, rows = _mask_size(width, height)
            masks = _masks(blur, columns, rows, seconds)
            mask_input = ['-f', 'rawvideo', '-pixel_format', 'gray', '-video_size', f'{columns}x{rows}',
                          '-framerate', str(MASKS_PER_SECOND), '-i', 'pipe:0']
            track, filters = '[v]', ['-filter_complex', _blur_graph(width, height)]
        if opened:
            # After the video and, when there are any, the masks.
            mapped = ['-map', f'{2 if masks else 1}:a:0', '-c:a', 'aac', '-b:a', str(AUDIO_BITS_PER_SECOND)]
        _run([
            '-y', *INPUT_LIMITS, '-i', str(source), *mask_input, *opened, *first,
            '-map', track, *mapped, '-dn', '-sn',
            '-map_metadata', '-1', '-map_metadata:s', '-1', '-map_chapters', '-1',
            *filters, '-fps_mode', 'passthrough',
            '-c:v', 'libx264', '-preset', 'medium', '-crf', '20',
            '-maxrate', str(video_rate), '-bufsize', str(video_rate * 2),
            # No captions, and no SEI units: free text lives there.
            '-a53cc', '0', '-bsf:v', 'filter_units=remove_types=6',
            '-fflags', '+bitexact', '-flags:v', '+bitexact', '-flags:a', '+bitexact',
            '-write_tmcd', '0', '-movflags', '+faststart', '-f', 'mp4', str(output),
        ], timeout, masks)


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
              timeout: float = DEFAULT_TIMEOUT_SECONDS, mute: list | tuple = (), find_voices: bool = False,
              areas: Path | None = None, finder: list[str] | None = None) -> dict:
    """Write the visitor's copy and its still. Neither is left behind on failure.

    Silent in the copy are the parts in `mute`, or with find_voices those
    where people talk. `areas` is a file with the areas to blur in both. With
    `finder` (see finder_command) they are looked for and written there first.
    """
    try:
        if finder:
            find_areas(source, areas, finder, timeout)
        blur = read_areas(areas) if areas else None
        muted = [list(part) for part in mute]
        if find_voices:
            muted = voices.find(read_sound(source, timeout, output.parent)) if has_sound(source, timeout) else []
        seconds = played_seconds(source, timeout)
        rate = _bits_per_second(max_bytes, seconds)
        _encode(source, output, rate, timeout, muted, blur, seconds)
        size = output.stat().st_size
        if size > max_bytes:
            _encode(source, output, int(rate * max_bytes / size * 0.9), timeout, muted, blur, seconds)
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
        if finder:
            areas.unlink(missing_ok=True)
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
    blur = parser.add_mutually_exclusive_group()
    blur.add_argument('--areas', type=Path, help='blur the areas in this file (JSON as blur_areas.py writes it)')
    blur.add_argument('--find-areas', type=Path, help='find faces and plates, write them to this file and blur them')
    parser.add_argument('--blur-python', help='the Python with the packages of requirements-blur.txt')
    parser.add_argument('--blur-models', help='folder with the two models of blur_areas.py')
    parser.add_argument('--cuda-libraries', help="folder with CUDA 13's libraries, if they are not on PATH")
    parser.add_argument('--timeout', type=float, default=DEFAULT_TIMEOUT_SECONDS, help='seconds for each ffmpeg run')
    args = parser.parse_args(argv)

    if not args.check:
        if not (args.video and args.output and args.poster):
            parser.error('a video, --output and --poster are needed')
        written = [path.resolve() for path in (args.output, args.poster, args.find_areas) if path]
        if args.video.resolve() in written:
            parser.error('the copy must not replace the video')
    try:
        if args.check:
            _run(['-version'], 60)
            voices.load()
            return 0
        finder = None
        if args.find_areas:
            finder = finder_command(args.blur_python, args.blur_models, args.cuda_libraries)
        result = make_copy(args.video, args.output, args.poster, args.max_bytes, args.timeout,
                           mute=args.mute, find_voices=args.mute_voices,
                           areas=args.areas or args.find_areas, finder=finder)
    except NoFfmpeg as exc:
        print(exc, file=sys.stderr)
        return EXIT_NO_FFMPEG
    except voices.NoVoiceFinder as exc:
        print(exc, file=sys.stderr)
        return EXIT_NO_VOICE_FINDER
    except NoBlurTool as exc:
        print(exc, file=sys.stderr)
        return EXIT_NO_BLUR_TOOL
    except (CopyError, OSError) as exc:
        print(exc, file=sys.stderr)
        return EXIT_FAILED
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    sys.exit(main())
