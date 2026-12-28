"""Tests for the optional summary model: loading, frame sampling and the request.

Fake modules stand in for transformers and torch, so these need no torch, no
GPU, no weights and no network. Test names carry the word (load, offline,
sampler, describe) that `python -m unittest -k` selects them by.
"""

import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

import cv2
import numpy as np

import frames
import narrative

HERE = os.path.dirname(os.path.abspath(__file__))


def _fake_torch(cuda=True):
    torch = types.ModuleType('torch')
    torch.cuda = types.SimpleNamespace(is_available=lambda: cuda)
    return torch


def _fake_transformers(error=None):
    """A stand-in transformers whose from_pretrained calls are recorded in .calls."""
    module = types.ModuleType('transformers')
    module.calls = []
    module.loaded = {}

    def auto_class(kind):
        def from_pretrained(repo, **kwargs):
            module.calls.append((kind, repo, kwargs))
            if error:
                raise error
            module.loaded[kind] = mock.Mock(name=kind)
            return module.loaded[kind]
        return types.SimpleNamespace(from_pretrained=from_pretrained)

    module.AutoProcessor = auto_class('processor')
    module.AutoModelForImageTextToText = auto_class('model')
    module.BitsAndBytesConfig = lambda **kwargs: ('4bit', kwargs)
    return module


def _modules(transformers, torch):
    return mock.patch.dict(sys.modules, {'transformers': transformers, 'torch': torch})


class LoadTests(unittest.TestCase):
    def test_load_import_pulls_in_no_model_or_image_packages(self):
        code = ("import sys, narrative; "
                "heavy = {'torch', 'transformers', 'cv2', 'numpy', 'PIL'} & {m.split('.')[0] for m in sys.modules}; "
                "assert not heavy, heavy")
        result = subprocess.run([sys.executable, '-c', code], cwd=HERE, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_load_without_a_chosen_model(self):
        with mock.patch.object(narrative, 'CHOSEN_MODEL', None), _modules(None, None):
            self.assertEqual(narrative.load_model(), (None, 'no summary model chosen'))

    def test_chosen_model_is_none_or_a_candidate(self):
        self.assertIn(narrative.CHOSEN_MODEL, (None, *narrative.MODELS))

    def test_load_uses_the_chosen_model(self):
        with mock.patch.object(narrative, 'CHOSEN_MODEL', 'gemma-4-e4b'), \
                _modules(_fake_transformers(), _fake_torch()):
            model, reason = narrative.load_model()
        self.assertIsNone(reason)
        self.assertEqual(model.name, 'gemma-4-e4b')

    def test_load_unknown_name(self):
        self.assertEqual(narrative.load_model('gpt'), (None, 'unknown summary model: gpt'))

    def test_load_without_transformers_is_reported_before_cuda(self):
        with _modules(None, None):
            self.assertEqual(narrative.load_model('qwen3-vl-8b'), (None, 'transformers package not installed'))

    def test_load_reports_a_broken_transformers_as_itself(self):
        # A package folder that is there but raises when it is imported.
        for line, reason in (("raise ImportError('huggingface-hub>=2.4.0 is required')",
                              'huggingface-hub>=2.4.0 is required'),
                             ("import cod_missing_dependency", "No module named 'cod_missing_dependency'"),
                             ("raise OSError('blocked by policy')", 'blocked by policy')):
            with self.subTest(line=line), tempfile.TemporaryDirectory() as folder:
                with open(os.path.join(folder, 'transformers.py'), 'w', encoding='utf-8') as handle:
                    handle.write(line + '\n')
                with mock.patch.dict(sys.modules), mock.patch.object(sys, 'path', [folder, *sys.path]):
                    sys.modules.pop('transformers', None)
                    self.assertEqual(narrative.load_model('qwen3-vl-8b'),
                                     (None, f'transformers could not be imported: {reason}'))

    def test_load_without_torch_or_cuda(self):
        broken = types.ModuleType('torch')  # no torch.cuda at all
        for torch in (None, broken, _fake_torch(cuda=False)):
            with self.subTest(torch=torch):
                transformers = _fake_transformers()
                with _modules(transformers, torch):
                    self.assertEqual(narrative.load_model('qwen3-vl-8b'), (None, 'CUDA not available'))
                self.assertEqual(transformers.calls, [])

    def test_load_with_missing_weights(self):
        with _modules(_fake_transformers(OSError('not in the local cache')), _fake_torch()):
            self.assertEqual(narrative.load_model('qwen3-vl-8b'),
                             (None, 'weights could not be loaded: not in the local cache'))

    def test_load_with_a_dependency_missing_inside_transformers(self):
        transformers = _fake_transformers()
        del transformers.AutoModelForImageTextToText
        with _modules(transformers, _fake_torch()):
            model, reason = narrative.load_model('qwen3-vl-8b')
        self.assertIsNone(model)
        self.assertTrue(reason.startswith('weights could not be loaded: '), reason)

    def test_load_returns_the_model_ready_to_use(self):
        transformers = _fake_transformers()
        with _modules(transformers, _fake_torch()):
            model, reason = narrative.load_model('qwen3.5-9b')
        self.assertIsNone(reason)
        self.assertEqual(model, ('qwen3.5-9b', transformers.loaded['model'], transformers.loaded['processor']))
        transformers.loaded['model'].eval.assert_called_once_with()

    def test_offline_every_load_is_local_and_pinned_and_runs_no_remote_code(self):
        self.assertEqual({name: spec['repo'] for name, spec in narrative.MODELS.items()}, {
            'qwen3.5-9b': 'Qwen/Qwen3.5-9B',
            'qwen3-vl-8b': 'Qwen/Qwen3-VL-8B-Instruct',
            'gemma-4-e4b': 'google/gemma-4-E4B-it',
        })
        for name, spec in narrative.MODELS.items():
            with self.subTest(name=name):
                transformers = _fake_transformers()
                with _modules(transformers, _fake_torch()):
                    self.assertIsNone(narrative.load_model(name)[1])
                self.assertEqual([call[0] for call in transformers.calls], ['processor', 'model'])
                for _, repo, kwargs in transformers.calls:
                    self.assertEqual(repo, spec['repo'])
                    self.assertIs(kwargs['local_files_only'], True)
                    self.assertIs(kwargs.get('trust_remote_code', False), False)
                    self.assertRegex(kwargs['revision'], r'^[0-9a-f]{40}$')
                kwargs = transformers.calls[1][2]
                self.assertIs(kwargs['use_kernels'], False)
                self.assertEqual(kwargs['device_map'], {'': 0})
                self.assertEqual(kwargs['quantization_config'], ('4bit', narrative.FOUR_BIT))


def _write_clip(path, count, size=(1280, 720)):
    """A clip whose frame i is a flat grey of level 40 + i % 200, big enough to be resized."""
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*'mp4v'), 10.0, size)
    assert writer.isOpened(), path
    try:
        for i in range(count):
            writer.write(np.full((size[1], size[0], 3), 40 + i % 200, np.uint8))
    finally:
        writer.release()


