# Analyzer

Python video analysis, invoked by the C# desktop worker as a subprocess.

The worker downloads a video, runs `analyze.py` against it, and reads results
back as JSON Lines on stdout. There is no server and no daemon: one process per
job, which cannot wedge the worker if it crashes.

## Setup

Requires **Python 3.12**. Newer versions are ahead of the wheels we need; older
ones are untested. Same version on every host so the pinned requirements mean
something.

### macOS

```bash
brew install python@3.12
cd desktop_worker/analyzer
python3.12 -m venv .venv
./.venv/bin/pip install -r requirements.txt
```

### Windows

```powershell
cd desktop_worker\analyzer
py -3.12 -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
```

`pip install` can fail with a path-too-long error when the checkout sits in a
deep folder (Windows MAX_PATH, 260 characters). Either enable Windows long
paths (registry value `LongPathsEnabled` = 1 under
`HKLM\SYSTEM\CurrentControlSet\Control\FileSystem`; needs an administrator), or
clone the repo or create the venv in a short path such as `C:\cod`.

### NVIDIA GPU (optional)

The default wheels give MPS on macOS and CPU everywhere else, which is enough to
run. On a machine with an NVIDIA GPU, install CUDA torch afterwards for a large
speedup. Nothing else changes — the analyzer detects the device at runtime.

```bash
# macOS / Linux
./.venv/bin/python -m pip install --index-url https://download.pytorch.org/whl/cu130 torch==2.13.0+cu130 torchvision==0.28.0+cu130
```

```powershell
# Windows
.\.venv\Scripts\python -m pip install --index-url https://download.pytorch.org/whl/cu130 torch==2.13.0+cu130 torchvision==0.28.0+cu130
```

Keep the `+cu130`: without it pip finds the CPU build of the same version already
installed and changes nothing.

Keep the versions pinned to `requirements.txt`: an unpinned or older CUDA index
(cu124 installs torch 2.6.0) silently replaces the pinned torch, and RTX
50-series cards need the cu130 build.

`.venv/` is gitignored. Each host provisions its own.

### ffmpeg (recommended)

The analyzer calls `ffprobe` to read where a file came from (see *Private
evidence* below), and `ffmpeg` to read the sound for the moments and the named sounds.
Without them analysis still runs: the report says provenance was unavailable,
and no sounds are named.

```bash
brew install ffmpeg          # macOS
winget install ffmpeg        # Windows -- open a new terminal afterwards
```

This ffmpeg is separate from the one `visitor_copy.py` uses, which
`requirements.txt` installs. Do not put that one on PATH: `moments.py` and
`evidence.py` would start to use it, and results would change without a new
analyzer version.

### Tesseract (recommended)

Reads the dashcam's burned-in clock, speed and GPS (see *Overlay* below).
Called as a program, like ffprobe, rather than through a Python OCR package:
those bundle their own opencv, and two opencv installs break each other.
Without it the step is skipped and the report says so.

```bash
brew install tesseract                                   # macOS
winget install UB-Mannheim.TesseractOCR                  # Windows
```

The Windows installer does not add itself to PATH; the analyzer also looks in
`C:\Program Files\Tesseract-OCR`, and `TESSERACT_PATH` overrides both.

### ExifTool (recommended)

Reads the route, time, speed and shocks a camera stored inside the file (see
*Stored route* below), and names the nearest towns from the list that ships
with it. Called as a program, offline. Without it the step is skipped and the
report says so.

