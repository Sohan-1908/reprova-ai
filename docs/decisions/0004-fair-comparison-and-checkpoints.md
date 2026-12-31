# 0004: Fair comparisons and continued runs

Date: 2026-12-30. Status: accepted.

The blueprint asks that a run is only compared with the paper if metric and protocol match, that a run can be
watched, and that a stopped run can go on.

## Is the comparison fair?

| Decision | Reason |
|---|---|
| Fixed rules over recorded facts, no LLM | The verdict must not depend on a model |
| Four outcomes: same, not confirmed, changed, different | Papers often leave out the split or the protocol. Calling that a mismatch would make every verdict inconclusive, and calling it the same would be false |
| Different: inconclusive. Changed in the plan: partially reproduced at best. Not confirmed: shown only | A result on part of the test data says nothing about the paper's number. A deliberate change still says something |
| `main.py` counts the test examples, and 99% of the rows of the test file is enough | A header or a broken row does not make another test set |

**Limit:** names and counts are compared, not contents. Code can still compute a metric wrongly.

## Continuing a run

| Decision | Reason |
|---|---|
| The code saves its own state with `progress.save()` | Freezing a whole container is experimental in Docker and depends on the machine |
| A pickle that only the sandbox opens | It holds NumPy arrays and scikit-learn models without extra code. Opening it on the host could run code, so the host only hashes it |
| At most 24 MB | `/output` is a 64 MB disk in memory and holds two copies while one is replaced |
| A continued run is a new run with its own approval | An approval covers one hash. It covers the state here too, and the first run stays as it was |
| Same code, data and limits | Otherwise the result would come from two different experiments |
| The report says that the run was continued | If the code does not save everything, such as the state of the random numbers, the result can differ |

**Limit:** fastText with 10 million bins has far more than 24 MB of weights, so the demo experiment cannot be
continued. Without the bins, a table of all bigrams of AG News is also too large.

## Watching a run

Progress values are lines in the log, not a file or a service. The log already reaches the page, is limited in
size and survives a crash. CPU and memory come from Docker every few seconds, so short peaks can be missed.
