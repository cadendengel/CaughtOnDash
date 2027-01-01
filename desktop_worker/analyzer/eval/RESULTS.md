# Nexar evaluation results

Camera-jolt signal (moments.py, detect-4.6) against the Nexar collision-prediction
training set, measured 2026-09-29: 1500 clips, 750 positive (collision or
near-miss, event time annotated), 750 negative. No clip has audio, so only the jolt
half of a moment is tested. Hit = a jolt within +/-1.0s of the labelled event.

Reproduce with `python eval/nexar.py score` after `fetch` and `measure`.

| jolt z >= | hit rate | by chance | negatives flagged | false alarms / min | median offset |
|---|---|---|---|---|---|
| 4 | 94.3% | 79.6% | 100.0% | 48.27 | +0.24s |
| 6 | 88.1% | 55.2% | 98.1% | 25.42 | +0.25s |
| 8 | 80.5% | 37.2% | 91.7% | 15.23 | +0.27s |
| 10 | 73.1% | 26.6% | 77.7% | 10.27 | +0.27s |
| 12 | 67.2% | 20.1% | 65.2% | 7.51 | +0.27s |
| 15 | 59.1% | 14.6% | 49.7% | 5.24 | +0.27s |
| 20 | 49.6% | 10.1% | 36.0% | 3.46 | +0.30s |
| 30 | 33.9% | 6.0% | 25.1% | 2.02 | +0.27s |

- Positives with no jolt near the event: 1 (median peak z there: 19.8).
- The clip's strongest jolt is the event in 49.2% of positives.
- A clip's peak jolt separates positive from negative clips with AUC 0.680 (0.5 = coin).

## Reading

- The jolt is genuine evidence at an event: roughly three times the chance rate at every threshold.
- Alone it does not flag incidents: ordinary driving produces a z >= 12 jolt about every 8 seconds.
  This is the measured case for requiring sound and jolt to agree (SINGLE_SIGNAL_MAX).
- The jolt lags the labelled time by a median ~0.27 s, inside AGREE_SECONDS (1.0).
- Jolt-only `possible` entries (z >= 8) would appear on ~92% of ordinary clips like these.
  Not changed yet: that depends on how often a sound coincides with a random jolt,
  which needs footage with audio.

# NINA audio results

Audio signal (moments.audio_rises, detect-4.6) against NINA's labelled in-vehicle
sounds, measured 2026-09-29. Of NINA's 212 YouTube source videos, 129 could still
be downloaded; 83 are removed or private, and they held almost all the crash
labels, so only **10 crash segments** remain. Reproduce with
`python eval/nina.py fetch`, `measure`, `score`.

Share of labelled segments holding a rise of at least 8 dB (full audio strength):

| sound | segments | rise >= 8 dB |
|---|---|---|
| door | 3 | 100% |
| pothole | 115 | 47% |
| talking | 34 | 35% |
| crash | 10 | 30% |
| music | 17 | 24% |
| horn | 13 | 23% |
| meteo (rain, hail) | 77 | 18% |
| driving | 18 | 17% |
| sirens (ambulance, fire, police) | 275 | 0-3% |

A 2 s stretch of ordinary driving holds a rise of >= 3 dB 48% of the time, >= 5 dB 17%,
>= 8 dB 5%, >= 10 dB 0% (156 stretches).

## Reading

- Everyday sounds, potholes, doors and talking above all, trip the audio signal about
  as readily as crashes do. Alone, the sound is as weak as the jolt: the evidence for
  requiring both runs in both directions.
- Too few crash segments survive to measure the audio hit rate.
- `score` also combines these with Nexar's jolts assuming independence. That estimate
  (about 325 false moments per hour) contradicts the only paired audio-and-video data
  there is: the production corpus re-run on detect-4.6 produced no false moments. The
  two datasets come from different cameras and microphones and do not combine; the
  estimate is kept as a bound, not used for tuning.
- No thresholds changed. Tuning the fused rule needs footage with sound and picture
  recorded together: the owner's own labelled moments, or re-fetched DoTA/CCD sources.

# Named sounds on NINA (2026-12-29)

