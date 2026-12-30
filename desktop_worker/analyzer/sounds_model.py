"""The sound tagger's network: EfficientAT's mn10_as, trimmed to what runs here.

A MobileNetV3 that scores ten seconds of sound against the 527 AudioSet
classes. The module names below follow the upstream ones, because the
published weights are loaded by name. The mel step is upstream's too, written
with torch alone so that torchaudio is not needed.

Adapted from https://github.com/fschmid56/EfficientAT (models/mn/model.py,
models/mn/block_types.py and models/preprocess.py), under this license:

MIT License

Copyright (c) 2022 Florian Schmid

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

from __future__ import annotations

from functools import partial

import torch
from torch import nn
from torchvision.ops.misc import Conv2dNormActivation

RATE = 32000
CLASSES = 527

MEL_BANDS = 128
MEL_TOP_HZ = 15000.0
FFT_SIZE = 1024
HOP = 320
FFT_WINDOW = 800

# input channels, kernel, expanded channels, output channels, squeeze, hardswish, stride
BLOCKS = (
    (16, 3, 16, 16, False, False, 1),
    (16, 3, 64, 24, False, False, 2),
    (24, 3, 72, 24, False, False, 1),
    (24, 5, 72, 40, True, False, 2),
    (40, 5, 120, 40, True, False, 1),
    (40, 5, 120, 40, True, False, 1),
    (40, 3, 240, 80, False, True, 2),
    (80, 3, 200, 80, False, True, 1),
    (80, 3, 184, 80, False, True, 1),
    (80, 3, 184, 80, False, True, 1),
    (80, 3, 480, 112, True, True, 1),
    (112, 3, 672, 112, True, True, 1),
    (112, 5, 672, 160, True, True, 2),
    (160, 5, 960, 160, True, True, 1),
    (160, 5, 960, 160, True, True, 1),
)

_norm = partial(nn.BatchNorm2d, eps=0.001, momentum=0.01)


def _divisible_by_8(value: int) -> int:
    rounded = max(8, (value + 4) // 8 * 8)
    return rounded + 8 if rounded < 0.9 * value else rounded


class _SqueezeExcitation(nn.Module):
    def __init__(self, channels: int):
        super().__init__()
        squeezed = _divisible_by_8(channels // 4)
        self.fc1 = nn.Linear(channels, squeezed)
        self.fc2 = nn.Linear(squeezed, channels)

    def forward(self, x):
        scale = torch.relu(self.fc1(x.mean((2, 3))))
        return x * torch.sigmoid(self.fc2(scale))[:, :, None, None]


class _Squeeze(nn.Module):
    """Upstream can squeeze over several dimensions at once; mn10_as uses the channels only."""

    def __init__(self, channels: int):
        super().__init__()
        self.conc_se_layers = nn.ModuleList([_SqueezeExcitation(channels)])

    def forward(self, x):
        return self.conc_se_layers[0](x)


class _InvertedResidual(nn.Module):
    def __init__(self, inputs, kernel, expanded, outputs, squeeze, hardswish, stride):
        super().__init__()
        activation = nn.Hardswish if hardswish else nn.ReLU
        layers = []
        if expanded != inputs:
            layers.append(Conv2dNormActivation(inputs, expanded, kernel_size=1,
                                               norm_layer=_norm, activation_layer=activation))
        layers.append(Conv2dNormActivation(expanded, expanded, kernel_size=kernel, stride=stride,
                                           groups=expanded, norm_layer=_norm, activation_layer=activation))
        if squeeze:
            layers.append(_Squeeze(expanded))
        layers.append(Conv2dNormActivation(expanded, outputs, kernel_size=1,
                                           norm_layer=_norm, activation_layer=None))
        self.block = nn.Sequential(*layers)
        self.residual = stride == 1 and inputs == outputs

    def forward(self, x):
        out = self.block(x)
        return out + x if self.residual else out


def _mel_bank() -> torch.Tensor:
    """Kaldi's triangular mel filters, (MEL_BANDS, FFT_SIZE // 2 + 1); the last bin is unused."""
    def mel(hz):
        return 1127.0 * torch.log(1.0 + hz / 700.0)

    top = mel(torch.tensor(MEL_TOP_HZ))
    edges = torch.arange(MEL_BANDS + 2) * top / (MEL_BANDS + 1)
    left, centre, right = edges[:-2, None], edges[1:-1, None], edges[2:, None]
    bins = mel(torch.arange(FFT_SIZE // 2) * RATE / FFT_SIZE)[None]
    bank = torch.minimum((bins - left) / (centre - left), (right - bins) / (right - centre))
    return nn.functional.pad(bank.clamp(min=0.0), (0, 1))


class SoundTagger(nn.Module):
    """Waveforms (batch, samples at RATE) in, one logit per AudioSet class out."""

    def __init__(self):
        super().__init__()
        self.features = nn.Sequential(
            Conv2dNormActivation(1, 16, kernel_size=3, stride=2, norm_layer=_norm, activation_layer=nn.Hardswish),
            *(_InvertedResidual(*block) for block in BLOCKS),
            Conv2dNormActivation(160, 960, kernel_size=1, norm_layer=_norm, activation_layer=nn.Hardswish),
        )
        self.classifier = nn.Sequential(
            nn.AdaptiveAvgPool2d(1), nn.Flatten(start_dim=1),
            nn.Linear(960, 1280), nn.Hardswish(), nn.Dropout(p=0.2), nn.Linear(1280, CLASSES),
        )
        self.register_buffer('window', torch.hann_window(FFT_WINDOW, periodic=False), persistent=False)
        self.register_buffer('mel_bank', _mel_bank(), persistent=False)

    def mel(self, waves):
        waves = waves[:, 1:] - 0.97 * waves[:, :-1]
        spectrum = torch.stft(waves, FFT_SIZE, hop_length=HOP, win_length=FFT_WINDOW,
                              window=self.window, return_complex=True)
        power = spectrum.real ** 2 + spectrum.imag ** 2
        return (torch.log(self.mel_bank @ power + 1e-5) + 4.5) / 5.0

    def forward(self, waves):
        return self.classifier(self.features(self.mel(waves)[:, None]))


def load(path: str, device: str) -> SoundTagger:
    model = SoundTagger()
    model.load_state_dict(torch.load(path, map_location='cpu', weights_only=True), strict=True)
    return model.eval().to(device)
