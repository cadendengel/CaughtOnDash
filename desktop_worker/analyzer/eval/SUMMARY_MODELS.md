# Summary model comparison

How often each candidate model for the written summary (`MODELS` in
`narrative.py`) says something untrue about a dashcam clip. The clips are Nexar
test-private crash clips, which end before the crash; none is in the golden set.
Every model gets the same clips and the same frames.

- **pool**: `compare` is for choosing a model and its prompt; `check` tests that
  choice on other clips.
- **text**: `raw` is what the model wrote; `published` is what
  `narrative_rules.clean` leaves of it, so what a visitor would read.
- **clips with text**: clips with at least one statement (`raw`), or that keep a
  summary of 2 to 4 sentences (`published`).
- **false %**: untrue statements as a share of all statements, unsure ones included.
- **forbidden**: statements about something the prompt rules out, true or not.
- **load s**, **generate s**, **load + generate s**: medians per clip. A run loads
  the model once for all its clips; a job on the worker loads it for one clip.
- **peak GB**: the most graphics memory PyTorch reserved for any clip
  (1 GB = 1024³ bytes).

`python eval/summaries.py score` rewrites the table between the markers. Clip
names, ids and paths never go in this file.

[//]: # (summaries:start)

No model has been judged yet.

[//]: # (summaries:end)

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