EfficientAT's `mn10_as` (`sounds.py`) on the same in-car recordings: the 129 videos
that can still be downloaded, 14.1 hours of sound. The settings were fixed before
the run and not changed after it: 2 s windows, one each second, a sound is named at
a score of 0.5. The set tests the model and never trains or tunes it. Reproduce with
`python eval/nina.py fetch`, `tag`, `names`.

A sound passes when at least 7 of 10 judged names are right, on at least 10 names
from at least 3 videos.

| sound | right | wrong | right share | missed | labelled | not judged | videos judged | result |
|---|---|---|---|---|---|---|---|---|
| horn | 9 | 32 | 22% | 5 | 13 | 86 | 14 | below the bar |
| skid | 0 | 0 | n/a | 5 | 5 | 2 | 0 | too few to judge |
| siren | 264 | 0 | 100% | 72 | 275 | 293 | 16 | passes |
| impact | 0 | 0 | n/a | 10 | 10 | 0 | 0 | too few to judge |

Right: the strongest window of the name overlaps a matching label. Wrong: it overlaps
only other labels. Not judged: nothing is labelled there. Missed: a matching label
that no window naming the sound overlaps.

The same settings on 26 openly licensed drives, which have no labels: 22 have sound,
0.34 hours together, and no sound was named in any of them.

- **Only the siren is reported.** Horn, skid and impact are left out.
- 31 of the 32 wrong horns are on a labelled siren: an emergency vehicle's own horn, or
  the siren taken for one. The labels cannot tell which.
- The model missed all 10 crashes and all 5 skids, so silence about them means nothing.
- About one labelled siren in four is missed. Of the 293 siren names where nothing is
  labelled, 292 are in the 16 videos that have labelled sirens, and 1 in the other 113.
- The sirens come from few recordings: one video gives 85 of the 264 right names.

# Muted voices on NINA (2026-12-30)

Silero VAD 6.3 (`voices.py`) on the labelled in-car recordings that can still be
downloaded. The settings were fixed before the run and not changed after it: threshold
0.3, 300 ms added on each side, gaps under 1 s joined. Reproduce with
`python eval/nina.py fetch`, `voices`.

The bar: at least 90% of the labelled talking time is muted. **It is met: 93.4%.**

| labelled sound | recordings | parts | seconds | muted |
|---|---|---|---|---|
| talk | 26 | 34 | 107 | 93.4% |
| all other sounds | 125 | 533 | 4541 | 0.8% |
| meteo | 60 | 77 | 1812 | 0.7% |
| pothole | 51 | 107 | 112 | 6.8% |
| driving | 17 | 18 | 107 | 0.0% |
| music | 13 | 17 | 87 | 3.9% |
| police | 8 | 39 | 289 | 0.4% |
| scream | 6 | 7 | 6 | 52.6% |
| horn | 6 | 13 | 11 | 25.6% |
| ambulance | 5 | 160 | 1264 | 0.1% |
| firetruck | 5 | 76 | 823 | 0.0% |
| acceleration | 2 | 2 | 10 | 0.0% |
| tire | 2 | 5 | 6 | 33.3% |
| crash | 2 | 10 | 13 | 30.6% |
| door | 2 | 3 | 1 | 23.5% |

Seconds are counted, not parts. Other sounds within 1 s of labelled talk are left out.
Labels that overlap are counted once in the row of all other sounds.

- The sample is small. Drawing whole recordings again gives a likely range of 89% to 98%,
  so the true share may be just under the bar.
- One recording was missed completely. The page therefore never promises that all talk is gone.
- Short loud sounds suffer most: about a quarter of the horns and a third of the crash and
  tire sounds, on 30 s together. Talk that nobody labelled may be part of that.
- On 12 unlabelled open drives with sound, 0.19 hours together, 9.7% is muted, right or not.

# Paired sound-and-picture footage: none left publicly (2026-09-30)

Testing the fused rule needs crashes with sound and picture recorded together.
`eval/dota.py` runs the full rule on DoTA's 2,724 ego-involved crash clips, but
**all 188 of DoTA's YouTube source videos are now removed or private** (checked
2026-09-30; YouTube's oEmbed lookup confirms 404/403, while still-listed videos
return 200). CCD's clips are rebuilt from 10 fps frames and carry no audio. The
tool is kept in case the sources resurface or local copies turn up.

Until then, the only paired, labelled footage is the owner's own: moment
verdicts recorded in the incident report (`export_moment_labels`).

