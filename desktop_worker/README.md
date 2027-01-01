# Desktop Worker

Claims dashcam videos from the backend, downloads them, analyzes them locally,
and reports the results back.

Runs on Windows and macOS from a shared core. GPU is an accelerator, never a
requirement — the analyzer uses CUDA, Apple Silicon MPS, or CPU depending on
what the host has.

## Layout

```
src/
  CaughtOnDash.Worker.Core/        net8.0   — services, models, protocol. All logic.
  CaughtOnDash.Worker.Core.Tests/  net8.0   — unit tests, no Python required
  worker/                          net8.0-windows — WPF host
  CaughtOnDash.Worker.Mac/         net8.0   — Avalonia host
analyzer/                          Python 3.12 — the analysis itself
```

Everything meaningful lives in `Core`; the two host projects are thin UI shells
over the same `WorkerSession`. WPF cannot build on macOS, which is why the
Avalonia host exists.

## Build and run

```bash
# macOS
dotnet run --project src/CaughtOnDash.Worker.Mac

# Windows
dotnet run --project src\worker\CaughtOnDash.Worker.csproj

# tests (either platform)
dotnet test src/CaughtOnDash.Worker.Core.Tests
```

Analyzer setup — Python version, dependencies, and the optional CUDA upgrade —
is in [`analyzer/README.md`](analyzer/README.md).

## Test coverage

CI's **Desktop worker (.NET)** job measures how much of
`CaughtOnDash.Worker.Core` the tests run. Each run's **Summary** page on GitHub
shows the line and branch percent, a table of every file and the ten riskiest
untested methods. The WPF and Avalonia window projects are not measured,
because no test project references them. Low coverage does not fail the job.

To measure it locally, from `desktop_worker/src`:

```bash
dotnet test CaughtOnDash.Worker.Core.Tests --collect:"XPlat Code Coverage" --results-directory TestResults
python ../../.github/scripts/worker_coverage.py TestResults
```

Windows Application Control can block the instrumented DLL. Every test then
fails with `An Application Control policy has blocked this file` and the report
shows 0%; read the numbers from the CI run instead.

First measurement, 2026-12-22: **26.0% of lines** (576 of 2,216) and 30.2% of
branches.

The five riskiest untested parts on that date, none of which a test runs:

1. `WorkerApiClient.DownloadVideo`: if it breaks, jobs fail at the download, or
   a wrong SHA-256 gets the video flagged as not matching its upload and the
   report photos skipped.
2. `WorkerLoopService.HeartbeatLoop`: if it breaks, the worker stops showing as
   online, and a job that reports no progress for two minutes looks stuck and
   can be freed and run a second time while this worker is still analyzing it.
3. `WorkerLoopService.JobProcessingLoop`: if it breaks, the worker can look
   online while queued videos are never claimed, or take jobs on a host whose
   risk model cannot run although `RequireRiskModel` is on.
4. `PythonAnalyzer.AnalyzeAsync`: if it breaks, every analysis fails, or a hung
   analyzer is not stopped at its timeout or on cancel and holds up the queue
   and the GPU.
5. `WorkerApiClient.UploadArtifact`: if it breaks, jobs still complete but their
   reports are missing evidence images, which the worker then deletes, so the
   video has to be analyzed again.

## Configuration

`appsettings.json` beside the host project, gitignored because it holds the API
token:

```json
{
  "BackendUrl": "https://your-backend",
  "ApiToken": "the WORKER_API_TOKEN from the backend environment",
  "WorkerId": "caden-desktop-1",
  "WorkerName": "Caden Desktop",
  "Analyzer": "python",
  "PythonExecutable": "/absolute/path/to/analyzer/.venv/bin/python",
  "AnalyzerScriptPath": "/absolute/path/to/analyzer/analyze.py",
  "AnalyzerTimeoutSeconds": 900,
  "RequireRiskModel": true,
  "BlurPython": "/absolute/path/to/the/blur/venv/python",
  "BlurModels": "/absolute/path/to/the/two/models",
  "BlurCudaLibraries": "/absolute/path/to/torch/lib"
}
```