class KeepAll:
    """A second consumer that keeps every frame the sampler wants, with a copy."""

    def __init__(self, sampler):
        self.sampler = sampler
        self.last_index = sampler.last_index
        self.kept = []

    def wants(self, index):
        return self.sampler.wants(index)

    def take(self, index, frame):
        self.kept.append((index, frame, frame.copy()))


class SamplerTests(unittest.TestCase):
    def scan(self, sampler, count, **kwargs):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'clip.mp4')
            _write_clip(path, count, **kwargs)
            before = KeepAll(sampler)  # sees each frame before the sampler does
            frames.scan(path, [before, sampler])
        return before.kept

    def test_sampler_takes_16_frames_from_first_to_last_in_one_scan(self):
        sampler = narrative.FrameSampler(200, 10.0)
        kept = self.scan(sampler, 200)
        times = [seconds for seconds, _ in sampler.frames]
        self.assertEqual(len(times), 16)
        self.assertEqual(times, sorted(set(times)))
        self.assertEqual((times[0], times[-1]), (0.0, 19.9))
        gaps = np.diff([index for index, _, _ in kept])
        self.assertLessEqual(gaps.max() - gaps.min(), 1)
        for (_, image), (index, source, copy) in zip(sampler.frames, kept):
            self.assertEqual(image.shape, (432, 768, 3))
            self.assertAlmostEqual(float(image.mean()), 40 + index, delta=4)
            np.testing.assert_array_equal(source, copy)

    def test_sampler_takes_every_frame_of_a_short_clip(self):
        sampler = narrative.FrameSampler(5, 10.0)
        self.scan(sampler, 5)
        self.assertEqual([seconds for seconds, _ in sampler.frames], [0.0, 0.1, 0.2, 0.3, 0.4])

    def test_sampler_takes_nothing_from_an_empty_clip(self):
        sampler = narrative.FrameSampler(0, 10.0)
        self.assertEqual(self.scan(sampler, 5), [])
        self.assertEqual(sampler.frames, [])

    def test_sampler_with_an_overstated_frame_count_keeps_what_there_is(self):
        sampler = narrative.FrameSampler(400, 10.0)
        self.scan(sampler, 200, size=(64, 48))
        times = [seconds for seconds, _ in sampler.frames]
        self.assertEqual(len(times), 8)
        self.assertEqual(times, sorted(times))

    def test_sampler_crops_and_copies_a_frame_that_needs_no_resize(self):
        frame = np.zeros((600, 400, 3), np.uint8)
        frame[100:500] = 90
        sampler = narrative.FrameSampler(1, 10.0, {'x': 0, 'y': 100, 'width': 400, 'height': 400})
        sampler.take(0, frame)
        image = sampler.frames[0][1]
        self.assertEqual(image.shape, (400, 400, 3))
        self.assertEqual(image.min(), 90)
        self.assertFalse(np.shares_memory(image, frame))

    def test_sampler_limits_the_long_side_of_a_portrait_frame(self):
        sampler = narrative.FrameSampler(1, 10.0)
        sampler.take(0, np.zeros((1920, 1080, 3), np.uint8))
        self.assertEqual(sampler.frames[0][1].shape, (768, 432, 3))

    def test_sampler_without_a_frame_rate_counts_at_30(self):
        for fps in (0, -1.0, None, float('nan')):
            with self.subTest(fps=fps):
                sampler = narrative.FrameSampler(31, fps)
                sampler.take(30, np.zeros((8, 8, 3), np.uint8))
                self.assertEqual(sampler.frames[0][0], 1.0)