[//]: # (golden:start)
# Golden set results

Generated by `python eval/golden.py score`; edit nothing between the golden markers.

Set: manifest `3ecb11075b9c`, frozen 2026-12-29T20:11:42+00:00, 320 clips.

| source | collision | near_miss | hard_brake | ordinary | total |
|---|---:|---:|---:|---:|---:|
| own | 4 | 0 | 0 | 16 | 20 |
| nexar-heldout | 0 | 0 | 0 | 100 | 100 |
| nexar-train | 100 | 0 | 0 | 100 | 200 |

Dashcam: 319 yes, 1 no.

Hit = a full moment within +/-1 s of the labelled event. Recall is per clip; precision = full moments near their clip's event / all full moments; false moments per hour count full moments on ordinary clips by dashcam yes/no; clip AUC ranks each clip's peak score (moments and possible), event clips against ordinary ones.

Nexar clips have no audio: their moments can only come from vision and jolt.

| version | coverage | collision recall | event recall | moment-or-possible recall | precision | false moments/h ordinary | false moments/h not dashcam | clip AUC | median offset | no moments data | no duration | stale |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| detect-4.8 | measured 120/120 | 100.0% (4/4) | 100.0% (4/4) | 100.0% (4/4) | 7.8% (4/51) | 56.03 | 48.98 | 0.926 | -0.25s | 0 | 0 | 0 |

### By source

The table above leaves out nexar-train clips; they are scored here only.

| version | source | coverage | event recall | moment-or-possible recall | false moments/h ordinary |
|---|---|---|---|---|---|
| detect-4.8 | own | measured 20/20 | 100.0% (4/4) | 100.0% (4/4) | 26.19 |
| detect-4.8 | nexar-heldout | measured 100/100 | n/a | n/a | 106.02 |
| detect-4.8 | nexar-train (not comparable: BADAS-Open and BADAS 3 were trained on it) | measured 200/200 | 33.0% (33/100) | 56.0% (56/100) | 109.64 |

The 20 own rows are openly licensed drives found online; each label was checked by looking at the pictures.

By kind of source: 13 from an open media library, 7 from a public web archive.

By sound: 7 with sound that can be heard, 13 without (4 have no sound track, 9 a silent one).

| version | own drives | clips | event recall | moment-or-possible recall | false moments/h ordinary | false moments/h not dashcam |
|---|---|---|---|---|---|---|
| detect-4.8 | with sound | 7 | 100.0% (4/4) | 100.0% (4/4) | 59.75 | 48.98 |
| detect-4.8 | without sound | 13 | n/a | n/a | 23.54 | n/a |

All four collisions are in drives with sound, and the ordinary rate with sound rests on two clips of two minutes together, so the two rows do not show what sound adds.

Held out: never tune thresholds on this set.
[//]: # (golden:end)

# Road signs and the likely state (2026-12-29, round 2 on 2026-12-30)

`signs.py` read route numbers and town names from road signs, and named a state
when they pointed to one clearly. The bar: the right state in at least 9 of 10
clips that get one, judged on at least 10 such clips from at least four states.

**The bar is met: 16 of 17 states were right (94%), from 69 clips, and the right
ones are in nine states.** Round 1 alone missed it (only 7 clips got a state).
The margin is small: one more wrong answer would have missed it (15 of 17), and
round 2 alone is 9 of 10, exactly the limit. The rule is the same in both rounds,
and the analysis uses it as it was measured, for the owner's report only.

Reproduce with `python eval/road_signs.py score` for all counted clips, or add
`--set score` (round 1), `--set round2` or `--set tune`. All clips are openly
licensed drives whose place is known. The rule was settled on the tuning clips
and committed before the reader saw a new one.

| clips | read | state given | right | wrong | no state named | states the right ones are in |
|---|---|---|---|---|---|---|
| tuning, 22, as of round 1 | 17 | 3 | 3 | 0 | 14 | 1 |
| tuning, 22, all read | 22 | 3 | 3 | 0 | 19 | 1 |
| round 1, 39 new, as of round 1 | 27 | 7 | 7 | 0 | 20 | 4 |
| round 1, 39 new, all read | 39 | 7 | 7 | 0 | 32 | 4 |
| round 2, 30 new | 30 | 10 | 9 | 1 | 20 | 6 |
| **counted: round 1 and round 2** | **69** | **17** | **16** | **1** | **52** | **9** |

Tuning clips do not count. The 69 counted clips were filmed in 22 states: 9 in
round 1 and 16 in round 2, three of them in both.

Signs read, for the clips of round 1, which have a hand-made list:

| | clips with a list | signs a person can read | read right | missed | kept text on no listed sign |
|---|---|---|---|---|---|
| as of round 1 | 27 | 183 | 66 | 117 | 24 |
| all read | 39 | 203 | 68 | 135 | 30 |

A sign is right when something on it was kept, and missed when nothing was. "Kept
text on no listed sign" counts each kept route or town that is on no sign of the
hand-made list near that time. No sign was listed for round 2, so its clips count
for the state only.

## Round 2

- The 30 drives come from 30 videos under a Creative Commons licence, found by a
  script and picked by the title and description of their page, which name the
  road or the towns. The true state was written down before the reader saw the
  clip. All are drives on an interstate or turnpike, some partly on other roads.
- Five minutes of each were read, from two minutes into the video. Every drive
  that was picked was read and counted. Two are below 720p.
- They come from 9 uploaders. The 10 that got a state come from 5 of them, half
  from one.
- The one wrong answer came from words on the roadside that are also the names of
  towns in another state.
- Nobody looked at the pictures, so a caption printed on a video was checked for
  by position instead, once: without the text read 4 or more times in one spot,
  all 17 states stay the same.
- One 300 s clip took at most 110 s on the processor, one at a time, on Python
  3.13 with the pinned opencv-python 5.0.0.93 and numpy 2.5.1.

## Reading

- The state is rarely given: 17 of 69 counted clips.
- With every listed sign read perfectly the rule names a state in only 17 of the
  39 clips of round 1 (all right).
- The 12 round 1 clips and 5 tuning clips that round 1 had no time to read were
  read in round 2. None of them got a state.
- Most drives have too few signs. Signs are also missed because each must be read
  in two samples, one second apart, and because small shields stay unreadable.
- Shop names and parts of street names that are also the name of a town somewhere
  are the main source of wrong text.
- In round 1, one 300 s clip took 75 to 270 s on the processor, two or three at a
  time on a shared PC. Some clips were read on the graphics card instead (same
  model), which took about 85 s.
- The round 1 sign list was made by Claude agents from one frame every two
  seconds, with closer looks at single frames, without seeing what the reader had
  found. No person has checked it.
- Round 1 was tried on Python 3.11 with opencv-python 5.1.0.95 and numpy 2.4.0,
  not the versions pinned for the analyzer. Its readings were kept, not redone.

# Faces and plates in the open drives (2026-12-30)

`blur_areas.py` looks for faces and license plates five times a second and holds
each find until the next one. The bar: at least 80% of the marks a person can
read or recognize are covered, for faces and for plates, judged on at least 30
marks of each.

**The bar is not reached, because faces cannot be judged: the drives show only 3
faces a person could recognize. Plates are covered in 31 of 31 marks. There is no
night footage at all.** Nothing was added to the product.

Reproduce with `python eval/blur_trial.py score`.

| | light | pictures | readable marks | different people or vehicles | covered | share | wrong blurs | per picture | marks that cannot be read | verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| faces | day | 225 | 3 | 2 | 3 | 100% | 87 | 0.39 | 60 | too little to judge |
| faces | night | 0 | 0 | 0 | 0 | - | 0 | - | 0 | too little to judge |
| plates | day | 225 | 31 | 16 | 31 | 100% | 56 | 0.25 | 294 | reached |
| plates | night | 0 | 0 | 0 | 0 | - | 0 | - | 0 | too little to judge |

A mark is covered when at least 80% of its box is inside the areas of that
moment. A wrong blur is an area that touches no mark of its kind, readable or not.

## How it was done

- 225 pictures, nine from each of 25 open drives, taken by a fixed rule half way
  between two looks of the detector. Five are black because the footage is.
- 388 marks, made before either model saw a drive and locked by checksum. A Claude
  agent made them by eye from enlarged pictures. No person has checked them.
- Nothing was tuned: the thresholds are the ones the models come with. The drives
  are in the golden set, so they only measure. No Nexar clip was used.
- Models: CenterFace for faces (MIT) and tinylens license-plate-detector-base for
  plates (Apache-2.0 for code and weights). The model of FastALPR was not used:
  its maker has not confirmed a license for the weights.

## Time and memory

- 10 to 262 s per clip on an RTX 5070 Ti, 48 s per minute of video on average. A
  minute at 2592x1588 took 136 s, a 30 s clip at 1080p about 15 to 20 s.
- At most 4.62 GB of private memory. The first run ended without an error message
  at the change to the largest picture size, after 15 clips in one process;
  probably it met the memory limit of the session, about 4.7 GB. The other ten
  clips were measured in a second process, with the same marks and settings.
- The memory of one process adds up over picture sizes, so a product would need one
  process per clip. In a new process both models take 2.4 GB for one 720p picture
  and 3.3 GB for one at 2592x1588, before the video is decoded.

## Reading

- The plate result is thin. 31 marks is one more than the least that counts, and
  they are 16 vehicles: one parked van alone gives 8 marks. Which plates count as
  readable was a judgement; a few were close calls.
- Of the marks that cannot be read, 80 of 294 plates and 4 of 60 faces were covered.
- Wrong face blurs are mostly on trees, clouds, tail lights and the inside of the
  car. Wrong plate blurs are mostly on bumpers and other parts of cars; one covers
  about a quarter of the picture, and one hides a house number.
- A few wrong plate blurs may be on far plates that were not marked. The marks
  were not changed afterwards, so the count is an upper limit.
- To judge faces and night, other footage is needed: with people near the car, and
  with drives after dark.

# A steadied copy of a clip: not added (2026-12-30)

Tried: vid.stab in ffmpeg 9.0.2, to offer a copy that shakes less. **The bar is
missed in both rounds, so the site and the worker have no such copy.**

The bar, written down before measuring: at least five drives that really shake
(95th percentile of the jitter at least 1.0), the median jitter falls by at least
30%, at most one drive in five gets worse, and no frame has an uncovered edge.

Jitter is the frame-to-frame movement of the road scene (10% to 60% of the
height) minus its 31-frame moving mean, in pixels at 640 wide. The mean per drive
is compared. 12 of the 20 open drives of the golden set shake enough to count.
Longer drives were measured on their middle 30 s.

| | drives | median change | worse | uncovered frames |
|---|---|---|---|---|
| the bar | at least 5 | -30% or better | at most 20% | 0 |
| round 1 | 12 | -23% | 3 (25%) | 0 |
| round 2 | 12 | -21% | 4 (33%) | 0 |
| round 1, without repeated frames | 7 | 0% | 3 (43%) | 0 |
| round 2, without repeated frames | 7 | +1% | 4 (57%) | 0 |

"Repeated frames" marks drives where more than one frame in ten is the same as
the one before. They stutter rather than shake, and smoothing the stutter is where
nearly all of the gain is. This split was added after round 1.

| drive | repeated frames | jitter before | 95th percentile before | after, round 1 | after, round 2 |
|---|---|---|---|---|---|
| 1 | yes | 2.24 | 4.80 | 1.01 (-55%) | 0.99 (-56%) |
| 2 | yes | 2.08 | 6.14 | 0.72 (-65%) | 0.72 (-65%) |
| 3 | yes | 1.57 | 4.98 | 0.62 (-60%) | 0.53 (-66%) |
| 4 | no | 1.11 | 3.25 | 1.10 (0%) | 1.14 (+3%) |
| 5 | yes | 0.99 | 3.30 | 0.56 (-43%) | 0.54 (-46%) |
| 6 | yes | 0.84 | 2.07 | 0.52 (-39%) | 0.46 (-45%) |
| 7 | no | 0.82 | 2.02 | 0.54 (-34%) | 0.58 (-29%) |
| 8 | no | 0.59 | 1.33 | 0.54 (-9%) | 0.54 (-8%) |
| 9 | no | 0.57 | 1.24 | 0.58 (+2%) | 0.57 (0%) |
| 10 | no | 0.53 | 1.22 | 0.59 (+12%) | 0.61 (+16%) |
| 11 | no | 0.47 | 1.68 | 0.49 (+3%) | 0.50 (+5%) |
| 12 | no | 0.46 | 1.08 | 0.41 (-12%) | 0.41 (-12%) |

## Reading

- The tool and the measurement work: on a clip with strong shake added by us the
  jitter fell from 10.57 to 0.28, and without zoom the edge check found 218
  uncovered frames of 300.
- Without repeated frames these drives shake little, and the tool adds a little of
  its own: the same clip without added shake went from 0.24 to 0.27. The 10% zoom
  is part of that, because it enlarges every movement.
- Round 1: `vidstabdetect=shakiness=5`, then `vidstabtransform` with
  `optalgo=gauss:smoothing=15:maxshift=<width/50>:maxangle=0.0087:zoom=10:optzoom=0`.
- Round 2: the same with `smoothing=30`, the best of eight settings on 13 other
  openly licensed drives that are not in the golden set. There too it missed the
  bar: median -16%, 6 of 13 worse.
- Passing traffic counts partly as shake, so small changes mean little.

# Reading plates from a video, as a lead (2026-12-30)

`plate_reader.py` follows each plate, reads its 15 clearest pictures and lets the
reads vote on every character. A character in doubt is "?". The bar: of the
characters shown without "?", at least 95% are right, on the open drives and on
made-up plates, each on its own. Fewer than 50 characters that can be checked, or
fewer than 8 vehicles, on the drives would have been too little to judge.

**The bar is reached on both. But a reading is rare: only 16 of the 67 plates that
the eye can read at least partly got one, and 3 of 40 were read whole.**

Reproduce with `python eval/plate_trial.py score`.

| | open drives | made-up plates |
|---|---|---|
| shown characters that are right | 82 of 82 (100.0%) | 728 of 738 (98.6%) |
| the same, with O as 0 and I as 1 | 82 of 82 (100.0%) | 733 of 738 (99.3%) |
| characters in doubt ("?") in the readings | 28 of 110 (25.5%) | 171 of 909 (18.8%) |
| readable characters that are shown and right | 82 of 401 (20.4%) | 728 of 2578 (28.2%) |
| readings with nothing wrong in them | 16 of 16 (100.0%) | 132 of 142 (93.0%) |
| whole plates read without "?" and right | 3 of 40 (7.5%) | 50 of 400 (12.5%) |
| readable plates that got a reading | 16 of 67 (23.9%) | 142 of 400 (35.5%) |
| different vehicles with a reading that can be checked | 11 | 142 |
| shown characters where the eye could not tell | 0 | 0 |
| readings of plates nobody can read (could not be checked) | 0 of 147 | - |
| readings of something that is not a plate | 0 of 7 | - |
| verdict | reached | reached |

A plate here is one unbroken stretch in which it was followed, so a vehicle can
count more than once. A whole plate counts only where the eye could tell every
character. 543 more stretches had fewer than four pictures and were left out.

## How it was done

- The settings were chosen on 400 made-up plates, then frozen: at least 35 pixels
  wide, 4 reads, a mean probability of 0.9 and 60% of the reads agreeing. The rule
  was the most right characters with at least 99% right. It was 98% at first and
  was raised for more margin before a drive or a test plate had been read.
- The test used 400 other made-up plates and 25 open drives (34.6 minutes, 221
  stretches). Each was read once. No Nexar clip was used and nothing was tuned on
  a drive.
- A Claude agent wrote down by eye what each plate in the drives says, and it was
  locked by checksum before the reader ran. No person has checked it. Where the eye
  could not tell, for example E from F or D from Q, the character is "?".
- A character outside A-Z and 0-9, such as the first one on a Chinese plate, is not
  in the truth, so a reading that shows a letter for it counts as wrong.
- Reader: cct_s_v2_global of fast-plate-ocr, the reader FastALPR uses (MIT for code
  and weights, as its maker says in issues 97 to 99). Finder: tinylens
  license-plate-detector-base (Apache-2.0). FastALPR's own finder was not used: its
  maker has not confirmed a license for the weights.

## Time and memory

- Finding took 26 s per minute of video on an RTX 5070 Ti, with at most 1.82 GB of
  private memory. Reading all 621 plates took 41 s on the processor.

## Reading

- 82 characters from 11 vehicles is thin. With none wrong of 82, the true share of
  wrong characters may still be up to about 4%.
- On made-up plates most mistakes in the tuning set were O for 0 and I for 1. The
  text next to a reading must keep saying that it is a lead.
- No drive shows the night well enough to judge it apart.