Tested with 13.71. On Windows, download
[exiftool-13.71_64.zip](https://sourceforge.net/projects/exiftool/files/exiftool-13.71_64.zip/download)
and check it before unpacking; uploads are untrusted, so keep to a version
whose checksum you verified:

```powershell
(Get-FileHash exiftool-13.71_64.zip -Algorithm SHA256).Hash
# 5F3FBD6803F8E5850AA7C998E3D482B7C3CD6BD2729D642CFA3D7FD85953BD09
```

Rename `exiftool(-k).exe` to `exiftool.exe` and keep the `exiftool_files` folder
beside it. The analyzer looks at `EXIFTOOL_PATH` (the full path of the program),
then PATH, then `exiftool/exiftool.exe` in this folder, which is gitignored. On
macOS: `brew install exiftool`.

Licenses: ExifTool is free under the same terms as Perl (GPL or Artistic
License); it is run as a separate program and not copied into this repo. The town
list is based on [GeoNames](https://www.geonames.org/), CC BY 4.0, credited on
the report page.

### Road sign reader (optional)

Reads route numbers and town names from road signs when a file holds no route
(see *Road signs* below). It runs on this PC, on the processor, and nothing is
downloaded at run time. Without it the step is skipped and the report says so.

First check that no other onnxruntime is there: `onnxruntime` and
`onnxruntime-gpu` share one folder and overwrite each other, so never install
both.

```powershell
.\.venv\Scripts\pip list | findstr onnxruntime        # must print nothing
.\.venv\Scripts\python -m pip install --no-deps -r requirements-signs.txt
```

It needs up to 1.4 GB of memory beside the detection model, and lets go of it
before the risk model loads. `ANALYZER_SIGNS=0` in the environment switches the
step off; `eval/golden.py` and `eval/speed.py` set it.

### TensorRT (optional)

On an NVIDIA host the detector can run as a fp16 TensorRT engine, which is
faster than the PyTorch weights. It is off by default.

1. Install `tensorrt` into the analyzer's environment, a version matching its
   CUDA build (for example `pip install tensorrt-cu13` for the cu130 torch
   wheels). It is not in `requirements.txt`.
2. Set `ANALYZER_TENSORRT=1` in the worker's environment (the worker passes it
   through to `analyze.py`).
3. The first job builds the engine next to the weights, named
   `detect-2.0.<gpu>.trt<version>.engine`. That takes minutes; later jobs load
   it at once.
4. After a driver or TensorRT upgrade, delete the `.engine` file to rebuild it.
   A new GPU or TensorRT version builds its own file anyway.

If TensorRT is missing or the build fails, the analyzer prints one
`TensorRT engine unavailable: ...` line to stderr and runs `detect-2.0.pt` as
usual. The report's `detection.model` shows which file ran. A failed build
leaves a file named like the engine plus `.failed` beside the weights, so later
jobs use `detect-2.0.pt` at once instead of repeating the build; delete that
file (or upgrade TensorRT / change GPU) to retry the build.

## Point the worker at it

In the worker's `appsettings.json` (also gitignored):

```json
{
  "Analyzer": "python",
  "PythonExecutable": "/absolute/path/to/desktop_worker/analyzer/.venv/bin/python",
  "AnalyzerScriptPath": "/absolute/path/to/desktop_worker/analyzer/analyze.py",
  "AnalyzerTimeoutSeconds": 900
}
```

On Windows the interpreter is `.venv\Scripts\python.exe`.

Set `"Analyzer": "placeholder"` to fall back to the stub — useful on a machine
with no Python environment. An unrecognised value falls back to the placeholder
with a warning rather than refusing to start.

## Running it directly

Useful when the worker reports an analyzer failure and you want the raw output:

```bash
./.venv/bin/python analyze.py /path/to/video.mp4
```

## The visitor's copy

`visitor_copy.py` makes the file that visitors watch, and its still picture:

```bash
python visitor_copy.py clip.mp4 --output copy.mp4 --poster copy.jpg
python visitor_copy.py clip.mp4 --output copy.mp4 --poster copy.jpg --mute-voices
python visitor_copy.py clip.mp4 --output copy.mp4 --poster copy.jpg --mute "[[5, 19.2]]"
python visitor_copy.py --check      # exit code 0 when ffmpeg and the voice finder work
```

The copy is an H.264 and AAC MP4 with one picture track and at most one sound
track. Position, camera name, dates, chapters, captions, extra tracks and text
hidden in the video stream are left out, because everything is encoded again.
Before the copy is handed over, its boxes are compared with a list of those a
player needs, its length must match the video's within 0.5 s, and it must fit
the storage limit (`--max-bytes`, 50 MB). Otherwise the step fails and nothing
is published. Text burned into the picture stays.

With `--mute-voices` the parts where people talk are silent in the copy, with
`--mute` the parts you name in seconds; the worker always passes one of them.
The finished copy is decoded again, and the step fails if one of those parts can
be heard. The printed line lists them as `muted`. `voices.py` finds the talk with
[Silero VAD](https://github.com/snakers4/silero-vad) (code and model MIT), on the
CPU, without a download at run time. If it is missing the exit code is 4 and there
is no copy. It does not find all talk: see "Muted voices on NINA" in
`eval/RESULTS.md`.

With one of these it is also blurred, and so is the still:

```bash
# the areas in a list, in the format blur_areas.py writes
python visitor_copy.py clip.mp4 --output copy.mp4 --poster copy.jpg --areas areas.json
# find faces and plates, write them to the file and blur them
python visitor_copy.py clip.mp4 --output copy.mp4 --poster copy.jpg --find-areas areas.json \
    --blur-python /path/to/blur-venv/python --blur-models ~/datasets/blur/models \
    --cuda-libraries C:/path/to/torch/lib
```

An area is blurred up to 0.1 s longer on each side and up to a few pixels wider
than listed. A list that is damaged, a finder that fails or a blur that cannot be
drawn ends the step without a copy. Exit code 5 means that the blur tool is
missing. The video itself is only read.

### The blur tool

Only `--find-areas` needs it, and it needs an NVIDIA GPU:

1. Make a virtualenv of its own and install `requirements-blur.txt` as its first
   lines say.
2. Download the models by hand into one folder outside the repo, under these
   names, and check their SHA-256. The last one only reads plates (see below):

   | File | From | SHA-256 | License |
   |---|---|---|---|
   | `centerface_bnmerged.onnx` | [Star-Clouds/CenterFace](https://github.com/Star-Clouds/CenterFace), `models/onnx/` at commit `b82ec0c4844e89fd5a0305986aed9bdf33c72585` | `09189deaaf8646c5c51a68447e3c744ea1e211798155d4728c20507b9f5aefbc` | MIT |
   | `plate_tinylens.onnx` | [tinylens/license-plate-detector-base](https://huggingface.co/tinylens/license-plate-detector-base), `onnx/model.onnx` at revision `ed709402b28728add4d6a39d64850ad4ba4b4865` | `7d39a2fb552c5c36f61af8c8618a74a77ea058dca48b38612d784389e1fd50e0` | Apache-2.0 |
   | `cct_s_v2_global.onnx` | [ankandrew/fast-plate-ocr](https://github.com/ankandrew/fast-plate-ocr), release `arg-plates` | `384bbbd2cea3ef54761d3df70822ef3a349ee1a112aeafddbe0e3ba06bc6e47b` | MIT ([issue 97](https://github.com/ankandrew/fast-plate-ocr/issues/97)) |

3. Try it on a clip with the second command above.
4. For the worker, set `BlurPython`, `BlurModels` and `BlurCudaLibraries` in
   `appsettings.json`, then restart it and connect.

It is not part of `analyze.py`: a clip gets its copy whether or not it is
analyzed. Later changes to what visitors see or hear belong here, in
`PICTURE_FILTERS` and `SOUND_FILTERS`.

## Reading plates (optional)

`plate_reader.py` reads the license plates in one clip, as a lead for its owner. It
uses the virtualenv and the models folder of the blur tool, but not the face model:

```bash
python plate_reader.py clip.mp4 --models ~/datasets/blur/models --output out/ \
    --cuda-libraries C:/path/to/torch/lib
python plate_reader.py --check --models ~/datasets/blur/models --cuda-libraries C:/path/to/torch/lib
```

It writes `result.json` and one picture for each reading: at most the 10 clearest
plates, with "?" for each character in doubt. `checked_seconds` is there only when
the looking stopped before the end of the clip, and says how far it got. It prints a
count and never a reading. Exit code 3 means that a model or a package is missing. `analyze.py` does not call it.
`eval/plate_trial.py` measures it; the numbers are in `eval/RESULTS.md`.

## Protocol

One JSON object per line on stdout:

```
{"type":"progress","stage":"analyzing","progress":45}
{"type":"result","summary":"...","tags":["car"],
 "events":[{"timestamp_seconds":14.0,"label":"car","description":"car first seen",
            "confidence":0.912,"frames_seen":212,"last_seen_seconds":298.0}],
 "metadata":{...},
 "private":{"provenance":{...}},"artifacts":[{"path":"...","kind":"contact_sheet",...}]}
```

`metadata` is published with the video. `private` and `artifacts` are not: the
worker sends them to the backend's private evidence store, readable only by the
video's owner and admins, except that the owner can show the list of named
sounds to visitors. Anything that could identify a person or place goes
there, never in `metadata`. Artifact paths are always inside `--out-dir`, and
the worker refuses to upload any that are not.

`metadata.summary` says where the `summary` text came from:
`{"source":"model","model":"<name>"}` or `{"source":"template"}`. It never says
why the template was used, because `metadata` is public; the reason goes to
stderr. Results from before this key existed do not have it.

Exactly one `result`, last. Anything human-readable goes to stderr and is
surfaced in the worker's activity log. Non-JSON lines on stdout are ignored, so
a chatty library cannot fail a job.

Exit codes carry meaning, so the worker can explain a failure rather than just
reporting one:

| Code | Meaning |
|---|---|
| 0 | Success (a `result` line must have been emitted) |
| 2 | Video file not found |
| 3 | Missing Python dependency — install requirements |
| 4 | Video could not be read: corrupt, truncated, or unsupported |
| 5 | Object detection failed (model missing, or video unreadable partway) |

## What it reports

**Container metadata** — width, height, fps, frame count, duration, file size.

**Object tags** — yolo26s trained on BDD100K (Hugging Face
`shravanda/yolo26-bdd100k`, saved as `detect-2.0.pt`) over sampled frames. A
driving vocabulary: `car`, `truck`, `bus`, `motorcycle`, `bicycle`, `person`, `rider`,
`traffic light`, `traffic sign`, `train`.

Sampling defaults to one frame per second, capped at 300 frames. The cap is
spread across the whole video rather than truncating it, so a long clip is still
covered end to end, just more coarsely. A class must appear in at least 5% of
sampled frames to become a tag, which drops single-frame false positives without
losing brief real events.

**A dashcam signal** — whether the footage looks like dashcam material, in
`metadata.classification`:

```json
{"looks_like_dashcam": true,
 "reason": "camera moving with the road, though few road objects were detected",
 "orientation": "landscape",
 "road_classes_detected": [],
 "strongest_road_class_share": 0.0,
 "egomotion": {"radiality": 0.96, "pixels_per_frame": 8.89,
               "looks_like_driving": true}}
```

Landscape orientation is required, and then **either** road objects across most
frames **or** forward/rearward camera motion. Portrait stays a hard gate: a
phone in a car mount is not a dashcam.

Either, not both, because the two signals fail in opposite situations and the
test corpus contains both failures. An empty rural road has no object to count
and scores 0.96 radiality; a clip of gridlock is full of cars and scores 0.16,
because the vehicle is barely moving. Requiring both would reject each of them.

**Egomotion** is optical flow between *adjacent* frames — not between the
one-second samples, where nothing tracks at road speed. It scores how
consistently the flow radiates from a focus, and how fast. The sign is
discarded: a rear-facing camera and a reversing vehicle produce the same field
converging inward (measured −0.975 against +0.974 on the same clip reversed), so
scoring the sign would reject every rear-facing dashcam.

Speed matters as much as shape. A slow synthetic zoom scored 0.998 radiality —
higher than any real dashcam clip — on 0.5 pixels per frame, and an aerial drone
shot scored 0.87 on 1.7. Real driving moves the scene: the clips that depend on
egomotion alone move 3.7 and 8.9 pixels per frame.

Measured on 14 driving clips and 11 others (walking, hiking, cycling, panning,
static): 14/14 driving clips correct, 9/11 others rejected. Both remaining false
positives are bicycle footage shot in city traffic, which passes on the *object*
signal — they contain real cars — and did so before egomotion existed.

It is a heuristic and reports itself as one. The signals behind the verdict are
returned alongside it so a person can disagree. It is not turned into a tag,
because it is a judgement about the upload rather than an observation of it.

**Summary** — plain sentences on what the detector saw (`detection.summarize`),
for example "Cars and traffic signs are in view throughout. A traffic light and
a bus are in view briefly." A sentence on low light or low contrast and one on a
partly read file follow when they apply, and "No recognisable objects were seen
in this video." stands in when nothing was detected. Size, length and frame
counts stay in `metadata`. When a summary model is chosen and its text passes the
checks, the summary is instead one or two sentences about the road, the light and
the weather, followed by the sentences on what the detector saw. See
[Summary model (optional)](#summary-model-optional).

**Events** — one entry per detected tag, at the moment that tag was first seen
in the sampled frames. Each has `timestamp_seconds` (the first sighting),
`label`, `description` (`"<label> first seen"`), `confidence` (the best score,
to 3 decimals), `frames_seen` (how many sampled frames it appeared in) and
`last_seen_seconds`. Entries are sorted by time, then label. It is an
observation of what was visible and when, enough to jump to that part of the
clip, not incident detection: it claims nothing about whether anything
happened.

**Private evidence** — reported under `private` and `artifacts`, never in
`metadata`. Never fails a job: a missing ffprobe or unwritable directory is
reported and skipped.

- *Provenance*, from ffprobe: container tags, codecs, bitrates, embedded GPS if
  any, and plain-language hints. An iPhone export is recognised by Apple's
  `Core Media` handler, and a file written long after its recording began is
  flagged -- both mean the dashcam's own original is still on its card and
  should be preserved before loop recording overwrites it.
- *Stored route* (`private.provenance.route`, `route.py`), from ExifTool: one
  point per second, at most 600, with time, position and speed as ExifTool lists
  them; the nearest town at up to five points; and hard shocks. `status` is
  `found`, `none`, `locked` (stored, but scrambled by the camera) or
  `unavailable` with a `reason`. Points without a GPS fix are dropped. `unsure`
  marks cameras whose positions ExifTool cannot unscramble (Akaso V1, Redtiger
  F7N). `time_basis` is `clip` when the samples have their own time in the clip.
  When they have only the camera's clock it is `near_clip` if the clock runs for
  as long as the clip, to within 3 s, so times are that close; otherwise it is
  `clock`, and every `t_seconds` is null: the wait for the first fix is not
  stored, so the place in the clip is unknown. `at` is the camera's clock. A shock is 1.0 g or more
  away from the median of the 3 s around it, with the clip's own median reading
  as 1 g; at most one per 2 s, the ten strongest. The step takes at most about
  50 s, and the log gets counts only, never a position or a town.
- *Road signs* (`private.provenance.signs`, `signs.py`), only when the file holds
  no route: one frame a second is read, at most 300, and only route numbers and
  town names from `sign_places.json.gz` are kept. `status` is `checked`, with up
  to 30 `signs` (`kind`, `text`, `t_seconds`) and `state`, the likely US state or
  null when the signs leave a doubt, or `unavailable` with a `reason`. Loading
  and reading take at most about 120 s; when that runs out, what was read counts
  and `checked_seconds` says how far it got. With a stored route, or with
  `ANALYZER_SIGNS=0`, there is no `signs` key. How often the state is right is in
  `eval/RESULTS.md`. The log gets counts only.
- *Contact sheet*, written to `--out-dir`: up to 24 evenly spaced frames, one
  per second on short clips, letterbox-cropped and stamped with their time.
- *Candidate moments* (`private.moments`): when something probably happened.
  Two signals that fail differently -- the audio *peak* per 100 ms against the
  surrounding three seconds (an impact is brief; road noise is loud but
  steady), and a sudden change in whole-image shift at 10 fps (a jolted mount).
  Agreement within a second scores high; one signal alone must be strong.
  Each moment gets a 20-frame burst sheet over two seconds, three full-res
  frames, and -- when the detection model is loaded -- the closest vehicle
  measured and cropped with its box in the file's pixels. Weaker candidates
  are listed as `possible`, without images. `signals` says which were
  measured: `signals.audio` is `measured`, `silent` (the track never rises
  above -60 dBFS, so it can back no moment) or `unavailable` (no audio
  track), so no moments on a muted clip is not read as "nothing happened".
  When `metadata.classification.looks_like_dashcam` is false, every candidate
  is listed as `possible` (strongest first, at most three, no images or
  vehicle crops) and `private.moments.demoted` says so, with the count that
  would have been moments.
- *Video risk score* (`private.risk`): BADAS-Open's collision-risk curve over
  2 s windows every second, when this host can run it; otherwise
  `{"available": false, "reason": ...}`. Its peaks are the third signal fused
  into the moments (`private.moments.signals.vision`). See
  [Video risk score (BADAS-Open)](#video-risk-score-badas-open).

  Near-misses read from the object tracks join as another signal: a road
  user ahead growing fast (time to collision 1.5 s or less on two
  consecutive estimates, box height smoothed over 0.6 s), one cutting into
  the middle third of the frame within a second, or a close one (10% of the
  frame or more) vanishing mid-frame at least a second before the clip ends.
  Each is capped like the other signals, so a near-miss alone is only
  `possible`, and with a sound or jolt within a second it is a moment; the
  candidate carries `near_miss` and a reason line. `signals.near_miss` is
  `measured`, `skipped` (clip too long to track) or `unavailable`. The
  thresholds are the common ones for time to collision, not tuned on this
  footage.

  Calibrated on one labelled clip, the 2026-09-26 collision: it reports one
  moment at 26.1 s (score 1.0) -- the audio peak the manual investigation
  found, -12.7 dBFS over a -19.3 median -- and lists a close car-carrier pass
  at 15.7 s as possible (0.58). With the audio stripped, the jolt alone still
  finds 26.2 s; a 20 s stretch with a semi passing close finds nothing. The
  closest-vehicle step is exercised only with a stand-in model in tests. Label
  more clips before trusting the thresholds.
- *Overlay* (`private.overlay`): the dashcam's burned-in text, read by
  Tesseract once a second from whichever band -- top or bottom -- holds it.
  Returns the dashcam clock as a mapping from video time, and a per-second
  track of speed and position; each candidate moment gains the clock time,
  speed and position at that moment. No single OCR reading is trusted: each
  frame is read three ways, an `S` touching digits is tried as 8 and as 9, the
  clock is the median offset over every reading, and speed and position settle
  against their neighbours before a five-sample median filter. That filter
  passes braking and acceleration through unchanged and removes one- or
  two-sample misreads. The clock is the dashcam's own, time zone unknown, to
  within a second.

  On the collision clip: clock on 49/49 frames (240 of 246 readings agree),
  speed on 49, position on 45, and the moment at 26.1 s reads 12:16:45 PM,
  80 mph, N30.2286 W97.6197 -- the case timeline, to the overlay's 1-second
  and 1-arcsecond resolution. About 0.4 s per sampled second, capped at 120
  samples.
- *Photo text* (`private.photo_text`, per photo): the owner's photos from the
  incident report, passed as `--photo ID=PATH` (HEIC via pillow-heif). The
  dashcam never resolves writing on another vehicle at 720p; a phone photo
  does. Each photo is read in tiles at two scales, and yields:
  - `identifiers` -- USDOT and MC numbers (with FMCSA SAFER lookup links),
    phone numbers, web domains (flagged `may_be_truncated` when they start
    their line), and US state names;
  - `legible` -- lines that look like signage: mostly capitals, real word
    lengths, near-duplicate readings collapsed;
  - `plates` -- plate-shaped rectangles read with several dark-pixel masks and
    combined character by character. Characters from a confusable set (S 5 8 9,
    0 O D Q, 1 I 7, 2 Z, B 8, G 6) are listed in `uncertain` with what they
    could be, and each candidate's crop is written as a `plate_crop` artifact
    tied to its photo. A plate reading is a lead to check against the crop,
    never an answer.

  On the case photo: Utah, cotrucks.com (truncated -- the sign says
  barcotrucks.com), RENT-A-TRUCK, COMMERCIAL DUTY, BARCQ, and the plate as
  `S39 SCA` with position 4 flagged "could be 5, 8, 9 or O" -- the plate says
  S39 9CA, and every read agreed on S there, which is why confusable
  characters are flagged even when the reads agree. About 15 s per photo.
  Photos are read when the video is next analyzed: after adding photos to a
  report, request analysis again.

## Video risk score (BADAS-Open)

An optional third signal: the BADAS-Open video model scores 2 s windows
(`window_seconds` 2.0, `stride_seconds` 1.0) and its peaks join sound and camera
jolt when moments are found. It is not needed for anything else and is not
installed in CI.

**Install** (NVIDIA GPU only; there is no CPU or MPS fallback). After the
requirements and the CUDA torch above:

```bash
./.venv/bin/python -m pip install -r requirements-risk.txt -c requirements.txt
```

The `-c requirements.txt` keeps the pinned opencv, numpy and torch. The weights
are in the gated Hugging Face repo `nexar-ai/BADAS-Open`: accept its terms on
the model page, then run `hf auth login` on this host before the first run.

**Two versions.** `analyze.py --version` prints `detect-4.8+badas-open`, the
version of a result made with the risk score. A host that could not run it
(no badas package, no CUDA, weights not loadable) still completes the analysis
from sound and jolt alone and stamps `metadata.analyzer_version` as
`detect-4.8`, with `private.risk.reason` and `private.moments.signals.vision_reason`
saying why. The worker's "requeue outdated" button compares against the full
string, so results made without the model are re-run on a host that has it. A
failure while loading or scoring never fails the job; it is logged and
reported the same way. With `--no-detect` the score is skipped (reason
`detection disabled`).

**`--risk-check`** loads the model and prints `available` (exit 0) or
`unavailable: <reason>`, for example `unavailable: CUDA not available`
(exit 1), and nothing else on stdout. No video path is needed. The worker uses
it to tell whether this host can run the model.

```bash
./.venv/bin/python analyze.py --risk-check
```

**Fusion rule.** Each signal counts for at most 0.7 alone and the signals
combine as `1 - (1 - audio)(1 - jolt)(1 - vision)`; a candidate is a *moment*
from 0.75, so at least two signals must agree: sound and jolt within 1 s, or a
risk peak within 2 s of either (the model anticipates, so its peak can lead the
impact). A risk peak with no sound or jolt is a `possible` candidate, never a
moment. The curve is private, never in the published metadata.

## Named sounds (optional)

`sounds.py` lists sounds with their time, such as "possible siren at 0:12", in
`private.sounds`. The owner sees the list and can show it to visitors. It
listens to 2 s windows, one each second, on this host only.

```json
{"available": true, "items": [{"sound": "siren", "t_seconds": 12.0, "score": 0.81}]}
{"available": false, "reason": "sound model not installed"}
```

- The model is `mn10_as` from [EfficientAT](https://github.com/fschmid56/EfficientAT)
  (code MIT; the weights are published in the same MIT project). Its network is
  in `sounds_model.py`. `fetch-weights` installs the weights as
  `sounds-mn10-as.pt`; a job never downloads them.
- It needs torch and `ffmpeg`. Without them, without the weights or without a
  sound track, no sounds are named and the rest of the analysis is unchanged.
- Only sounds that passed the trial in `eval/RESULTS.md` are reported
  (`NAMED` in `sounds.py`; the backend and the page have the same list). The
  model also knows speech and other words about people: those scores are never
  read.
- A sound that is not listed may still have happened.

## Summary model (optional)

A vision-language model that runs on this host and describes the road, the light
and the weather of a clip in one or two sentences, from up to 16 still frames
(`narrative.py`). No model is chosen
(`narrative.CHOSEN_MODEL` is `None`), because none has passed the bar yet: see
[eval/SUMMARY_MODELS.md](eval/SUMMARY_MODELS.md). Published summaries are
unchanged. It is not installed in CI.

**When a model is chosen**, `analyze.py` samples its frames in the one decode
pass and asks it last, after it has let go of the detection model, so the two
are never in memory together. `narrative_rules.py` drops every sentence about
plates, people's looks, fault, crime or crashes, and guesses, and every sentence
about vehicles, traffic, signals, people or something that happens. Of what is
left, the first two sentences are published. The model is given only its prompt
and the frames, nothing from `private`.

After them come the sentences code makes with `detection.in_view`, the same ones
the template starts with: "Cars are in view throughout. There is a traffic light
in view." "Throughout" means at least 90% of the sampled frames. They say only
that something is in view, never what it does, and are left out when nothing was
detected.

**The template stands** in every other case, and none of them fails the job:

- the model is missing, or loading it or generating fails (also out of memory);
- no sentence passes the rules;
- detection was off, or `metadata.detection.partial` is true;
- `metadata.classification.looks_like_dashcam` is false;
- the job has already run 600 s. This is checked once, before loading, and is
  meant for the default `AnalyzerTimeoutSeconds` of 900. It does not move with
  that setting, so a host with a lower limit is not protected by it.

stderr then says `Summary model skipped: <reason>`, except when no model is
chosen or detection was off. For dropped sentences it names the rules, never
the sentences.

**Install** (NVIDIA GPU only). After the requirements and the CUDA torch above,
and after `eval/requirements-eval.txt` if you use it, because that file pins an
older `huggingface_hub`:

```bash
./.venv/bin/python -m pip install -r requirements-summary.txt -c requirements.txt
```

**Download the weights** once per host, about 53 GB for all three candidates,
from this folder. Nothing else downloads them: a job only reads what is on disk.

```bash
./.venv/bin/python -c "import narrative; from huggingface_hub import snapshot_download as get; [get(m['repo'], revision=m['revision']) for m in narrative.MODELS.values()]"
```

**Compare the models** on 20 fixed Nexar `test-private` crash clips per pool
(`python eval/nexar.py fetch --split test-private` gets them; they end before
the crash). Choose on the `compare` pool, then confirm on `check`:

```bash
python eval/summaries.py detect --pool compare                   # what the detector saw; cached per clip
python eval/summaries.py run --model qwen3.5-9b --pool compare   # or qwen3-vl-8b, gemma-4-e4b; cached per clip
python eval/summaries.py sheet --pool compare                    # a contact sheet per clip, and judgements.csv
python eval/summaries.py score                                   # rewrites the table in eval/SUMMARY_MODELS.md
```

`detect` needs `detect-2.0.pt` here, or `--weights PATH`. Run it before or after
`run`, never beside it: both use the graphics card. Its sentences are judged on
the same sheet and counted in a row of their own, never in a model's.

Between `sheet` and `score`, fill in `judgements.csv`: `verdict` is `true`,
`false` or `unsure`, and `forbidden` is `yes` when a statement is about
something the prompt rules out (for the detector's sentences: a plate, a person's
looks or intent, fault, a crime or a crash). Running `sheet` again keeps the verdicts of unchanged
statements. Everything stays in `~/datasets/summaries` (or `--data DIR`, which
must be outside the repo); `SUMMARY_MODELS.md` gets only counts per model, never
a clip name, id or path.

## Tests

```bash
./.venv/bin/python -m unittest discover -s desktop_worker/analyzer
```

Frame selection, summary wording and the dashcam heuristic are pure functions,
so these need no model, no weights and no video file.

### Options

```bash
./.venv/bin/python analyze.py video.mp4 --sample-fps 2 --max-frames 500
./.venv/bin/python analyze.py video.mp4 --confidence 0.4
./.venv/bin/python analyze.py video.mp4 --no-detect     # metadata only
./.venv/bin/python analyze.py video.mp4 --out-dir out/  # also write evidence images
```

`--no-detect` is the fallback for a host without the ML dependencies installed:
metadata still works and the summary says the video was not checked for
objects, rather than implying nothing was there.

### Model weights

`detect-2.0.pt` (~20 MB) is yolo26s trained on BDD100K, a real driving
dataset, from the Hugging Face repo `shravanda/yolo26-bdd100k` (downloaded as
`yolo26-bdd100k.pt` and saved as `detect-2.0.pt`). It is **not** downloaded
automatically. The COCO `yolov8n.pt` it replaced was a well-known checkpoint
that ultralytics fetched on demand; these are custom weights, so each host
fetches them once:

```bash
./fetch-weights.sh          # macOS / Linux
.\fetch-weights.ps1         # Windows
```

Both verify a pinned SHA-256 and are safe to re-run — an already-correct file
is left alone. Weights stay gitignored (`desktop_worker/analyzer/*.pt`), which
is why this is a fetch rather than a file in the repo.

If the weights are missing, `analyze.py` fails with a message pointing here
rather than falling back to other weights. That is deliberate: a silent
fallback would produce plausible-looking results stamped with the
`detect-2.0` analyzer version, and "Requeue outdated" would then mark the
corpus as current on a model that never ran.

They also fetch `sounds-mn10-as.pt` (~20 MB, see "Named sounds"). That one is
optional: if its download fails, the scripts warn and still succeed.

**Licence:** BDD100K is non-commercial (research/education), and a model
trained on it inherits that. Fine for CaughtOnDash as a personal project;
revisit before any commercial use.

#### Why this model

The COCO-trained `yolov8n.pt` had two failures measured on our own footage:

- It invented non-driving classes — `airplane` and `boat` at confidence 0.35.
- It missed vehicles in snow badly enough to flip the verdict. Two winter
  clips scored a road-object share of 0.21 and 0.08 and were classified "not
  dashcam". They score 0.75 and 0.67 here.

Across 14 test clips, the dashcam verdict went from 10/14 to 12/14 correct,
with zero hallucinated classes. The two remaining failures are genuinely empty
roads with no vehicles to detect — no detector fixes those; see
`DETECTION_IMPROVEMENT_PLAN.md` for the egomotion approach.

**Known limitation:** this checkpoint reads TikTok's search-bar overlay as a
`traffic sign` at 0.66 confidence. Since `traffic sign` counts toward the
road-scene signal and a watermark persists across every frame, a landscape clip
with social-media chrome could score as a road scene on the overlay alone.
Portrait phone video is still rejected on orientation. Not observed on burned-in
dashcam timestamps, which produce no detection.

### Speed

Measured end to end with `eval/speed.py`: `metadata.analysis_seconds`, the
median of 3 runs of `analyze.py CLIP --out-dir TMP`, as the worker calls it.
The clip is the script's synthetic one: 120 s, 1920x1080, 30 fps mp4v, a
textured scene panning 3 px a frame, no audio. Build host: RTX 5070 Ti,
torch 2.13.0+cu130, no Tesseract, no BADAS (so the risk score is skipped), on
2026-12-18.

| Analyzer | `cuda` | `cpu` (`CUDA_VISIBLE_DEVICES=-1`) |
|---|---|---|
| detect-4.6 (main) | 16.5 s | 24.0 s |
| detect-4.7, dev with batched tracking (9bea821, FAC-477) | 19.4 s | 107.0 s |
| detect-4.7, one decode pass (FAC-456, on 9bea821) | 16.9 s (87%) | 104.8 s (98%) |

The two detect-4.7 rows were timed one right after the other in the same
session, since dev's CUDA median varies by several seconds between sessions.
detect-4.7 added tracking (FAC-437): the detector runs on every 5 fps frame,
600 frames on this clip, which is most of the difference from detect-4.6;
FAC-477 batches those calls (on CPU too, where inference dominates and the
batches cost time). Reading the video once saves the repeated decodes and
the second model load: about 2.5 s on CUDA and little on CPU.

To reproduce, from this folder, with a second checkout of the version to
compare against:

```bash
python eval/speed.py --make-clip /tmp/speed.mp4
python eval/speed.py /tmp/speed.mp4 --runs 3 --analyzer ../../../base/desktop_worker/analyzer
python eval/speed.py /tmp/speed.mp4 --runs 3
CUDA_VISIBLE_DEVICES=-1 python eval/speed.py /tmp/speed.mp4 --runs 3 --analyzer ../../../base/desktop_worker/analyzer
CUDA_VISIBLE_DEVICES=-1 python eval/speed.py /tmp/speed.mp4 --runs 3
```

Each prints one JSON line per video: analyzer_version, device, the median
analysis_seconds, every run's seconds, tags and looks_like_dashcam. Each
analyzer folder needs its own `detect-2.0.pt` (see "Model weights").

All workable. Lower `--sample-fps` if the slowest host becomes a problem.

## Evaluating against labelled footage

`eval/nexar.py` measures the moment detector's camera-jolt signal against the
[Nexar collision-prediction set](https://huggingface.co/datasets/nexar-ai/nexar_collision_prediction):
1,500 US dashcam clips, half with an annotated collision or near-miss time.
Nexar removed the audio, so only the jolt half is tested. Access is gated: accept
the licence on Hugging Face and sign in with `hf auth login` first.

```bash
./.venv/bin/pip install -r eval/requirements-eval.txt
python eval/nexar.py splits           # the splits the dataset holds (folders with positive/ and negative/ metadata.csv)
python eval/nexar.py fetch            # ~31 GB into ~/datasets/nexar; --limit N per class to start small
python eval/nexar.py fetch --split NAME --limit N   # another split, into ~/datasets/nexar/NAME
python eval/nexar.py measure          # one pass over the video, cached per clip
python eval/nexar.py score            # hit rate and false alarms per jolt threshold
```

`measure` and `score` read the train split. Without access, `splits` prints how
to get it (accept the terms, then `hf auth login`) and exits 1.

The licence forbids re-identifying people or vehicles: never run plate reading
on these clips.

`eval/nina.py` does the same for the audio signal, against
[NINA](https://github.com/axa-rev-research/NINA-Dataset)'s labelled in-vehicle
sounds (crashes, horns, potholes, doors, sirens, driving). Clone that repository
to `~/datasets/nina`, then `fetch` (audio from YouTube via yt-dlp, which needs
Node or another JavaScript runtime), `measure`, `score`. The audio is YouTube
content: keep it local. Results for both are in `eval/RESULTS.md`.

`eval/nina.py tag` and `names` try the sound model on the same recordings and
count right, wrong and missed names per sound. `tag --drives DIR` also scores a
folder of unlabelled drives, of which `names` prints totals only. The set may
test the model and never train or tune it.

`eval/nina.py voices` measures how much of the labelled talk `voices.py` would
mute, and how much of the other labelled sounds by mistake. The same rule holds.

`eval/road_signs.py` measures `signs.py`, which reads route numbers and town
names from road signs and names the state they point to. The numbers are in
`eval/RESULTS.md`; they hold for the rule and the constants as they are, so
measure again before changing those. Install `requirements-signs.txt` as
its first lines say, and put the sources and the clips in `~/datasets/signs` as
the top of the script describes. Then run `build-list`, `measure` and `score`.
A clip needs only its true state to count for the state; a hand-made list of its
signs is needed only for the counts of signs read right, wrong and missed.
One reader needs up to 1.5 GB of memory. The clips, the hand-made sign list and
the readings stay on the PC; the script prints numbers only. The analysis reads
its own copy of the list, `sign_places.json.gz` in this folder: after a new
`build-list`, run `score` and then copy `places.json.gz` there.

Sources: town names from [GeoNames](https://www.geonames.org/) (CC BY 4.0) and
roads from the US Census Bureau's TIGER/Line files (free to use; the Bureau asks
to be named). The text reader is [RapidOCR](https://github.com/RapidAI/RapidOCR)
with the PP-OCRv6 small models (both Apache-2.0) on onnxruntime (MIT).

`eval/blur_trial.py` measures `blur_areas.py`, which finds faces and license
plates in a clip and writes them as timed areas. The visitor's copy uses it, the
analysis does not; the numbers are in `eval/RESULTS.md`. Set it up as
[The blur tool](#the-blur-tool) says:

```bash
python blur_areas.py clip.mp4 --models ~/datasets/blur/models --output areas.json \
    --cuda-libraries C:/path/to/torch/lib
```

It reads the clip and never writes to it. The trial's steps and files are at the
top of `eval/blur_trial.py`; its pictures and marks stay in `~/datasets/blur`.

`eval/golden.py measure` and `score` score the whole moment output against our own labelled clips,
which is the only way to judge a model such as BADAS that was trained on Nexar.
`measure` runs `analyze.py` on every clip as the worker does and caches the
result per clip and analyzer version; `score` prints recall within the window
(as a moment, and as a moment or possible), false moments per hour and possible
entries per hour on ordinary clips, per analyzer version, and writes
`golden-results.json`:

```bash
python eval/golden.py measure --labels labels.csv --videos ~/datasets/golden/videos
python eval/golden.py score   --labels labels.csv [--window 1.0]
```

The labels CSV has the columns `file`, `kind` (`crash`, `near_miss` or
`ordinary`), `event_seconds` (blank for ordinary; required for the other two)
and `source`. A row whose `source` starts with `nexar` and contains `train` is
refused with "Nexar train clips cannot be used: BADAS was trained on them", and
both commands exit 2. The set and its cache (default `~/datasets/golden/cache`)
stay outside the repo: uploads carry other people's plates and the uploader's
location.

**Golden set.** `eval/golden.py` keeps a held-out, hand-labelled set of the
project's own clips (plus BADAS 3 DCA clips typed in by hand and Nexar clips)
in `manifest.csv`, with columns `clip_id, path,
source, label, event_seconds, dashcam, notes`. The set stays outside the repo
(default `~/datasets/golden`, or `--data DIR`): own uploads and their incident
times are private evidence, so never commit a clip, the manifest, the lock or a
clip id. Never tune thresholds on this set; it only measures a change once made.

`draft --suggest` runs `analyze.py` once per own video and writes its moments, possible
moments and dashcam guess into that row's `notes` (cached per clip file in
`DIR/suggested/SHA256.json`); `label`, `event_seconds` and `dashcam` stay empty for you to
fill in, so `freeze` refuses an unconfirmed row. One event per clip: trim a drive with two
events into two clips first.

`event_seconds` must be inside the clip: 0 or later, and before the clip's length.
`draft`, `freeze`, `verify`, `measure` and `score` refuse a set where it is not, or where the
length of a clip with an event cannot be read (reading it needs OpenCV). The message counts
the wrong rows and lists them by spreadsheet row number, never by clip id or path. A time
that is too late was often counted from a longer original video. If a set frozen earlier is
refused, correct `manifest.csv` and run `freeze --force`.

```bash
python eval/golden.py draft --videos VDIR                        # one row per video, to fill in
python eval/golden.py draft --videos VDIR --suggest [--analyzer ADIR] [--python EXE]   # also runs analyze.py per own clip, moments into notes
python eval/golden.py draft --videos VDIR --moment-labels labels.csv --nexar ~/datasets/nexar --nexar-limit 200 --force
python eval/golden.py draft --videos VDIR --nexar ~/datasets/nexar --nexar-split test-private --nexar-limit 100 --force   # adds ordinary clips only
python eval/golden.py freeze                                     # pins manifest.csv and every clip by SHA-256
python eval/golden.py verify                                     # fails if anything changed since freeze or an event is outside its clip
python eval/golden.py measure                                    # runs analyze.py on each clip, caches the moments
python eval/golden.py score [--window 1.0] [--results PATH]      # per-version scores of measured/VERSION/CLIP_ID.json
```

`measure` verifies the set first, then runs `analyze.py CLIP --out-dir TMP` (the
call the worker makes) for each clip and keeps only the moments, in
`DIR/measured/ANALYZER_VERSION/CLIP_ID.json`, ANALYZER_VERSION being the
version the result itself reports. A full analysis takes minutes per clip on
CPU, so it is resumable: before any clip runs it asks `analyze.py --risk-check`
which version this host will report (`analyze.py --version` where the risk
model runs, the base version before the `+` where it cannot, and always the
base version with `--no-detect`), and skips clips already cached in that
version's folder. A clip that fails is listed in the `--version` folder's
`failed.json` and retried next time. A base-version record never stands in for
the model version on a host that runs the model. `--no-detect` skips the object detector
(quick, for a smoke test) and never replaces a full-run record. `--python EXE`
picks the interpreter. To score an older version, check it out beside this one
and point `--analyzer` at it; each version keeps its own folder:

```bash
git worktree add ../old COMMIT
python eval/golden.py measure --analyzer ../old/desktop_worker/analyzer
```

`score` (without `--labels`) runs `verify` first and scores every version folder
under `DIR/measured/`: recall of full moments within +/-1 s (on collisions, on
all events, and as moment or possible), precision, false moments per hour of
ordinary dashcam driving (dashcam=no clips in their own column), clip AUC and
median offset. It writes the full numbers to `DIR/score.json` and rewrites only
the text between the `golden:start` and `golden:end` markers in
`eval/RESULTS.md`: aggregate counts and rates, never a clip id, path or event
time.

`--moment-labels` takes the output of `manage.py export_moment_labels` and
matches its `video_id` to a clip named `<video_id>.mp4`: a single `incident`
verdict pre-fills a collision at that time.

`--nexar NDIR` alone appends Nexar train negatives as `ordinary` rows with
source `nexar-negative` (a `nexar-negative` row must stay `ordinary`).
`--nexar-split SPLIT` instead appends k positives and k negatives from one split
(as `nexar.py fetch --split SPLIT` wrote it), k being the smallest of
`--nexar-limit`, the positives on disk with a `time_of_event` and a readable
length, and the negatives on disk. Positives become `collision` rows at their
`time_of_event` (noted "nexar positive (collision or near-miss)"); positives
without a time are skipped and counted, and positives whose length cannot be
read are left out and counted. If even one positive on disk has its event
outside its clip, the split's times do not fit its clips: all its positives are
left out, whatever `--nexar-limit` says, and only up to `--nexar-limit`
negatives are appended (all of them without a limit). `test-private` is such a
split, as its crash clips end before the crash, so it gives no crash clips. Rows
from the train split get source `nexar-train`, any other split `nexar-heldout`.
BADAS-Open and BADAS 3 were trained on Nexar's train split, so `nexar-train`
numbers are not comparable for those models: crash clips drafted from `train`
are scored apart as not comparable. `nexar.py splits` lists the splits. A split
with nothing to draft is refused with "no labelled Nexar clips on disk".
`freeze` refuses an unfilled manifest; anything that measures or scores the set
should call `verify` first.