class FakeInputs(dict):
    device = None

    def to(self, device):
        self.device = device
        return self


class DescribeTests(unittest.TestCase):
    def setUp(self):
        attention = types.ModuleType('torch.nn.attention')
        attention.SDPBackend = types.SimpleNamespace(FLASH_ATTENTION='flash', EFFICIENT_ATTENTION='efficient',
                                                     CUDNN_ATTENTION='cudnn', MATH='math')
        self.sdpa_kernel = attention.sdpa_kernel = mock.MagicMock()
        self.sdpa_kernel.return_value.__exit__.return_value = False  # lets errors through
        modules = mock.patch.dict(sys.modules, {'torch': types.ModuleType('torch'),
                                                'torch.nn': types.ModuleType('torch.nn'),
                                                'torch.nn.attention': attention})
        modules.start()
        self.addCleanup(modules.stop)

    def model(self, name='qwen3.5-9b'):
        self.inputs = FakeInputs(input_ids=np.array([[1, 2, 3]]))
        processor = mock.Mock()
        processor.apply_chat_template.return_value = self.inputs
        processor.decode.return_value = ' A wet road. '
        weights = mock.Mock(device='cuda:0')
        weights.generate.return_value = np.array([[1, 2, 3, 7, 8]])
        return narrative.SummaryModel(name, weights, processor)

    def test_describe_sends_the_frames_in_time_order_and_returns_the_new_text(self):
        model = self.model()
        blue = np.zeros((4, 6, 3), np.uint8)
        blue[..., 0] = 255  # BGR
        text = narrative.describe(model, [(3.21, blue), (0.0, np.zeros((4, 6, 3), np.uint8))])
        self.assertEqual(text, ' A wet road. ')

        (messages,), kwargs = model.processor.apply_chat_template.call_args
        self.assertEqual([m['role'] for m in messages], ['user'])
        content = messages[0]['content']
        self.assertEqual([part['type'] for part in content], ['text', 'text', 'image', 'text', 'image'])
        self.assertEqual([part['text'] for part in content if part['type'] == 'text'],
                         [narrative.PROMPT, 'Frame at 0.0 s:', 'Frame at 3.2 s:'])
        self.assertEqual(content[4]['image'].getpixel((0, 0)), (0, 0, 255))  # RGB
        self.assertEqual(kwargs, {'tokenize': True, 'add_generation_prompt': True, 'return_dict': True,
                                  'return_tensors': 'pt', 'enable_thinking': False})
        self.assertEqual(self.inputs.device, 'cuda:0')

        kwargs = model.model.generate.call_args.kwargs
        self.assertIs(kwargs['do_sample'], False)
        self.assertEqual((kwargs['max_new_tokens'], kwargs['max_time']), (200, 60.0))
        (tokens,), kwargs = model.processor.decode.call_args
        self.assertEqual(list(tokens), [7, 8])
        self.assertEqual(kwargs, {'skip_special_tokens': True})

    def test_describe_uses_the_attention_that_needs_most_memory_last(self):
        model = self.model()
        answer = model.model.generate.return_value

        def generate(**_):
            self.sdpa_kernel.return_value.__enter__.assert_called_once_with()
            self.sdpa_kernel.return_value.__exit__.assert_not_called()
            return answer

        model.model.generate.side_effect = generate
        narrative.describe(model, [(0.0, np.zeros((4, 6, 3), np.uint8))])
        self.sdpa_kernel.assert_called_once_with(['flash', 'efficient', 'cudnn', 'math'], set_priority=True)
        self.sdpa_kernel.return_value.__exit__.assert_called_once()

    def test_describe_without_frames_does_not_call_the_model(self):
        model = self.model()
        self.assertEqual(narrative.describe(model, []), '')
        model.model.generate.assert_not_called()

    def test_describe_lets_a_model_error_through(self):
        model = self.model()
        model.model.generate.side_effect = RuntimeError('CUDA out of memory')
        with self.assertRaisesRegex(RuntimeError, 'CUDA out of memory'):
            narrative.describe(model, [(0.0, np.zeros((4, 6, 3), np.uint8))])

    def test_describe_prompt_names_every_limit(self):
        for words in ('1 or 2 short plain sentences', 'kind of road', 'the light and the weather', 'nothing else',
                      'Do not mention vehicles, traffic, traffic lights, signs or people', 'moves or happens',
                      'order of events', 'only what can be', 'not sure', 'leave it out', 'number plates',
                      'text shown on the screen', 'wet, dry or elevated', 'day or night', 'no cloud or haze'):
            with self.subTest(words=words):
                self.assertIn(words, narrative.PROMPT)
        self.assertNotIn('what the traffic does', narrative.PROMPT)


if __name__ == '__main__':
    unittest.main()
