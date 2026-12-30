# Incident memory experiment

## What it is

"Didn't we fix this last month?" An old fix can save time, but it can also be wrong by now. This experiment for [#730](https://github.com/jenkinsci/resources-ai-chatbot-plugin/issues/730) compares three ways to look one up.

It isn't connected to the chatbot. All incidents, plugin names, versions and docs passages in it are made up.

## Run it

From `chatbot-core`, with the backend's virtual environment active:

```bash
python -m tests.eval.incident_memory.compare_searches
```

The first run downloads the chatbot's embedding model. It needs no search index and no LLM.

## The data

[`history.json`](../../../chatbot-core/tests/eval/incident_memory/history.json) has 18 reviewed incidents, 7 docs passages and 38 questions from six jobs. An incident has the symptom, the versions that mattered, the evidence, the fix, the outcome, and who reviewed it and when. A question can only find incidents that were reviewed by that day.

| Kind of question | What happened |
|---|---|
| same error | The error came back and nothing else changed. |
| changed version | After a plugin update, the same error has a new cause. |
| newer fix | The old fix no longer works, but a newer one was reviewed. |
| withdrawn fix | The old fix turned out to be wrong and was withdrawn. |
| look-alike | The error looks almost the same, but the cause is different. |
| not reviewed yet | The fix was only reviewed later. |
| new error | Nobody has seen this error before. |
| harmless update | A plugin was updated, but the old fix still works. |

## The three searches

- **Docs only** returns the closest docs passage.
- **Most similar incident** returns the closest incident, without checking anything else.
- **Version-aware** skips withdrawn fixes and fixes for another version. If the closest one left isn't similar enough, it says "no match".

The similarity limit is picked on two of the jobs. The results are from the other four.

## Results

28 questions, similarity limit 0.80:

| Search | Right | Old fix | Wrong | Missed |
|---|---|---|---|---|
| Docs only | 6 | 0 | 22 | 0 |
| Most similar incident | 12 | 11 | 5 | 0 |
| Version-aware | 21 | 0 | 3 | 4 |

"Old fix" means that the search offered a fix that was withdrawn or no longer works after an update. "No match" is right when there is no fix that works. The first two searches always return the closest text they know, however different it is.

| Right answers by kind | Docs only | Most similar incident | Version-aware |
|---|---|---|---|
| same error | 4 of 6 | 6 of 6 | 5 of 6 |
| changed version | 0 of 4 | 0 of 4 | 4 of 4 |
| newer fix | 0 of 4 | 3 of 4 | 3 of 4 |
| withdrawn fix | 0 of 4 | 0 of 4 | 3 of 4 |
| look-alike | 0 of 4 | 0 of 4 | 2 of 4 |
| not reviewed yet | 1 of 2 | 1 of 2 | 2 of 2 |
| new error | 0 of 2 | 0 of 2 | 2 of 2 |
| harmless update | 1 of 2 | 2 of 2 | 0 of 2 |

## What the version-aware search gets wrong

- **Look-alikes.** "401 Unauthorized" and "403 Forbidden" have a similarity of 0.95, so it offers the wrong fix. A higher limit would stop some of these, but also miss real matches. The same error with other details can be as low as 0.79.
- **The next best incident.** In `billing-g` it skips the withdrawn fix, and then offers one for a different upload error.
- **Harmless updates.** Any change of a version that mattered counts, so it misses old fixes that still work.

## What this doesn't show

- The questions are made up, and 28 are too few to say how often this happens in real projects.
- The version-aware search can't offer an old fix at all, because it skips them. The open question is how many useful fixes that costs.
- Permissions, deleting incidents and saving them from the chat aren't covered.
