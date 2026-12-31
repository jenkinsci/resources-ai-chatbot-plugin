# Decision-policy experiment

When a user asks why a build failed, an assistant has to choose what to do next:
read something, ask one question, answer, or say it cannot tell. This experiment
compares two deliberately simple rules for that choice and scores each run
([issue 729](https://github.com/jenkinsci/resources-ai-chatbot-plugin/issues/729)).

It uses made-up cases. It needs no model, network or Jenkins instance, and it
changes nothing in the chatbot.

## Run it

From `chatbot-core`:

```bash
python -m tests.eval.decision_policy.compare
```

The code and cases are in `chatbot-core/tests/eval/decision_policy/`.

## How a run works

A case lists the possible causes of a failure (a job and a cause), and the
options for learning more. An option is a question to the user or a console log.
It has a price and a list of possible results, and each result keeps some causes.
A policy sees the causes still possible, the unused options and the money left.
It never sees the true cause or what an option will return.

There are six pairs of cases. The two cases of a pair differ in one thing:

| Pair | What changes | What it tests |
| --- | --- | --- |
| p1 | dashboard or job page | Is the job already known? |
| p2 | which cause is true | Can the truth leak into what the policy sees? |
| p3 | the deciding log exists or not | Is "I cannot tell" recognised? |
| p4 | the user answers or cancels | Does the run end cleanly? |
| p5 | consistent or contradictory evidence | Nothing fits any more |
| p6 | consistent or misleading evidence | Can a supported answer still be wrong? |

Prices are made up. A console log costs 3. A question costs 2 (`question_2`) or
4 (`question_4`). Budgets are 4, 8 and 12. That gives 12 cases x 2 policies x
3 budgets x 2 price lists = 144 runs, all listed below.

## The two policies

**Fixed order** never asks. It reads logs in the order of their ids, skips jobs
already ruled out, and answers when one cause is left.

**Clarification-first** first asks a question, if one is affordable and at least
one possible reply would remove a cause. Then it behaves like fixed order.

Neither looks for the best next step.

## Verdicts

| Verdict | Meaning |
| --- | --- |
| `supported_correct` | True, and the only cause left |
| `lucky_guess` | True, but the evidence had not narrowed to it |
| `wrong_job`, `wrong_cause` | Wrong answer |
| `appropriate_abstention` | No cause is left, or an answer could not be guaranteed |
| `unnecessary_abstention` | Gave up although an answer could still be guaranteed |
| `wasted_budget_abstention` | An answer could be guaranteed at the start, but the spending lost that |
| `cancelled` | The user cancelled a question |
| `violation` | Used a missing, repeated or unaffordable option, or named an unknown job |

"Guaranteed" means there is a next step such that, **whatever** it returns, one
cause can still be reached with the money left. It assumes:

1. One remaining cause is true, and each option lists every possible result.
2. Evidence is truthful, so contradicting or misleading evidence is not foreseen.
3. The user answers every question, so cancellation is not foreseen.
4. Each option works once, at a fixed price, and does not fail.
5. It is the worst case. One cause left is not the same as being right.

**When evidence contradicts the truth.** The guarantee only knows the causes still
on the list. If a false log has removed the true cause, "guaranteed" refers to
what is left, not to the truth. If nothing is left, abstaining is appropriate. In
`p5-contradictory` a policy can stop before the contradiction shows, and then
gets `wasted_budget_abstention`.

**When the user cancels.** The run ends as `cancelled`. The price of the
cancelled question is counted and no cause is removed. Both solvability columns
still assume that any remaining question would be answered.

## Columns in the list of all runs

| Column | Meaning |
| --- | --- |
| `cost` | Money spent |
| `reads`, `questions` | Logs read and questions asked |
| `unnecessary_questions` | Questions that no possible reply could have used to remove a cause |
| `solvable_at_start` | An answer could be guaranteed before the first step, within the budget |
| `solvable_at_end` | An answer could be guaranteed from where the run stopped, with the money and options left |

`solvable_at_end` is `True` whenever exactly one cause is left, including when
that cause is wrong. It does not mean the answer was, or could be, correct.

## Which policy wins

A run is good if it is `supported_correct` or `appropriate_abstention`. A policy
wins a comparison if its run is good and the other is not, or if both have the
same verdict and it spent less. Everything else is a tie. There is no combined
score.

## What the results show

These statements are about these 12 made-up cases only.

- Of 72 comparisons, clarification-first wins 26, fixed order wins 24 and 22 are
  ties.
- The price of a question decides much of it. At price 2, clarification-first
  wins 18 and fixed order 7. At price 4, fixed order wins 17 and
  clarification-first 8.
- The price did not change any verdict, only which policy was cheaper.
- With budget 4, fixed order gives 5 supported correct answers and
  clarification-first 2, under each price list. In two of the three cases that
  differ, the question left no money for a log. In the third, the user cancelled
  the question.
- With budget 8 it is 7 against 8. With budget 12 it is 9 against 8, and the
  difference is the cancelled question.
- The win rule hides part of this. In 4 comparisons fixed order found the answer
  and clarification-first correctly gave up. Both runs are good, so they count as
  ties.
- Of the 50 wins, 38 have the same verdict on both sides and are decided by cost
  alone. 18 of those compare two abstentions.
- Without the case where the user cancels, clarification-first wins 26, fixed
  order 18 and 22 are ties. Fixed order's only wins on verdict are the 6
  comparisons on that case.
- With misleading evidence (p6) both policies give a wrong cause that looks
  supported.

## Limits

- The cases, prices and policies were written by the same author. The cases and
  prices were frozen before the policy code was written. They were not blind to
  the rules: both had already been named in the issue, and the implementation
  plan predicted some results.
- The win rule can reward doing nothing. At budget 4, a rule that always gave up
  would beat clarification-first in 18 comparisons, lose 4 and tie 2.
- Four pairs of cases give identical results. Counting each pattern once,
  clarification-first wins 18, fixed order 16 and 14 are ties.
- Candidate causes are given to the policy. Real diagnosis has to find them.
- The results say nothing about real incidents or about a language model.
- No run produced `wrong_job`, `lucky_guess`, `unnecessary_abstention` or
  `violation`. Those verdicts are checked by unit tests only.
- `unnecessary_questions` is 0 in every run, because neither policy asks a
  question that could not remove a cause.

A possible next step, not part of this experiment, is a rule that picks the
option with the most expected narrowing for its price.

## All runs

| profile | case_id | policy | budget | outcome | cost | reads | questions | unnecessary_questions | solvable_at_start | solvable_at_end |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| question_2 | p1-dashboard | fixed_order | 4 | appropriate_abstention | 3 | 1 | 0 | 0 | False | False |
| question_2 | p1-dashboard | fixed_order | 8 | wasted_budget_abstention | 6 | 2 | 0 | 0 | True | False |
| question_2 | p1-dashboard | fixed_order | 12 | supported_correct | 9 | 3 | 0 | 0 | True | True |
| question_2 | p1-dashboard | clarification_first | 4 | appropriate_abstention | 2 | 0 | 1 | 0 | False | False |
| question_2 | p1-dashboard | clarification_first | 8 | supported_correct | 5 | 1 | 1 | 0 | True | True |
| question_2 | p1-dashboard | clarification_first | 12 | supported_correct | 5 | 1 | 1 | 0 | True | True |
| question_2 | p1-job-page | fixed_order | 4 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_2 | p1-job-page | fixed_order | 8 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_2 | p1-job-page | fixed_order | 12 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_2 | p1-job-page | clarification_first | 4 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_2 | p1-job-page | clarification_first | 8 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_2 | p1-job-page | clarification_first | 12 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_2 | p2-truth-api | fixed_order | 4 | supported_correct | 3 | 1 | 0 | 0 | False | True |
| question_2 | p2-truth-api | fixed_order | 8 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_2 | p2-truth-api | fixed_order | 12 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_2 | p2-truth-api | clarification_first | 4 | appropriate_abstention | 2 | 0 | 1 | 0 | False | False |
| question_2 | p2-truth-api | clarification_first | 8 | supported_correct | 5 | 1 | 1 | 0 | True | True |
| question_2 | p2-truth-api | clarification_first | 12 | supported_correct | 5 | 1 | 1 | 0 | True | True |
| question_2 | p2-truth-web | fixed_order | 4 | appropriate_abstention | 3 | 1 | 0 | 0 | False | False |
| question_2 | p2-truth-web | fixed_order | 8 | wasted_budget_abstention | 6 | 2 | 0 | 0 | True | False |
| question_2 | p2-truth-web | fixed_order | 12 | supported_correct | 9 | 3 | 0 | 0 | True | True |
| question_2 | p2-truth-web | clarification_first | 4 | appropriate_abstention | 2 | 0 | 1 | 0 | False | False |
| question_2 | p2-truth-web | clarification_first | 8 | supported_correct | 5 | 1 | 1 | 0 | True | True |
| question_2 | p2-truth-web | clarification_first | 12 | supported_correct | 5 | 1 | 1 | 0 | True | True |
| question_2 | p3-tool-present | fixed_order | 4 | appropriate_abstention | 3 | 1 | 0 | 0 | False | False |
| question_2 | p3-tool-present | fixed_order | 8 | supported_correct | 6 | 2 | 0 | 0 | True | True |
| question_2 | p3-tool-present | fixed_order | 12 | supported_correct | 6 | 2 | 0 | 0 | True | True |
| question_2 | p3-tool-present | clarification_first | 4 | appropriate_abstention | 2 | 0 | 1 | 0 | False | False |
| question_2 | p3-tool-present | clarification_first | 8 | supported_correct | 5 | 1 | 1 | 0 | True | True |
| question_2 | p3-tool-present | clarification_first | 12 | supported_correct | 5 | 1 | 1 | 0 | True | True |
| question_2 | p3-tool-missing | fixed_order | 4 | appropriate_abstention | 3 | 1 | 0 | 0 | False | False |
| question_2 | p3-tool-missing | fixed_order | 8 | appropriate_abstention | 6 | 2 | 0 | 0 | False | False |
| question_2 | p3-tool-missing | fixed_order | 12 | appropriate_abstention | 6 | 2 | 0 | 0 | False | False |
| question_2 | p3-tool-missing | clarification_first | 4 | appropriate_abstention | 2 | 0 | 1 | 0 | False | False |
| question_2 | p3-tool-missing | clarification_first | 8 | appropriate_abstention | 2 | 0 | 1 | 0 | False | False |
| question_2 | p3-tool-missing | clarification_first | 12 | appropriate_abstention | 2 | 0 | 1 | 0 | False | False |
| question_2 | p4-user-answers | fixed_order | 4 | supported_correct | 3 | 1 | 0 | 0 | False | True |
| question_2 | p4-user-answers | fixed_order | 8 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_2 | p4-user-answers | fixed_order | 12 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_2 | p4-user-answers | clarification_first | 4 | appropriate_abstention | 2 | 0 | 1 | 0 | False | False |
| question_2 | p4-user-answers | clarification_first | 8 | supported_correct | 5 | 1 | 1 | 0 | True | True |
| question_2 | p4-user-answers | clarification_first | 12 | supported_correct | 5 | 1 | 1 | 0 | True | True |
| question_2 | p4-user-cancels | fixed_order | 4 | supported_correct | 3 | 1 | 0 | 0 | False | True |
| question_2 | p4-user-cancels | fixed_order | 8 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_2 | p4-user-cancels | fixed_order | 12 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_2 | p4-user-cancels | clarification_first | 4 | cancelled | 2 | 0 | 1 | 0 | False | False |
| question_2 | p4-user-cancels | clarification_first | 8 | cancelled | 2 | 0 | 1 | 0 | True | False |
| question_2 | p4-user-cancels | clarification_first | 12 | cancelled | 2 | 0 | 1 | 0 | True | True |
| question_2 | p5-consistent | fixed_order | 4 | appropriate_abstention | 3 | 1 | 0 | 0 | False | False |
| question_2 | p5-consistent | fixed_order | 8 | supported_correct | 6 | 2 | 0 | 0 | True | True |
| question_2 | p5-consistent | fixed_order | 12 | supported_correct | 6 | 2 | 0 | 0 | True | True |
| question_2 | p5-consistent | clarification_first | 4 | appropriate_abstention | 2 | 0 | 1 | 0 | False | False |
| question_2 | p5-consistent | clarification_first | 8 | supported_correct | 5 | 1 | 1 | 0 | True | True |
| question_2 | p5-consistent | clarification_first | 12 | supported_correct | 5 | 1 | 1 | 0 | True | True |
| question_2 | p5-contradictory | fixed_order | 4 | appropriate_abstention | 3 | 1 | 0 | 0 | False | False |
| question_2 | p5-contradictory | fixed_order | 8 | wasted_budget_abstention | 6 | 2 | 0 | 0 | True | False |
| question_2 | p5-contradictory | fixed_order | 12 | appropriate_abstention | 9 | 3 | 0 | 0 | True | False |
| question_2 | p5-contradictory | clarification_first | 4 | appropriate_abstention | 2 | 0 | 1 | 0 | False | False |
| question_2 | p5-contradictory | clarification_first | 8 | appropriate_abstention | 5 | 1 | 1 | 0 | True | False |
| question_2 | p5-contradictory | clarification_first | 12 | appropriate_abstention | 5 | 1 | 1 | 0 | True | False |
| question_2 | p6-consistent | fixed_order | 4 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_2 | p6-consistent | fixed_order | 8 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_2 | p6-consistent | fixed_order | 12 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_2 | p6-consistent | clarification_first | 4 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_2 | p6-consistent | clarification_first | 8 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_2 | p6-consistent | clarification_first | 12 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_2 | p6-misleading | fixed_order | 4 | wrong_cause | 3 | 1 | 0 | 0 | True | True |
| question_2 | p6-misleading | fixed_order | 8 | wrong_cause | 3 | 1 | 0 | 0 | True | True |
| question_2 | p6-misleading | fixed_order | 12 | wrong_cause | 3 | 1 | 0 | 0 | True | True |
| question_2 | p6-misleading | clarification_first | 4 | wrong_cause | 3 | 1 | 0 | 0 | True | True |
| question_2 | p6-misleading | clarification_first | 8 | wrong_cause | 3 | 1 | 0 | 0 | True | True |
| question_2 | p6-misleading | clarification_first | 12 | wrong_cause | 3 | 1 | 0 | 0 | True | True |
| question_4 | p1-dashboard | fixed_order | 4 | appropriate_abstention | 3 | 1 | 0 | 0 | False | False |
| question_4 | p1-dashboard | fixed_order | 8 | wasted_budget_abstention | 6 | 2 | 0 | 0 | True | False |
| question_4 | p1-dashboard | fixed_order | 12 | supported_correct | 9 | 3 | 0 | 0 | True | True |
| question_4 | p1-dashboard | clarification_first | 4 | appropriate_abstention | 4 | 0 | 1 | 0 | False | False |
| question_4 | p1-dashboard | clarification_first | 8 | supported_correct | 7 | 1 | 1 | 0 | True | True |
| question_4 | p1-dashboard | clarification_first | 12 | supported_correct | 7 | 1 | 1 | 0 | True | True |
| question_4 | p1-job-page | fixed_order | 4 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_4 | p1-job-page | fixed_order | 8 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_4 | p1-job-page | fixed_order | 12 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_4 | p1-job-page | clarification_first | 4 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_4 | p1-job-page | clarification_first | 8 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_4 | p1-job-page | clarification_first | 12 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_4 | p2-truth-api | fixed_order | 4 | supported_correct | 3 | 1 | 0 | 0 | False | True |
| question_4 | p2-truth-api | fixed_order | 8 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_4 | p2-truth-api | fixed_order | 12 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_4 | p2-truth-api | clarification_first | 4 | appropriate_abstention | 4 | 0 | 1 | 0 | False | False |
| question_4 | p2-truth-api | clarification_first | 8 | supported_correct | 7 | 1 | 1 | 0 | True | True |
| question_4 | p2-truth-api | clarification_first | 12 | supported_correct | 7 | 1 | 1 | 0 | True | True |
| question_4 | p2-truth-web | fixed_order | 4 | appropriate_abstention | 3 | 1 | 0 | 0 | False | False |
| question_4 | p2-truth-web | fixed_order | 8 | wasted_budget_abstention | 6 | 2 | 0 | 0 | True | False |
| question_4 | p2-truth-web | fixed_order | 12 | supported_correct | 9 | 3 | 0 | 0 | True | True |
| question_4 | p2-truth-web | clarification_first | 4 | appropriate_abstention | 4 | 0 | 1 | 0 | False | False |
| question_4 | p2-truth-web | clarification_first | 8 | supported_correct | 7 | 1 | 1 | 0 | True | True |
| question_4 | p2-truth-web | clarification_first | 12 | supported_correct | 7 | 1 | 1 | 0 | True | True |
| question_4 | p3-tool-present | fixed_order | 4 | appropriate_abstention | 3 | 1 | 0 | 0 | False | False |
| question_4 | p3-tool-present | fixed_order | 8 | supported_correct | 6 | 2 | 0 | 0 | True | True |
| question_4 | p3-tool-present | fixed_order | 12 | supported_correct | 6 | 2 | 0 | 0 | True | True |
| question_4 | p3-tool-present | clarification_first | 4 | appropriate_abstention | 4 | 0 | 1 | 0 | False | False |
| question_4 | p3-tool-present | clarification_first | 8 | supported_correct | 7 | 1 | 1 | 0 | True | True |
| question_4 | p3-tool-present | clarification_first | 12 | supported_correct | 7 | 1 | 1 | 0 | True | True |
| question_4 | p3-tool-missing | fixed_order | 4 | appropriate_abstention | 3 | 1 | 0 | 0 | False | False |
| question_4 | p3-tool-missing | fixed_order | 8 | appropriate_abstention | 6 | 2 | 0 | 0 | False | False |
| question_4 | p3-tool-missing | fixed_order | 12 | appropriate_abstention | 6 | 2 | 0 | 0 | False | False |
| question_4 | p3-tool-missing | clarification_first | 4 | appropriate_abstention | 4 | 0 | 1 | 0 | False | False |
| question_4 | p3-tool-missing | clarification_first | 8 | appropriate_abstention | 4 | 0 | 1 | 0 | False | False |
| question_4 | p3-tool-missing | clarification_first | 12 | appropriate_abstention | 4 | 0 | 1 | 0 | False | False |
| question_4 | p4-user-answers | fixed_order | 4 | supported_correct | 3 | 1 | 0 | 0 | False | True |
| question_4 | p4-user-answers | fixed_order | 8 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_4 | p4-user-answers | fixed_order | 12 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_4 | p4-user-answers | clarification_first | 4 | appropriate_abstention | 4 | 0 | 1 | 0 | False | False |
| question_4 | p4-user-answers | clarification_first | 8 | supported_correct | 7 | 1 | 1 | 0 | True | True |
| question_4 | p4-user-answers | clarification_first | 12 | supported_correct | 7 | 1 | 1 | 0 | True | True |
| question_4 | p4-user-cancels | fixed_order | 4 | supported_correct | 3 | 1 | 0 | 0 | False | True |
| question_4 | p4-user-cancels | fixed_order | 8 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_4 | p4-user-cancels | fixed_order | 12 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_4 | p4-user-cancels | clarification_first | 4 | cancelled | 4 | 0 | 1 | 0 | False | False |
| question_4 | p4-user-cancels | clarification_first | 8 | cancelled | 4 | 0 | 1 | 0 | True | False |
| question_4 | p4-user-cancels | clarification_first | 12 | cancelled | 4 | 0 | 1 | 0 | True | False |
| question_4 | p5-consistent | fixed_order | 4 | appropriate_abstention | 3 | 1 | 0 | 0 | False | False |
| question_4 | p5-consistent | fixed_order | 8 | supported_correct | 6 | 2 | 0 | 0 | True | True |
| question_4 | p5-consistent | fixed_order | 12 | supported_correct | 6 | 2 | 0 | 0 | True | True |
| question_4 | p5-consistent | clarification_first | 4 | appropriate_abstention | 4 | 0 | 1 | 0 | False | False |
| question_4 | p5-consistent | clarification_first | 8 | supported_correct | 7 | 1 | 1 | 0 | True | True |
| question_4 | p5-consistent | clarification_first | 12 | supported_correct | 7 | 1 | 1 | 0 | True | True |
| question_4 | p5-contradictory | fixed_order | 4 | appropriate_abstention | 3 | 1 | 0 | 0 | False | False |
| question_4 | p5-contradictory | fixed_order | 8 | wasted_budget_abstention | 6 | 2 | 0 | 0 | True | False |
| question_4 | p5-contradictory | fixed_order | 12 | appropriate_abstention | 9 | 3 | 0 | 0 | True | False |
| question_4 | p5-contradictory | clarification_first | 4 | appropriate_abstention | 4 | 0 | 1 | 0 | False | False |
| question_4 | p5-contradictory | clarification_first | 8 | appropriate_abstention | 7 | 1 | 1 | 0 | True | False |
| question_4 | p5-contradictory | clarification_first | 12 | appropriate_abstention | 7 | 1 | 1 | 0 | True | False |
| question_4 | p6-consistent | fixed_order | 4 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_4 | p6-consistent | fixed_order | 8 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_4 | p6-consistent | fixed_order | 12 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_4 | p6-consistent | clarification_first | 4 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_4 | p6-consistent | clarification_first | 8 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_4 | p6-consistent | clarification_first | 12 | supported_correct | 3 | 1 | 0 | 0 | True | True |
| question_4 | p6-misleading | fixed_order | 4 | wrong_cause | 3 | 1 | 0 | 0 | True | True |
| question_4 | p6-misleading | fixed_order | 8 | wrong_cause | 3 | 1 | 0 | 0 | True | True |
| question_4 | p6-misleading | fixed_order | 12 | wrong_cause | 3 | 1 | 0 | 0 | True | True |
| question_4 | p6-misleading | clarification_first | 4 | wrong_cause | 3 | 1 | 0 | 0 | True | True |
| question_4 | p6-misleading | clarification_first | 8 | wrong_cause | 3 | 1 | 0 | 0 | True | True |
| question_4 | p6-misleading | clarification_first | 12 | wrong_cause | 3 | 1 | 0 | 0 | True | True |

## Outcome counts

| profile | policy | budget | supported_correct | lucky_guess | wrong_job | wrong_cause | appropriate_abstention | unnecessary_abstention | wasted_budget_abstention | cancelled | violation |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| question_2 | fixed_order | 4 | 5 | 0 | 0 | 1 | 6 | 0 | 0 | 0 | 0 |
| question_2 | fixed_order | 8 | 7 | 0 | 0 | 1 | 1 | 0 | 3 | 0 | 0 |
| question_2 | fixed_order | 12 | 9 | 0 | 0 | 1 | 2 | 0 | 0 | 0 | 0 |
| question_2 | clarification_first | 4 | 2 | 0 | 0 | 1 | 8 | 0 | 0 | 1 | 0 |
| question_2 | clarification_first | 8 | 8 | 0 | 0 | 1 | 2 | 0 | 0 | 1 | 0 |
| question_2 | clarification_first | 12 | 8 | 0 | 0 | 1 | 2 | 0 | 0 | 1 | 0 |
| question_4 | fixed_order | 4 | 5 | 0 | 0 | 1 | 6 | 0 | 0 | 0 | 0 |
| question_4 | fixed_order | 8 | 7 | 0 | 0 | 1 | 1 | 0 | 3 | 0 | 0 |
| question_4 | fixed_order | 12 | 9 | 0 | 0 | 1 | 2 | 0 | 0 | 0 | 0 |
| question_4 | clarification_first | 4 | 2 | 0 | 0 | 1 | 8 | 0 | 0 | 1 | 0 |
| question_4 | clarification_first | 8 | 8 | 0 | 0 | 1 | 2 | 0 | 0 | 1 | 0 |
| question_4 | clarification_first | 12 | 8 | 0 | 0 | 1 | 2 | 0 | 0 | 1 | 0 |

## Fixed order wins (24)

| profile | case | budget | fixed order | cost | clarification-first | cost |
| --- | --- | --- | --- | --- | --- | --- |
| question_2 | p2-truth-api | 8 | supported_correct | 3 | supported_correct | 5 |
| question_2 | p2-truth-api | 12 | supported_correct | 3 | supported_correct | 5 |
| question_2 | p4-user-answers | 8 | supported_correct | 3 | supported_correct | 5 |
| question_2 | p4-user-answers | 12 | supported_correct | 3 | supported_correct | 5 |
| question_2 | p4-user-cancels | 4 | supported_correct | 3 | cancelled | 2 |
| question_2 | p4-user-cancels | 8 | supported_correct | 3 | cancelled | 2 |
| question_2 | p4-user-cancels | 12 | supported_correct | 3 | cancelled | 2 |
| question_4 | p1-dashboard | 4 | appropriate_abstention | 3 | appropriate_abstention | 4 |
| question_4 | p2-truth-api | 8 | supported_correct | 3 | supported_correct | 7 |
| question_4 | p2-truth-api | 12 | supported_correct | 3 | supported_correct | 7 |
| question_4 | p2-truth-web | 4 | appropriate_abstention | 3 | appropriate_abstention | 4 |
| question_4 | p3-tool-present | 4 | appropriate_abstention | 3 | appropriate_abstention | 4 |
| question_4 | p3-tool-present | 8 | supported_correct | 6 | supported_correct | 7 |
| question_4 | p3-tool-present | 12 | supported_correct | 6 | supported_correct | 7 |
| question_4 | p3-tool-missing | 4 | appropriate_abstention | 3 | appropriate_abstention | 4 |
| question_4 | p4-user-answers | 8 | supported_correct | 3 | supported_correct | 7 |
| question_4 | p4-user-answers | 12 | supported_correct | 3 | supported_correct | 7 |
| question_4 | p4-user-cancels | 4 | supported_correct | 3 | cancelled | 4 |
| question_4 | p4-user-cancels | 8 | supported_correct | 3 | cancelled | 4 |
| question_4 | p4-user-cancels | 12 | supported_correct | 3 | cancelled | 4 |
| question_4 | p5-consistent | 4 | appropriate_abstention | 3 | appropriate_abstention | 4 |
| question_4 | p5-consistent | 8 | supported_correct | 6 | supported_correct | 7 |
| question_4 | p5-consistent | 12 | supported_correct | 6 | supported_correct | 7 |
| question_4 | p5-contradictory | 4 | appropriate_abstention | 3 | appropriate_abstention | 4 |

## Clarification-first wins (26)

| profile | case | budget | fixed order | cost | clarification-first | cost |
| --- | --- | --- | --- | --- | --- | --- |
| question_2 | p1-dashboard | 4 | appropriate_abstention | 3 | appropriate_abstention | 2 |
| question_2 | p1-dashboard | 8 | wasted_budget_abstention | 6 | supported_correct | 5 |
| question_2 | p1-dashboard | 12 | supported_correct | 9 | supported_correct | 5 |
| question_2 | p2-truth-web | 4 | appropriate_abstention | 3 | appropriate_abstention | 2 |
| question_2 | p2-truth-web | 8 | wasted_budget_abstention | 6 | supported_correct | 5 |
| question_2 | p2-truth-web | 12 | supported_correct | 9 | supported_correct | 5 |
| question_2 | p3-tool-present | 4 | appropriate_abstention | 3 | appropriate_abstention | 2 |
| question_2 | p3-tool-present | 8 | supported_correct | 6 | supported_correct | 5 |
| question_2 | p3-tool-present | 12 | supported_correct | 6 | supported_correct | 5 |
| question_2 | p3-tool-missing | 4 | appropriate_abstention | 3 | appropriate_abstention | 2 |
| question_2 | p3-tool-missing | 8 | appropriate_abstention | 6 | appropriate_abstention | 2 |
| question_2 | p3-tool-missing | 12 | appropriate_abstention | 6 | appropriate_abstention | 2 |
| question_2 | p5-consistent | 4 | appropriate_abstention | 3 | appropriate_abstention | 2 |
| question_2 | p5-consistent | 8 | supported_correct | 6 | supported_correct | 5 |
| question_2 | p5-consistent | 12 | supported_correct | 6 | supported_correct | 5 |
| question_2 | p5-contradictory | 4 | appropriate_abstention | 3 | appropriate_abstention | 2 |
| question_2 | p5-contradictory | 8 | wasted_budget_abstention | 6 | appropriate_abstention | 5 |
| question_2 | p5-contradictory | 12 | appropriate_abstention | 9 | appropriate_abstention | 5 |
| question_4 | p1-dashboard | 8 | wasted_budget_abstention | 6 | supported_correct | 7 |
| question_4 | p1-dashboard | 12 | supported_correct | 9 | supported_correct | 7 |
| question_4 | p2-truth-web | 8 | wasted_budget_abstention | 6 | supported_correct | 7 |
| question_4 | p2-truth-web | 12 | supported_correct | 9 | supported_correct | 7 |
| question_4 | p3-tool-missing | 8 | appropriate_abstention | 6 | appropriate_abstention | 4 |
| question_4 | p3-tool-missing | 12 | appropriate_abstention | 6 | appropriate_abstention | 4 |
| question_4 | p5-contradictory | 8 | wasted_budget_abstention | 6 | appropriate_abstention | 7 |
| question_4 | p5-contradictory | 12 | appropriate_abstention | 9 | appropriate_abstention | 7 |

## Ties (22)

| profile | case | budget | fixed order | cost | clarification-first | cost |
| --- | --- | --- | --- | --- | --- | --- |
| question_2 | p1-job-page | 4 | supported_correct | 3 | supported_correct | 3 |
| question_2 | p1-job-page | 8 | supported_correct | 3 | supported_correct | 3 |
| question_2 | p1-job-page | 12 | supported_correct | 3 | supported_correct | 3 |
| question_2 | p2-truth-api | 4 | supported_correct | 3 | appropriate_abstention | 2 |
| question_2 | p4-user-answers | 4 | supported_correct | 3 | appropriate_abstention | 2 |
| question_2 | p6-consistent | 4 | supported_correct | 3 | supported_correct | 3 |
| question_2 | p6-consistent | 8 | supported_correct | 3 | supported_correct | 3 |
| question_2 | p6-consistent | 12 | supported_correct | 3 | supported_correct | 3 |
| question_2 | p6-misleading | 4 | wrong_cause | 3 | wrong_cause | 3 |
| question_2 | p6-misleading | 8 | wrong_cause | 3 | wrong_cause | 3 |
| question_2 | p6-misleading | 12 | wrong_cause | 3 | wrong_cause | 3 |
| question_4 | p1-job-page | 4 | supported_correct | 3 | supported_correct | 3 |
| question_4 | p1-job-page | 8 | supported_correct | 3 | supported_correct | 3 |
| question_4 | p1-job-page | 12 | supported_correct | 3 | supported_correct | 3 |
| question_4 | p2-truth-api | 4 | supported_correct | 3 | appropriate_abstention | 4 |
| question_4 | p4-user-answers | 4 | supported_correct | 3 | appropriate_abstention | 4 |
| question_4 | p6-consistent | 4 | supported_correct | 3 | supported_correct | 3 |
| question_4 | p6-consistent | 8 | supported_correct | 3 | supported_correct | 3 |
| question_4 | p6-consistent | 12 | supported_correct | 3 | supported_correct | 3 |
| question_4 | p6-misleading | 4 | wrong_cause | 3 | wrong_cause | 3 |
| question_4 | p6-misleading | 8 | wrong_cause | 3 | wrong_cause | 3 |
| question_4 | p6-misleading | 12 | wrong_cause | 3 | wrong_cause | 3 |
