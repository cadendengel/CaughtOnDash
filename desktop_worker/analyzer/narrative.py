"""A short written summary from a vision-language model that runs on this host.

The model is optional, and none is chosen (CHOSEN_MODEL is None): of MODELS only
qwen3-vl-8b could be measured, and it missed the bar; the other two needed more
memory than they were allowed (eval/SUMMARY_MODELS.md).
The model's part is the road, the light and the weather; what was in view comes
from the detector (detection.in_view). `import
narrative` needs only the standard library and detection.py (which imports no
numpy, cv2 or torch at module level): torch and transformers are imported
inside load_model only, so CI and hosts without requirements-summary.txt are
unaffected.

load_model checks, in this order, and stops at the first failure:
1. a model is named -- else 'no summary model chosen'.
2. transformers imports -- else 'transformers package not installed', or the
   import error itself when the package is there but does not work (for example
   with too old a huggingface_hub).
3. torch imports and torch.cuda.is_available() -- else 'CUDA not available'.
4. the processor and the weights load -- else 'weights could not be loaded:
   <error>'.

Loading reads only what is already on this disk (local_files_only) and never
runs code from a model repo (trust_remote_code stays off), so a job can never
start a download of many gigabytes. README.md, "Summary model (optional)", has
the one command that fetches the weights.

FrameSampler is a frames.scan consumer, so the frames come from the pass the
analyzer already makes. describe() sends them, with their times, to the model.
"""

from __future__ import annotations

from typing import Any, NamedTuple

import detection

# At full precision the candidates need 16 to 19 GB, more than a 16 GB card
# holds, so all three load in 4-bit: they fit and are compared on equal terms.
# Plain values here; load_model turns them into a BitsAndBytesConfig.
FOUR_BIT = {
    'load_in_4bit': True,
    'bnb_4bit_quant_type': 'nf4',
    'bnb_4bit_use_double_quant': True,
    'bnb_4bit_compute_dtype': 'bfloat16',
}

# 'load' is the quantization, 'chat' the arguments for the chat template.
# Qwen3.5 opens a thinking block unless it is told not to.
MODELS = {
    'qwen3.5-9b': {
        'repo': 'Qwen/Qwen3.5-9B',
        'revision': 'c202236235762e1c871ad0ccb60c8ee5ba337b9a',
        'load': FOUR_BIT,
        'chat': {'enable_thinking': False},
    },
    'qwen3-vl-8b': {
        'repo': 'Qwen/Qwen3-VL-8B-Instruct',
        'revision': '0c351dd01ed87e9c1b53cbc748cba10e6187ff3b',
        'load': FOUR_BIT,
        'chat': {},
    },
    'gemma-4-e4b': {
        'repo': 'google/gemma-4-E4B-it',
        'revision': '4ecc2ba63bcac23ba4a767fc87025b1450f84c9c',
        'load': FOUR_BIT,
        'chat': {'enable_thinking': False},
    },
}
CHOSEN_MODEL = None

MAX_FRAMES = 16
MAX_SIDE = 768

MAX_NEW_TOKENS = 200
# Checked between tokens, so a run can go over by the time of one step.
MAX_GENERATE_SECONDS = 60.0

PROMPT = (
    'These are still frames from one dashcam video, in time order. The time of each frame is given before it.\n'
    'Write 1 or 2 short plain sentences that say what kind of road it is and what the light and the weather '
    'are like, and nothing else.\n'
    'Do not mention vehicles, traffic, traffic lights, signs or people, or anything that moves or happens, '
    'or the order of events.\n'
    'Do not read out number plates or any text shown on the screen.\n'
    'Say only what can be seen in the frames. When you are not sure of something, leave it out: '
    'a shorter text is better than a guess.\n'
    'Do not say whether the road is wet, dry or elevated, and do not mention bridges or overpasses.\n'
    'Of the light, say only whether it is day or night, and whether the sun is shining. Do not say how high the '
    'sun is or how strong the light is. Call the sky clear only when there is no cloud or haze in it.\n'
    'Write only the sentences, with no heading and no list.'
)
FRAME_LABEL = 'Frame at {seconds:.1f} s:'


class SummaryModel(NamedTuple):
    """What load_model returns and describe takes."""
    name: str
    model: Any
    processor: Any


# --- Loading the model ------------------------------------------------------

