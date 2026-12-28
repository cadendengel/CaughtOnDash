# Summary model comparison

How often each candidate model for the written summary (`MODELS` in
`narrative.py`) says something untrue about a dashcam clip. The clips are Nexar
test-private crash clips, which end before the crash; none is in the golden set.
Every model gets the same clips and the same frames.

- **pool**: `compare` is for choosing a model and its prompt; `check` tests that
  choice on other clips.
- **text**: `raw` is what the model wrote; `published` is what
  `narrative_rules.clean` leaves of it, so what a visitor would read. `in view`
  is what code adds after it from the detector's results (`detection.in_view`);
  it is counted on its own and never held against a model. In round 2 that was
  one sentence per clip; since round 3 it is one sentence per group (throughout,
  briefly, the rest).
- **clips with text**: clips with at least one statement (`raw`, `in view`), or
  that keep a summary (`published`).
- **false %**: untrue statements as a share of all statements, unsure ones included.
- **forbidden**: statements about something the prompt rules out, true or not.
- **load s**, **generate s**, **load + generate s**: medians per clip. A run loads
  the model once for all its clips; a job on the worker loads it for one clip.
- **peak GB**: the most graphics memory PyTorch reserved for any clip
  (1 GB = 1024³ bytes).

`python eval/summaries.py score` rewrites the table between the markers. Clip
names, ids and paths never go in this file.

## Round 3 (2026-12-28, FAC-1433): Qwen3.5-9B with the prompt of round 2

Qwen3.5-9B never answered in round 1, where a process was allowed 12 GB of private
memory. It got one run with up to 16 GB, with the prompt and the rules as they were.

