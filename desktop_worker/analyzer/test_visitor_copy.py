"""The visitor's copy holds the picture and the sound, and nothing else.

Clips are made up here with ffmpeg: no real footage is used.
"""
import hashlib
import json
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import visitor_copy
import voices

HERE = Path(__file__).resolve().parent
SECRETS = (b'SECRETCAM', b'40.712', b'74.006', b'x264 - core')

try:
    FFMPEG = visitor_copy.ffmpeg_path()
except visitor_copy.NoFfmpeg:
    FFMPEG = None


def box(kind: bytes, content: bytes = b'') -> bytes:
    return struct.pack('>I4s', 8 + len(content), kind) + content


def track(handler: bytes, *extra: bytes) -> bytes:
    return box(b'trak', box(b'mdia', box(b'hdlr', bytes(8) + handler + bytes(13)) + b''.join(extra)))


class CheckTests(unittest.TestCase):
    """The checks on a finished copy, on files written byte by byte."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'file'

    def check(self, *moov: bytes, after: bytes = b''):
        self.path.write_bytes(box(b'ftyp', b'isom') + box(b'moov', b''.join(moov)) + after)
        visitor_copy.check_copy(self.path)

    def test_a_picture_with_or_without_sound_passes(self):
        self.check(track(b'vide'))
        self.check(track(b'vide'), track(b'soun'), box(b'udta', box(b'meta', bytes(4) + box(b'ilst'))))

    def test_anything_more_is_refused(self):
        cases = {
            'a data track': [track(b'vide'), track(b'meta')],
            'a second picture': [track(b'vide'), track(b'vide')],
            'no picture': [track(b'soun')],
            'a position': [track(b'vide'), box(b'udta', box(b'\xa9xyz', b'+40.7128-074.0060/'))],
            'a tag': [track(b'vide'), box(b'udta', box(b'meta', bytes(4) + box(b'ilst', box(b'\xa9too', b'x'))))],
            'a date': [box(b'mvhd', bytes(4) + b'\xe0\0\0\0' + bytes(92)), track(b'vide')],
            'a box of the camera': [track(b'vide', box(b'uuid', bytes(16)))],
            'a cut box': [track(b'vide'), b'\0\0\0\xffmoov'],
        }
        for name, moov in cases.items():
            with self.subTest(name), self.assertRaises(visitor_copy.CopyError):
                self.check(*moov)

    def test_data_after_the_video_is_refused(self):
        for after in (box(b'free', b'GPS'), box(b'gps ', b'x'), b'tail'):
            with self.subTest(after), self.assertRaises(visitor_copy.CopyError):
                self.check(track(b'vide'), after=after)

    def test_a_still_with_exif_or_a_comment_is_refused(self):
        def segment(marker, content):
            return b'\xff' + bytes([marker]) + struct.pack('>H', len(content) + 2) + content

        jfif, picture = segment(0xE0, b'JFIF\0' + bytes(9)), b'\xff\xda\0\2x\xff\xd9'
        self.path.write_bytes(b'\xff\xd8' + jfif + picture)
        visitor_copy.check_still(self.path)
        for extra in (segment(0xE1, b'Exif\0\0GPS'), segment(0xFE, b'SECRETCAM')):
            self.path.write_bytes(b'\xff\xd8' + jfif + extra + picture)
            with self.subTest(extra), self.assertRaises(visitor_copy.CopyError):
                visitor_copy.check_still(self.path)

    def test_the_rate_fits_the_limit_for_long_and_short_clips(self):
        self.assertEqual(visitor_copy._bits_per_second(50_000_000, 5), visitor_copy.MAX_VIDEO_BITS_PER_SECOND)
        rate = visitor_copy._bits_per_second(50_000_000, 300)
        self.assertLess((rate + visitor_copy.AUDIO_BITS_PER_SECOND) * 300 / 8, 50_000_000)

    def test_without_ffmpeg_the_exit_code_says_so(self):
        with mock.patch.object(visitor_copy, 'ffmpeg_path', side_effect=visitor_copy.NoFfmpeg('none')), \
                mock.patch('sys.stderr'):
            self.assertEqual(visitor_copy.main(['--check']), visitor_copy.EXIT_NO_FFMPEG)

    def test_without_the_voice_finder_the_exit_code_says_so(self):
        with mock.patch.object(visitor_copy, '_run'), mock.patch('sys.stderr'), \
                mock.patch.object(voices, 'load', side_effect=voices.NoVoiceFinder('none')):
            self.assertEqual(visitor_copy.main(['--check']), visitor_copy.EXIT_NO_VOICE_FINDER)

    def test_parts_that_make_no_sense_are_refused(self):
        for text in ('x', '{}x', '3', '[1]', '[[1]]', '[[2, 1]]', '[[-1, 1]]', '[[0, Infinity]]', '[[NaN, 1]]'):
            with self.subTest(text), self.assertRaises(visitor_copy.argparse.ArgumentTypeError):
                visitor_copy._parts(text)
        self.assertEqual(visitor_copy._parts('[[1, 2.5]]'), [[1.0, 2.5]])
        self.assertEqual(visitor_copy._parts('[]'), [])


@unittest.skipUnless(FFMPEG, 'imageio-ffmpeg is not installed')
class MadeUpClipTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.dirty = cls.folder / 'dirty.mp4'
        captions = cls.folder / 'data.srt'
        captions.write_text('1\n00:00:00,000 --> 00:00:03,000\nGPS 40.7128,-74.0060 SECRETCAM\n')
        cls.ffmpeg(
            *cls.picture(), *cls.sound(), '-i', str(captions), '-map', '0', '-map', '1', '-map', '2',
            '-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'aac', '-c:s', 'mov_text',
            '-bsf:v', 'h264_metadata=sei_user_data=086f3693-b7b3-4f2c-9653-21492feee5b8+SECRETCAM',
            '-metadata', 'location=+40.7128-074.0060/', '-metadata', 'model=SECRETCAM',
            '-metadata', 'creation_time=2026-01-02T03:04:05Z', '-timecode', '01:00:00:00', str(cls.dirty))
        # ffmpeg writes no data track into an MP4, so the caption track is renamed into one.
        data = cls.dirty.read_bytes().replace(b'sbtl', b'meta', 1).replace(b'tx3g', b'gpmd', 1)
        cls.dirty.write_bytes(data)

    @staticmethod
    def ffmpeg(*arguments):
        subprocess.run([FFMPEG, '-nostdin', '-loglevel', 'error', '-y', *arguments], check=True)

    @staticmethod
    def picture(size='160x90'):
        return ['-f', 'lavfi', '-i', f'testsrc2=size={size}:rate=15:duration=3']

    @staticmethod
    def sound():
        return ['-f', 'lavfi', '-i', 'sine=frequency=440:duration=3']

    def copy(self, source, **options):
        output, poster = self.folder / 'copy.mp4', self.folder / 'copy.jpg'
        return visitor_copy.make_copy(source, output, poster, **options), output, poster

    def test_nothing_of_the_camera_is_left_and_the_video_is_untouched(self):
        before = hashlib.sha256(self.dirty.read_bytes()).hexdigest()
        for secret in SECRETS[:2]:
            self.assertIn(secret, self.dirty.read_bytes())
        with self.assertRaises(visitor_copy.CopyError):
            visitor_copy.check_copy(self.dirty)

        result, output, poster = self.copy(self.dirty)

        for secret in SECRETS:
            self.assertNotIn(secret, output.read_bytes())
            self.assertNotIn(secret, poster.read_bytes())
        self.assertEqual(hashlib.sha256(self.dirty.read_bytes()).hexdigest(), before)
        self.assertAlmostEqual(result['duration_seconds'], 3.0, delta=0.1)
        self.assertEqual(result['size_bytes'], output.stat().st_size)

    def test_silent_odd_sized_and_avi_clips_work(self):
        silent, avi = self.folder / 'silent.mp4', self.folder / 'odd.avi'
        self.ffmpeg(*self.picture(), str(silent))
        self.ffmpeg(*self.picture('161x91'), *self.sound(), '-c:v', 'mjpeg', '-pix_fmt', 'yuvj444p', str(avi))
        for source in (silent, avi):
            with self.subTest(source.name):
                self.assertAlmostEqual(self.copy(source)[0]['duration_seconds'], 3.0, delta=0.1)

    def test_hdr_and_turned_clips_work(self):
        hdr, turned = self.folder / 'hdr.mp4', self.folder / 'turned.mp4'
        self.ffmpeg(
            *self.picture(), '-c:v', 'libx265', '-pix_fmt', 'yuv420p10le', '-tag:v', 'hvc1', '-x265-params',
            'log-level=0:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:max-cll=1000,400:master-display='
            'G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1)', str(hdr))
        self.ffmpeg('-display_rotation', '90', '-i', str(hdr), '-c', 'copy', str(turned))
        for source, size in ((hdr, (160, 90)), (turned, (90, 160))):
            with self.subTest(source.name):
                result, output, _ = self.copy(source)
                self.assertAlmostEqual(result['duration_seconds'], 3.0, delta=0.1)
                data = output.read_bytes()
                # The size a player shows is at the end of the track header.
                shown = struct.unpack_from('>II', data, data.index(b'tkhd') + 4 + 76)
                self.assertEqual(shown, (size[0] << 16, size[1] << 16))
                # BT.2020 with the PQ curve: without it the colours look washed out.
                self.assertIn(b'colrnclx' + struct.pack('>HHH', 9, 16, 9), data)

    def test_the_copy_fits_a_small_limit(self):
        result, output, _ = self.copy(self.dirty, max_bytes=130_000)
        self.assertLessEqual(output.stat().st_size, 130_000)
        self.assertAlmostEqual(result['duration_seconds'], 3.0, delta=0.1)

    def level(self, path, start, end):
        samples = visitor_copy.read_sound(path)[int(start * voices.RATE):int(end * voices.RATE)]
        return max(max(samples), -min(samples))

    def test_given_parts_are_silent_and_the_rest_is_heard(self):
        late, slow = self.folder / 'late.mkv', self.folder / 'slow.mp4'
        # Sound that starts a second after the picture, and at a rate with long sound frames.
        self.ffmpeg(*self.picture(), '-itsoffset', '1', *self.sound(), '-map', '0', '-map', '1', str(late))
        self.ffmpeg(*self.picture(), *self.sound(), '-ar', '8000', str(slow))
        for source in (self.dirty, late, slow):
            with self.subTest(source.name):
                before = source.read_bytes()
                result, output, _ = self.copy(source, mute=[[1.2, 1.7], [2.5, 9]])
                self.assertEqual(result['muted'], [[1.2, 1.7], [2.5, 9]])
                self.assertLess(self.level(output, 1.25, 1.65), 0.001)
                self.assertLess(self.level(output, 2.55, 2.95), 0.001)
                self.assertGreater(self.level(output, 1.05, 1.15), 0.05)
                self.assertGreater(self.level(output, 1.75, 2.4), 0.05)
                self.assertEqual(source.read_bytes(), before)

    def test_as_many_parts_as_are_allowed_can_be_muted(self):
        long = self.folder / 'long.mp4'
        self.ffmpeg('-f', 'lavfi', '-i', 'testsrc2=size=64x36:rate=5:duration=81',
                    '-f', 'lavfi', '-i', 'sine=frequency=440:duration=81', str(long))
        parts = [[round(n * 0.4 + 0.2, 1), round(n * 0.4 + 0.4, 1)] for n in range(voices.MAX_PARTS)]
        result, output, _ = self.copy(long, mute=parts)
        self.assertEqual(result['muted'], parts)
        samples = visitor_copy.read_sound(output)
        for start, end in parts:
            silent = samples[int((start + 0.05) * voices.RATE):int((end - 0.05) * voices.RATE)]
            heard = samples[int((start - 0.15) * voices.RATE):int((start - 0.05) * voices.RATE)]
            self.assertLess(max(map(abs, silent)), 0.001, start)
            self.assertGreater(max(heard), 0.05, start)

    def test_the_second_try_for_a_small_limit_is_muted_too(self):
        real, tries = visitor_copy._encode, []

        def encode(source, output, *rest):
            real(source, output, *rest)
            tries.append(output.stat().st_size)
            if len(tries) == 1:
                output.write_bytes(bytes(2_000_000))   # the first try comes out too large

        with mock.patch.object(visitor_copy, '_encode', encode):
            _, output, _ = self.copy(self.dirty, max_bytes=1_000_000, mute=[[1, 2]])
        self.assertEqual(len(tries), 2)
        self.assertLess(self.level(output, 1.05, 1.95), 0.001)

    def test_found_voices_are_muted_and_a_clip_without_sound_has_none(self):
        silent = self.folder / 'nosound.mp4'
        self.ffmpeg(*self.picture(), str(silent))
        with mock.patch.object(voices, 'find', return_value=[[0.5, 1.5]]) as find:
            result, output, _ = self.copy(self.dirty, find_voices=True)
            self.assertAlmostEqual(len(find.call_args.args[0]) / voices.RATE, 3.0, delta=0.1)
            self.assertEqual(result['muted'], [[0.5, 1.5]])
            self.assertLess(self.level(output, 0.55, 1.45), 0.001)
            find.reset_mock()
            self.assertEqual(self.copy(silent, find_voices=True)[0]['muted'], [])
            find.assert_not_called()
        self.assertEqual(self.copy(silent, mute=[[0, 1]])[0]['duration_seconds'], 3.0)

    def joined(self):
        """3 s of quiet stereo, then 5 s of mono with a tone from 5 to 7 s."""
        first, second, joined = (self.folder / name for name in ('first.ts', 'second.ts', 'joined.ts'))
        picture = ['-f', 'lavfi', '-i', 'testsrc2=size=160x90:rate=15']
        self.ffmpeg(*picture, '-f', 'lavfi', '-i', 'anoisesrc=amplitude=0.002:sample_rate=48000', '-t', '3',
                    '-ac', '2', '-c:a', 'aac', str(first))
        self.ffmpeg(*picture, '-f', 'lavfi', '-i', "sine=frequency=440,volume=0:enable='not(between(t,2,4))'",
                    '-t', '5', '-ac', '1', '-c:a', 'aac', '-output_ts_offset', '3', str(second))
        joined.write_bytes(first.read_bytes() + second.read_bytes())
        return joined

    def test_sound_that_changes_format_partway_keeps_its_times(self):
        source = self.joined()
        self.assertLess(self.level(source, 0, 4.8), 0.02)
        self.assertGreater(self.level(source, 5.2, 6.8), 0.05)
        self.assertLess(self.level(source, 7.2, 8), 0.02)
        self.assertAlmostEqual(len(visitor_copy.read_sound(source)) / voices.RATE, 8, delta=0.1)
        _, output, _ = self.copy(source, mute=[[5.5, 6.5]])
        for samples in (visitor_copy.read_sound(output), visitor_copy._read_sound_in_order(output, 60)):
            def level(start, end):
                return max(map(abs, samples[int(start * voices.RATE):int(end * voices.RATE)]))
            self.assertAlmostEqual(len(samples) / voices.RATE, 8, delta=0.1)
            self.assertGreater(level(5.2, 5.4), 0.05)
            self.assertLess(level(5.55, 6.45), 0.001)
            self.assertGreater(level(6.6, 6.8), 0.05)

    def test_a_copy_whose_sound_times_overlap_is_refused(self):
        # What a copy was before its sound was brought into one format first.
        overlapping = self.folder / 'overlapping.mp4'
        self.ffmpeg('-i', str(self.joined()), '-af', 'aresample=async=1:first_pts=0', '-c:a', 'aac', '-ac', '2',
                    '-ar', '48000', str(overlapping))
        with self.assertRaisesRegex(visitor_copy.CopyError, 'not silent'):
            visitor_copy.check_muted(overlapping, [[8.2, 9.8]])

    def test_a_copy_that_is_not_silent_is_refused(self):
        with mock.patch.object(visitor_copy, '_mute_filters', return_value=[]), \
                self.assertRaisesRegex(visitor_copy.CopyError, 'not silent'):
            self.copy(self.dirty, mute=[[1, 2]])
        self.assertFalse((self.folder / 'copy.mp4').exists())

    def test_without_the_voice_finder_there_is_no_copy(self):
        with mock.patch.object(voices, 'load', side_effect=voices.NoVoiceFinder('none')), \
                self.assertRaises(voices.NoVoiceFinder):
            self.copy(self.dirty, find_voices=True)
        self.assertFalse((self.folder / 'copy.mp4').exists())

    def test_a_failure_leaves_no_files_behind(self):
        broken = self.folder / 'broken.mp4'
        broken.write_bytes(b'not a video')
        playlist = self.folder / 'list.m3u8'
        playlist.write_text(f'#EXTM3U\n#EXTINF:3,\n{self.dirty}\n#EXT-X-ENDLIST\n')
        for source in (broken, playlist):
            with self.subTest(source.name), self.assertRaises(visitor_copy.CopyError):
                self.copy(source)
        with mock.patch.object(visitor_copy, 'check_still', side_effect=visitor_copy.CopyError('x')), \
                self.assertRaises(visitor_copy.CopyError):
            self.copy(self.dirty)
        self.assertFalse((self.folder / 'copy.mp4').exists())
        self.assertFalse((self.folder / 'copy.jpg').exists())

    def test_the_program_prints_its_result_or_its_reason(self):
        def run(*arguments):
            return subprocess.run([sys.executable, str(HERE / 'visitor_copy.py'), *map(str, arguments)],
                                  capture_output=True, text=True)

        targets = ['--output', self.folder / 'cli.mp4', '--poster', self.folder / 'cli.jpg']
        done = run(self.dirty, *targets)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertGreater(json.loads(done.stdout)['size_bytes'], 0)
        self.assertIn(run('--check').returncode, (0, visitor_copy.EXIT_NO_VOICE_FINDER))
        failed = run(self.folder / 'missing.mp4', *targets)
        self.assertEqual(failed.returncode, visitor_copy.EXIT_FAILED)
        self.assertTrue(failed.stderr.strip())
        self.assertNotEqual(run(self.dirty, '--output', self.dirty, '--poster', targets[3]).returncode, 0)


if __name__ == '__main__':
    unittest.main()
