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