The three `Blur` settings are needed while the backend's `REQUIRE_COPY_APPROVAL`
is on, which is the default; see [The visitor's copy](#the-visitors-copy). `BlurCudaLibraries` can be left
out when CUDA 13's libraries are on `PATH`.

`"Analyzer": "placeholder"` skips Python entirely and returns stub results —
useful for exercising the queue on a host with no Python environment. It is the
default, so a misconfigured worker still runs rather than failing to start.

With the Python analyzer, the worker runs `analyze.py --risk-check` once at start;
if the video risk model cannot run on this host and `RequireRiskModel` is true
(the default), it stays online but takes no jobs and logs why. Set it to `false`
to keep a Mac or CPU host analyzing without the risk score.

## The window

Both hosts (the WPF window on Windows, the Avalonia window on macOS) show the
same two-column window: one grouped queue on the left, and **Now running** and
**Activity** stacked on the right.

**Nothing runs until you press Connect.** The worker does not start when the
app launches. The header has one switch: **Connect** while disconnected,
**Disconnect** while connected. Until you connect, the worker polls for no jobs
and sends no heartbeats; the queue list still loads and refreshes, so you can
review uploads before connecting. The one other way to connect is **Queue for
analysis**: approving videos while disconnected connects the worker so the batch
does not sit there.

The queue groups every video into four bands:

| Group | What is in it |
|---|---|
| **Running** | The video being analyzed (shown as `Stuck` if its worker went quiet) |
| **Queued** | Approved videos waiting their turn, run top to bottom |
| **Needs review** | Uploads nobody has approved yet; nothing runs until you start them |
| **Failed** | Videos whose analysis failed |

Tick the rows you want, then use the action bar under the list:

- **Select all** / **Clear** — tick or untick every row.
- **Preview** — opens the highlighted row's video in your browser (with no row
  highlighted, the first ticked row, then the first row of the list).
- **Up** / **Down** — move the ticked videos one place within their group. They
  apply when the ticks are all in **Queued** or all in **Needs review**; the new
  order is sent to the backend and decides the run order.
- **Skip** — rejects the ticked videos: they are never analyzed.
- **Queue for analysis** — approves the ticked videos and queues them. For
  ticked **Failed** videos the button reads *Retry*, and it shows the count of
  ticked videos (for example `Queue 3 for analysis`).

**Skip** and **Queue for analysis** appear when the ticks are in **Needs
review** or **Failed**.

The header above the list has three more buttons: **Free stuck** (puts videos
back in the queue when the worker that claimed them has gone quiet), **Requeue outdated** (queues videos
analyzed by an older analyzer version again) and **Refresh** (reloads the queue
now).

The queue refreshes by itself every 10 seconds, and your ticks and highlighted
row survive a refresh.

The **Now running** card shows the job's name, stage and progress bar only while
a job is running. Otherwise it says one of:

- `Not connected. Nothing runs until you connect.`
- `Connected, waiting for a job.`
- `Worker is not configured.` (the backend URL or API token is missing)

## How a job flows

0. **Approval.** An upload starts under **Needs review**
   (`approval_status` `pending_review`). It is not claimable until someone
   queues it — from the window (**Queue for analysis**, which calls
   `POST /api/videos/worker/jobs/<uuid:job_id>/approval/` with the worker token)
   or with the site's owner/admin approve control. Only approved videos are
   returned by `/api/videos/worker/jobs/next/`, in the priority order set by
   **Up** / **Down** (`POST /api/videos/worker/jobs/reorder/`). A skipped
   (rejected) video is never returned.

While connected, the worker then runs:

1. Poll `/api/videos/worker/jobs/next/` every 15 seconds (only while connected)
2. Claim it — the backend rejects a second claim on the same job
3. Download the video to a temp working directory, hashing it as it arrives
4. Run the analyzer, forwarding progress to the backend as it goes
5. Upload any evidence images the analyzer wrote to the backend's private store
6. Report results — with the download's SHA-256 and the private provenance
   beside the public metadata — or report the failure with its stage
7. Delete the downloaded file and the evidence images, including after a failure

A heartbeat goes out every 10 seconds throughout, carrying the current stage and
progress. It is sent over the WebSocket `/ws/worker/`, authenticated with the
bearer token in the `Authorization` header. When the socket cannot deliver (it
cannot connect, or the backend does not acknowledge the beat), the worker falls
back to `POST /api/videos/worker/heartbeat/` for that beat and retries the
socket later with a growing delay. If the socket is rejected (close code 4401,
or a 401/403 on connect) the worker keeps using HTTP until you disconnect. A worker that dies mid-job leaves its video in `processing`; the
backend treats that as stale after two minutes (`STALE_PROCESSING_MINUTES` in
`backend/apps/videos/worker_services.py`) and lets it be re-queued.

## The visitor's copy

Beside the analysis jobs, a connected worker makes the file that visitors watch,
for every public or unlisted clip that has none, or whose owner changed the muted
parts, whether or not the clip is approved for analysis:

1. Ask `POST /api/videos/worker/copies/claim/` for a clip, every 15 seconds
2. Download the original and run `analyzer/visitor_copy.py` on it. The backend says
   whether to find the voices and mute them, or which parts to mute
3. Send the copy, its still and the list of silent parts to `POST /api/videos/worker/copies/<uuid:video_id>/`,
   or report the failure to `.../fail/`
4. Delete the local files

It handles one clip at a time and the script runs below normal priority. A failed
clip is tried again after 10 minutes, three times in all; a claim that is never
finished is given out again after 30 minutes. A new clip whose copy failed stays
hidden from visitors and its owner can still open the original.