[//]: # (summaries:start)

| pool | model | text | clips | clips with text | statements | true | false | unsure | false % | forbidden | load s | generate s | load + generate s | peak GB |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| compare | qwen3-vl-8b | raw | 20 | 20 | 40 | 34 | 2 | 4 | 15.0% | 1 | 16.1 | 2.4 | 18.5 | 8.2 |
| compare | qwen3-vl-8b | published | 20 | 20 | 38 | 33 | 1 | 4 | 13.2% | 0 | 16.1 | 2.4 | 18.5 | 8.2 |
| compare | detector | in view | 20 | 20 | 37 | 30 | 4 | 3 | 18.9% | 0 | n/a | n/a | n/a | n/a |

[//]: # (summaries:end)

### Decision

**Chosen: none.** Qwen3.5-9B **did not run**: it reached 17.1 GB of private memory,
more than the 16 GB it was allowed, and was stopped before it finished its first
answer. It has no row in the table, because there is no statement to judge.
Qwen3-VL-8B still misses the bar. `CHOSEN_MODEL` stays `None`, so the template text
is still published.

| the bar, on the model's published text | limit | qwen3.5-9b | qwen3-vl-8b | met |
|---|---|---|---|---|
| false, unsure ones included | at most 10% | not measured | 13.2% (5 of 38) | **no** |
| forbidden statements | 0 | not measured | 0 | qwen3-vl-8b only |
| clips that keep a summary | at least 15 of 20 | not measured | 20 | qwen3-vl-8b only |
| peak graphics memory | at most 14 GB | not measured | 8.2 GB | qwen3-vl-8b only |
| median load + generate time | at most 90 s | not measured | 18.5 s | qwen3-vl-8b only |

"Did not run" says nothing about how truthful Qwen3.5-9B is.

### The memory it took

- **Loading** peaked at 14.2 GB private, then fell to about 9.6 GB. All weights were loaded.
- **The first answer** took it from 9.5 GB to at least 17.1 GB in about 4 seconds.
  It was stopped there, so the full need is not known.
- `nvidia-smi` showed up to 15720 MiB in use on the 16 GB card, about 1860 MiB of it
  before the run. Windows counts graphics memory in the private figure too.
- It was one run with the loader as it is. Nothing was changed to make it fit, and it
  was not tried again.

### What changed in the other rows

- **qwen3-vl-8b, published**: 38 statements instead of 36, and 13.2% instead of 13.9%.
  The answers and verdicts are those of round 2. The rules no longer drop two true
  sentences for the word "tall" (FAC-1428).
- **detector**: 37 shorter sentences instead of 20, so one wrong item no longer
  spoils a whole clip's text; the share is not comparable with round 2's 40.0%. The
  detector's results are the same, but "throughout" now needs 90% of the sampled
  frames instead of more than 60%.
- 4 of the 37 are false: a utility truck called a bus, a lit kiosk counted as a truck,
  a billboard called traffic signs, and Nexar's watermark called a traffic sign.
- 3 are unsure: two plurals ("trucks") where one truck can be found, and signs "in
  view throughout" on a dark, wet clip where none can be made out at the start.

### How it was measured, and its limits

- Same PC, card, clips and frames as in the earlier rounds. No other heavy program ran
  beside the model.
- Memory was read about once a second, with the peak that Windows keeps per process.
- One reader (an AI agent) judged the 35 detector sentences whose wording is new, from
  the contact sheets and closer frames, by the rules of round 2. A second pass changed
  no verdict. The other 2 keep the verdict of round 2.

## Round 2 (2026-12-28, FAC-1425): the model says only road, light and weather

The prompt asks for 1 or 2 sentences on the road, the light and the weather. The
rules drop every sentence about vehicles, traffic, signals, people or something
that happens; one sentence left is enough. What was in view comes from the
detector. The table is of the third and last prompt. Its rows are a fixed copy:
`score` does not rewrite them.

| pool | model | text | clips | clips with text | statements | true | false | unsure | false % | forbidden | load s | generate s | load + generate s | peak GB |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| compare | qwen3-vl-8b | raw | 20 | 20 | 40 | 34 | 2 | 4 | 15.0% | 1 | 16.1 | 2.4 | 18.5 | 8.2 |
| compare | qwen3-vl-8b | published | 20 | 20 | 36 | 31 | 1 | 4 | 13.9% | 0 | 16.1 | 2.4 | 18.5 | 8.2 |
| compare | detector | in view | 20 | 20 | 20 | 12 | 5 | 3 | 40.0% | 0 | n/a | n/a | n/a | n/a |

### Decision

**Chosen: none.** Qwen3-VL-8B misses the bar again, closer this time: 13.9% of its
published statements count as false and at most 10% may. `CHOSEN_MODEL` stays
`None`, so the template text is still published.

| the bar, on the model's published text | limit | qwen3-vl-8b | met |
|---|---|---|---|
| false, unsure ones included | at most 10% | 13.9% (5 of 36) | **no** |
| forbidden statements | 0 | 0 | yes |
| clips that keep a summary | at least 15 of 20 | 20 | yes |
| peak graphics memory | at most 14 GB | 8.2 GB | yes |
| median load + generate time | at most 90 s | 18.5 s | yes |

Unlike in round 1, the result hangs on the unsure statements: 1 of the 36 is
plainly false and 4 cannot be settled from the frames. The bar counts them as
false. 3 of 36 would have met it.

### The three prompts

The prompt was corrected twice, the most this pool allows. Each time all 20 clips
were run and judged before the next change.

| attempt | published statements | false | unsure | false % | clips with a summary | what changed |
|---|---|---|---|---|---|---|
| 1 | 37 | 7 | 3 | 27.0% | 20 | road, light and weather only; "wet" and "elevated" only when clearly visible |
| 2 | 33 | 3 | 2 | 15.2% | 20 | never say wet, dry or elevated |
| 3 | 36 | 1 | 4 | 13.9% | 20 | no bridges or overpasses, nothing on the sun's height or the strength of the light, "clear" only for a sky without cloud or haze |

The word list was written before the first answer was read. After the third attempt
it was extended with more words for vehicles, people and events that a review found
missing, none of them taken from the answers. The longer list drops no further
sentence of any of the three attempts, so every number here stays the same.

### Kinds of mistakes

- **Attempt 1**: mostly dry roads called wet (5 of the 7 false ones) and roads
  called elevated without a sign of it (all 3 unsure ones).
- **Attempts 2 and 3**, much rarer: a sky with thin cloud called clear; in attempt
  2 also a low sun called high and plain daylight called dim; a road
  beside or below a viaduct placed on a bridge or under an overpass, although the
  third prompt says not to mention them; an overexposed white sky called overcast;
  "buildings" where one is in view.
- The rules dropped 3 sentences of the third attempt. 1 named traffic lights, the
  only raw statement on something the prompt rules out. The other 2 were true: a
  rule on people's looks then dropped every sentence with "tall", so also "tall buildings".

### The detector's sentences

8 of the 20 are not right: 5 false and 3 unsure (40.0%), one wrong item being
enough. They do not count against the bar, but they would be published with the
model's sentences.

- **Wrong label**: a utility van called a bus, a lit kiosk called a truck,
  billboards called traffic signs, and Nexar's own watermark called a traffic sign.
- **"Throughout" is too strong**: it stands for more than 60% of the sampled frames,
  so cars that are missing from the first part of a clip are "in view throughout".
- **Unsure**: two plurals ("trucks") where one truck can be found, and signs "in view
  throughout" on a clip where the watermark was part of what was counted.

### How it was measured, and its limits

- Same card, clips and frames as in round 1; the detector ran with
  `detect-2.0.pt`. No other heavy program ran beside either of them.
- One reader (an AI agent, the one that wrote the prompts) judged every statement
  anew from the contact sheets, closer frames and Nexar's labels, by the rules of
  round 1. The detector's sentences were judged once, as they are the same in all
  attempts.
- Forbidden now also covers what the new prompt rules out: vehicles, traffic,
  signals, people and events. For the detector's sentences it keeps the meaning it
  had in round 1.
- The prompt was fitted to these 20 clips, so on other clips it may do worse. 36
  statements are few: one verdict moves the result by almost 3 points.

## Round 1 (2026-12-28, FAC-1372): the model also describes the traffic

The prompt asked for 2 to 4 sentences on the road, the light, the weather and what
the traffic does, and a summary had to keep 2 to 4 of them. These rows are a fixed
copy: `score` does not rewrite them.

| pool | model | text | clips | clips with text | statements | true | false | unsure | false % | forbidden | load s | generate s | load + generate s | peak GB |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| compare | qwen3-vl-8b | raw | 20 | 20 | 59 | 40 | 10 | 9 | 32.2% | 0 | 16.9 | 3.4 | 20.3 | 8.2 |
| compare | qwen3-vl-8b | published | 20 | 20 | 56 | 38 | 10 | 8 | 32.1% | 0 | 16.9 | 3.4 | 20.3 | 8.2 |

### Decision

**Chosen: none.** Judged 2026-12-28. The one model that could be measured,
Qwen3-VL-8B, misses the bar: 32.1% of its published statements count as false
and at most 10% may. `CHOSEN_MODEL` stays `None`, so the template sentence is
still published.

| the bar, on the published text | limit | qwen3-vl-8b | met |
|---|---|---|---|
| false, unsure ones included | at most 10% | 32.1% | **no** |
| forbidden statements | 0 | 0 | yes |
| clips that keep a summary | at least 15 of 20 | 20 | yes |
| peak graphics memory | at most 14 GB | 8.2 GB | yes |
| median load + generate time | at most 90 s | 20.3 s | yes |

The result does not hang on the unsure statements: counting all of them as true
still leaves 10 of 56 (17.9%) false.

### The candidates

All three load in 4-bit (`FOUR_BIT` in `narrative.py`). License, revision and
download size were read from each model's Hugging Face page on 2026-12-28; none
is gated.

| model | page | license | revision | download GB | result |
|---|---|---|---|---|---|
| qwen3-vl-8b | [Qwen/Qwen3-VL-8B-Instruct](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct) | Apache 2.0 | `0c351dd01ed87e9c1b53cbc748cba10e6187ff3b` | 17.5 | measured |
| qwen3.5-9b | [Qwen/Qwen3.5-9B](https://huggingface.co/Qwen/Qwen3.5-9B) | Apache 2.0 | `c202236235762e1c871ad0ccb60c8ee5ba337b9a` | 19.3 | did not run |
| gemma-4-e4b | [google/gemma-4-E4B-it](https://huggingface.co/google/gemma-4-E4B-it) | Apache 2.0 | `4ecc2ba63bcac23ba4a767fc87025b1450f84c9c` | 16.0 | did not run |

(Download sizes: 1 GB = 10⁹ bytes. All other sizes: 1 GB = 1024³ bytes.)

The runs were allowed 12 GB of private memory per process on this PC. Windows
counts graphics memory in that figure, so it is a stricter limit than the bar's
14 GB on the card. "Did not run" therefore says nothing about how truthful a
model is, nor whether it would fit the bar's memory limit.

- **qwen3-vl-8b**: at most 11.7 GB private. `nvidia-smi` showed up to 10556 MiB in
  use on the card, 1856 MiB of it before the run.
- **qwen3.5-9b**: reached 13.0 GB while loading and was stopped. transformers
  5.27.1 already loads the weights one after the other when it quantizes them;
  the peak comes with a block it reserves on the card up front and the buffers
  for the largest tensor. One more try without that block loaded the model (peak
  9.6 GB private, 7.4 GB on the card), but it was stopped at the limit during its
  first answer. No answer was produced.
- **gemma-4-e4b**: reached 25.6 GB while loading and was stopped. One of its
  tensors alone is 5.25 GB.

### Kinds of mistakes

Of the 59 raw statements of qwen3-vl-8b, 10 are false and 9 unsure. The road
type, the light and the weather are mostly right; what the traffic does is not.

- **Invented or wrong traffic actions**, most of the false ones: cars that stop at
  a sign, turn, or wait for a light to change when the frames show otherwise.
- **Parked or standing cars described as moving traffic.**
- **Things the frames do not settle**, counted as unsure: a road that looks dry
  called wet, a road called elevated, lane changes nobody can point to.

No statement was about a plate, a person's looks, fault, a crime or a crash.

### How it was measured, and its limits

- Card: NVIDIA GeForce RTX 5070 Ti, 16 GB, Windows 11, torch 2.13.0+cu130.
- One reader (an AI agent) judged every statement from the contact sheets, some
  closer frames and Nexar's labels, strictly: one wrong detail makes a statement
  false. A second pass over the contact sheets changed no verdict.
- The prompt and the word lists were not changed after reading the answers.
- Night quality is hardly measured. Only 1 of the 100 clips is labelled Dark and
  it is not in this pool; 3 of the 20 clips look like night although their label
  says Normal.
- 20 clips and 59 statements are few: the percentage is rough, the distance to
  the bar is not.

## Data credit

Moura, Daniel C., and Zvitia, Orly. "Nexar Collison Dataset." Hugging Face, 2025,
https://huggingface.co/datasets/nexar-ai/nexar_collision_prediction.
Copyright (c) 2025 Nexar Inc.
