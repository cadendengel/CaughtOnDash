# Making the analyzer better — a plan, not a tweak

> **Status (2026-12-18): the main steps below have shipped.** The BDD100K
> detector (`detect-2.0`, yolo26s trained on BDD100K) and the egomotion signal
> are both in `desktop_worker/analyzer/detection.py`. The verdict is now
> **landscape AND (road objects OR forward/rearward egomotion)**: either signal
> is enough, so an empty road passes on egomotion and busy traffic passes on
> objects. Measured on our labeled clips (from `desktop_worker/analyzer/README.md`):
> 14/14 driving clips correct, 9/11 others rejected. The current analyzer
> version is `detect-4.6`. The analysis below is kept as history of why these
> changes were made; it describes the verdict as it was *before* they shipped.
> What is still open is marked in "If egomotion proves insufficient" and
> "Recommended sequence".

## The problem, precisely

The dashcam classifier decides `looks_like_dashcam` from two signals
(`desktop_worker/analyzer/detection.py`):

1. a road object (car/truck/bus/…) present in **≥ 50%** of sampled frames
   (`DASHCAM_ROAD_SHARE = 0.5`), and
2. landscape orientation.

This equates "dashcam" with "busy traffic," which is wrong for any quiet road.
Measured on our own test corpus:

| clip | road-object share | verdict | reality |
|---|---|---|---|
| Whiteout conditions (snow) | 1.00 | ✅ dashcam | correct |
| Snow-lined lanes (snow) | 0.083 | ❌ "intermittently" | **wrong** — empty rural road |
| Low winter sun | 0.208 | ❌ "intermittently" | **wrong** — quiet road |

The two snow clips land on opposite sides of the verdict, so **it is not the
snow** — it is traffic density. An empty snowy lane is still dashcam footage;
there just aren't vehicles to count.

## Why threshold tuning is a dead end

The night fix lowered `DEFAULT_CONFIDENCE` 0.5→0.35 and floored the sample count.
That helps *faint* objects. It cannot help *absent* ones, and it has a cost:

- At 0.35 the analyzer already hallucinates `airplane`, `boat`, `teddy bear` on
  road clips. Lower it further and moderation gets noisier.
- Every condition (night, snow, rain, fog, tunnel) wants its own threshold, and
  they conflict. That is a treadmill, not a roadmap.

The object count is a **proxy** for the real question. It should corroborate the
verdict, not be the gate.

## The sustainable signal: camera egomotion

The defining property of a dashcam is not what it sees but **how it moves**: a
forward-mounted camera on a moving vehicle produces a characteristic optical-flow
field — the scene streams outward from a vanishing point near the horizon. This
is independent of weather, lighting, and traffic density, so it correctly passes
an empty snowy road and correctly rejects a handheld portrait video of a room.

### Implementation sketch (in the existing analyzer)

The analyzer already samples frames and has OpenCV available. Add an egomotion
pass alongside detection:

1. On the sampled frames, compute sparse optical flow (`cv2.goodFeaturesToTrack`
   + `cv2.calcOpticalFlowPyrLK`) or dense flow (`cv2.calcOpticalFlowFarneback`)
   between consecutive samples.
2. Fit a focus-of-expansion: forward driving yields flow vectors that radiate
   from a stable point roughly on the horizon. Score how radial + consistent the
   field is across the clip.
3. Combine into the verdict: `looks_like_dashcam = strong_egomotion AND landscape`,
   with the object share kept as a secondary/corroborating signal and surfaced in
   the reason (so a human can still see it).

This is a bounded, self-contained addition to `detection.py` — no new model, no
GPU requirement, runs on the frames already decoded. Estimated a few days
including tuning against a labeled set of our clips (dashcam vs handheld vs
static).

### If egomotion proves insufficient

Fallbacks, in increasing cost:
- ~~Upgrade the detector~~ — **done**: the detector is now yolo26s trained on
  BDD100K, a driving dataset (`detect-2.0`), instead of the COCO YOLOv8n.
- Confidence-weight the object share instead of a hard count.
- Fine-tune a small scene classifier on labeled dashcam frames (the highest
  ceiling, the most effort).

## Why this pairs with the requeue-all we just built

Any of these changes the analyzer output for existing videos. That is exactly
what version-aware **requeue-all** is for: bump `ANALYZER_VERSION` in `analyze.py`
(e.g. `detect-1.0` → `detect-2.0`), deploy the new analyzer, press **Requeue
outdated**, and the whole corpus re-runs onto the new algorithm — skipping
anything already current. The version stamp + requeue button make the analyzer
safely iterable, which is the precondition for "ever-improving."

## Recommended sequence

1. ~~**Label a small ground-truth set** from our own clips (dashcam / not) — needed
   to measure any change honestly. Without it, every tweak is a guess.~~
   **Done**: 14 driving clips and 11 others.
2. ~~**Prototype the egomotion score** in `detection.py`, measure against the set.~~
   **Done**: 14/14 driving, 9/11 others.
3. ~~If it clears the bar, ship it as `detect-2.0`, requeue-all, spot-check.~~
   **Done**: shipped; the analyzer is now at `detect-4.6`.
4. Keep the object signal as corroboration, never the sole gate. **Shipped
   differently**: the object signal is not only corroboration but one of two
   sufficient signals (road objects OR egomotion), both behind the landscape
   check.