def load_model(name: str | None = None):
    """(SummaryModel, None) when the model loads on CUDA, else (None, reason).

    Never raises. The checks run in the order the module docstring gives.
    """
    if name is None:
        name = CHOSEN_MODEL
    if name is None:
        return None, 'no summary model chosen'
    if name not in MODELS:
        return None, f'unknown summary model: {name}'
    spec = MODELS[name]
    try:
        import transformers
    except ModuleNotFoundError as exc:
        if exc.name == 'transformers':
            return None, 'transformers package not installed'
        return None, f'transformers could not be imported: {exc}'
    except Exception as exc:
        return None, f'transformers could not be imported: {exc}'
    try:
        import torch
        cuda = bool(torch.cuda.is_available())
    except Exception:
        cuda = False
    if not cuda:
        return None, 'CUDA not available'
    try:
        # transformers imports these three lazily, so a missing or blocked
        # dependency only shows up here.
        source = {'revision': spec['revision'], 'local_files_only': True, 'trust_remote_code': False}
        processor = transformers.AutoProcessor.from_pretrained(spec['repo'], **source)
        model = transformers.AutoModelForImageTextToText.from_pretrained(
            spec['repo'],
            quantization_config=transformers.BitsAndBytesConfig(**spec['load']),
            # The whole model on the first GPU: 'auto' could move a part to the CPU.
            device_map={'': 0},
            # On by default, this fetches compiled layers from the Hub and runs them.
            use_kernels=False,
            **source,
        )
        model.eval()
        return SummaryModel(name, model, processor), None
    except Exception as exc:
        return None, f'weights could not be loaded: {exc}'


# --- Picking the frames -----------------------------------------------------

class FrameSampler:
    """A frames.scan consumer: at most MAX_FRAMES frames spread over the clip.

    `frames` holds (seconds, image) pairs in time order: BGR copies, cropped to
    the content box and at most MAX_SIDE pixels on the long side.
    """

    def __init__(self, frame_count: int, fps: float, box: dict | None = None):
        # One frame a second at 1 fps means "every frame", so only the
        # MAX_FRAMES limit thins them out, whatever the clip's length.
        self.indices = detection.frame_indices(frame_count, 1.0, 1.0, MAX_FRAMES)
        self.last_index = self.indices[-1] if self.indices else -1
        self.fps = fps if fps and fps > 0 else 30.0
        self.box = box
        self.frames: list = []
        self._wanted = set(self.indices)

    def wants(self, index: int) -> bool:
        return index in self._wanted

    def take(self, index: int, frame) -> None:
        import cv2

        image = detection.crop_to_content(frame, self.box)
        height, width = image.shape[:2]
        scale = MAX_SIDE / max(height, width)
        if scale < 1:
            size = (max(1, round(width * scale)), max(1, round(height * scale)))
            image = cv2.resize(image, size, interpolation=cv2.INTER_AREA)
        else:
            image = image.copy()  # the scan's frame is shared with other consumers
        self.frames.append((index / self.fps, image))


# --- Asking the model -------------------------------------------------------

def describe(model: SummaryModel, sampled_frames: list) -> str:
    """The model's raw text for FrameSampler.frames; '' when there are none.

    Errors from the model propagate, so a caller can tell a failure from an
    empty answer.
    """
    if not sampled_frames:
        return ''
    import cv2
    from PIL import Image
    from torch.nn.attention import SDPBackend, sdpa_kernel

    content = [{'type': 'text', 'text': PROMPT}]
    for seconds, image in sorted(sampled_frames, key=lambda pair: pair[0]):
        content.append({'type': 'text', 'text': FRAME_LABEL.format(seconds=seconds)})
        content.append({'type': 'image', 'image': Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))})

    inputs = model.processor.apply_chat_template(
        [{'role': 'user', 'content': content}],
        tokenize=True, add_generation_prompt=True, return_dict=True, return_tensors='pt',
        **MODELS[model.name]['chat'],
    ).to(model.model.device)
    # Windows builds of torch have no flash attention, and torch then prefers its
    # plain (math) attention to cuDNN's: the same answer for gigabytes more memory.
    backends = [SDPBackend.FLASH_ATTENTION, SDPBackend.EFFICIENT_ATTENTION, SDPBackend.CUDNN_ATTENTION,
                SDPBackend.MATH]
    with sdpa_kernel(backends, set_priority=True):
        # do_sample must be given: two of the checkpoints turn sampling on themselves.
        output = model.model.generate(**inputs, do_sample=False, max_new_tokens=MAX_NEW_TOKENS,
                                      max_time=MAX_GENERATE_SECONDS)
    prompt_tokens = inputs['input_ids'].shape[1]
    return model.processor.decode(output[0][prompt_tokens:], skip_special_tokens=True)