Faces, plates and what the owner marked are blurred in the copy and its still:

- The claim has `areas` (`{"width", "height", "areas": [{"start", "end", "box", "kind"}]}`,
  or null when they were never set) and `areas_version`. Both are missing while the
  backend's `REQUIRE_COPY_APPROVAL` is off and the clip has no areas; such a copy is not
  blurred.
- With a list, also an empty one, exactly that list is blurred and nothing is looked
  for, so an area the owner removed stays removed. This needs no blur tool.
- With `areas` null the worker looks for faces and plates, blurs them and sends the list
  as `areas` with the copy, at most 20,000 areas. This needs the blur tool.
- `areas_version` goes back with the copy. When areas are stored, a copy without it or
  with an older one is refused with 409, and the clip is tried again with the new list.

The blur tool is a second Python with two models and needs an NVIDIA GPU. Set it up as
[`analyzer/README.md`](analyzer/README.md#the-blur-tool) says and name it in
`appsettings.json` (`BlurPython`, `BlurModels`, `BlurCudaLibraries`). When it is needed
and missing, that one clip is reported as failed, the log says `No more copies for
visitors until the blur tool is set up`, and the worker makes no copies, also not of
other clips, until it is restarted and connected again. Analysis goes on as usual. A copy that
could not be blurred is never sent.

It needs `"Analyzer": "python"` and the packages in `analyzer/requirements.txt`,
which bring their own ffmpeg and the voice finder. Without them the log says `Not making copies for
visitors`, analysis goes on as usual, and new public clips keep waiting. After
installing them, disconnect and connect again. What the copy holds is described in
[`analyzer/README.md`](analyzer/README.md#the-visitors-copy).

### Reading plates when an owner asks

On the private incident report the owner of a clip can ask for its plates to be read.
When no copy is waiting, the same loop asks `POST /api/videos/worker/plates/claim/`,
runs `analyzer/plate_reader.py` on the original and sends the result with its pictures
to `POST /api/videos/worker/plates/<uuid:video_id>/`, or a fixed failure code to
`.../fail/`. The retry rules are those of a copy. No plate is written to the log, and
the local files are deleted afterwards, also when it failed.

It needs the three `Blur` settings and one more model in the `BlurModels` folder,
`cct_s_v2_global.onnx`: see [`analyzer/README.md`](analyzer/README.md#the-blur-tool).
Without it the log says once `Not reading plates on this PC`, no request is taken, and
copies go on as before.

## What the analyzer reports

Real container metadata — resolution, fps, frame count, duration — and object
tags detected over sampled frames with yolo26s trained on BDD100K, a driving
dataset (`shravanda/yolo26-bdd100k`, shipped as `detect-2.0.pt`). Detected tags
are published to the video's `tags` with source `ai`, which is what the feed
renders and what search indexes.

`events` list each detected tag once, at the time it was first seen. That is an
observation of what was on screen and when, not incident detection. The fields
are described in [`analyzer/README.md`](analyzer/README.md).

## Logs

The Activity Log panel shows the current session. The same lines also go to a
file that outlives the process:

```
Windows   %LOCALAPPDATA%\CaughtOnDash\logs\worker.log
macOS     ~/Library/Logs/CaughtOnDash/worker.log
Linux     ~/.local/state/CaughtOnDash/logs/worker.log
```

The path is printed as the first line of the log itself, so it can be found
without remembering the table above. Files roll at 2 MB, five kept.

Near the top of every run is the effective configuration:

```
Worker mac-1 (Mac) -> backend https://caughtondash.onrender.com, token set (44 chars), analyzer python
```

That line exists because "which backend is it actually talking to" has been the
first question in most of this project's worker problems, and the token is
reduced to a length so a log can be pasted somewhere without leaking one.

Logging never throws: an unwritable location disables file output and the
worker carries on. If the file is missing, the console line says why.

## Troubleshooting

**Heartbeats appear to be rejected** — read the log file before assuming the
backend is at fault. `Connection refused` means nothing is listening at
`BackendUrl`, which is a different problem from a 401.

**Every request returns 401** — `ApiToken` does not match `WORKER_API_TOKEN` on
the backend. They are separate from user authentication; Clerk settings do not
affect the worker.

**Jobs are found but never claimed** — usually a stale build. Check that the
worker log prints a real job id rather than all zeros.

**"Analyzer is missing a Python dependency"** — the venv exists but
`requirements.txt` was not installed into it, or `PythonExecutable` points at
system Python instead of the venv.

**The queue is always empty** — a video only becomes claimable once its upload
completes (`status='ready'`). A record whose upload failed stays `pending` and
is skipped. A ready upload is also not claimable until it is approved: look
under **Needs review** in the window and queue it with **Queue for analysis**.
A video you skipped (rejected) is never claimed. Also check that the worker is
connected: nothing is polled until you press **Connect**.
