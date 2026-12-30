# Demo in five minutes

Shows the whole path on *Bag of Tricks for Efficient Text Classification* (fastText) with AG News.

## Prepare, the day before

Groq's free plan is the bottleneck: planning and writing code use roughly 40,000 of the 200,000 tokens a
day, and only 8,000 a minute. Waiting for that does not fit into five minutes, so prepare these steps
with the real app and show their stored results:

1. Start Docker Desktop and the app (see the [README](../README.md)).
2. Create a workspace and add the paper with the arXiv link `1607.01759`.
3. Plan the goal *test accuracy of fastText with bigrams on AG News* and choose 92.5. Check every value,
   accept or enter the missing ones, set a tolerance such as 0.5, and approve.
4. Download AG News, let the AI write the code, read it, and approve a run. A run takes 1 to 2 minutes.
5. Open the report and ask for possible reasons.
6. Leave one question unasked, so that you can ask it live.

If a step stops at the usage limit, press its retry button later. Finished steps are kept.

## Show

| Time | Page | Do | Say |
|---|---|---|---|
| 0:00 | Library | Open the paper, click a section | Text is stored with its place on the page |
| 0:30 | Paper, Ask | Ask "How does the model capture word order if it averages word vectors?" and open the quote | Code checks each quote against the PDF |
| 1:15 | Plan | Point at a value from the paper and at an assumption | The paper does not say everything, and the app does not hide that |
| 2:00 | Code | Show `model.py`, the tests and the check | It ran in the sandbox on a small part of the data first |
| 2:30 | Code | Approve a new run and open it | The approval covers exactly this code and data |
| 3:00 | Run | Follow the log | No network, 2 CPUs, a time limit |
| 3:30 | Report of the prepared run | Verdict, chart, assumptions, unread settings | Rules decide, not an AI. If the code skips a setting of the plan, a matching number is not enough |
| 4:20 | Report | Possible reasons | Guesses, each tied to recorded facts and with a way to check it |
| 4:40 | Evaluation | Scores and what to keep in mind | How well the app itself works, including what is not measured |

By the end the live run has usually finished, and its report lists the prepared run as another run for the
same result.

## Likely questions

- **Why did an earlier run get only "partially reproduced"?** Its code never read the batch size, and the
  paper selected its learning rate on a validation set, which the code does not do. A matching number does not show that the
  method was followed.
- **What if the AI just returns 92.5?** It is never told the number. If the number appears in the code, the
  verdict is "inconclusive".
- **What if someone raises the tolerance afterwards?** The strictest tolerance from before the first
  result counts, and the report says so.
- **What stops the code from doing harm?** See the [threat model](threat-model.md).
