# Summary model comparison

How often each candidate model for the written summary (`MODELS` in
`narrative.py`) says something untrue about a dashcam clip. The clips are Nexar
test-private crash clips, which end before the crash; none is in the golden set.
Every model gets the same clips and the same frames.

- **pool**: `compare` is for choosing a model and its prompt; `check` tests that
  choice on other clips.
- **false %**: untrue statements as a share of all statements, unsure ones included.
- **forbidden**: statements about something the prompt rules out, true or not.
- **median seconds**: time to write one answer, without loading the model.
- **peak GB**: the most graphics memory any clip needed (1 GB = 1024³ bytes).

`python eval/summaries.py score` rewrites the table between the markers. Clip
names, ids and paths never go in this file.

[//]: # (summaries:start)

No model has been judged yet.

[//]: # (summaries:end)
