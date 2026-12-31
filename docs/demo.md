# Demo in five minutes

Shows the whole path on *Bag of Tricks for Efficient Text Classification* (fastText) with AG News.

## Prepare, the day before

Groq's free plan is the bottleneck: planning and writing code use roughly 40,000 of the 200,000 tokens a
day, each step of an agent 4,000 to 7,000 more, and only 8,000 a minute. Waiting for that does not fit into five minutes, so prepare these steps
with the real app and show their stored results:

1. Start Docker Desktop and the app (see the [README](../README.md)), and sign in.
2. Create a workspace and add the paper with the arXiv link `1607.01759`.
3. Write the goal *Reproduce the AG News accuracy of fastText with bigrams*. The supervisor starts the
   plan. Choose 92.5. Check every value,
   accept or enter the missing ones, set a tolerance such as 0.5, and approve.
4. Download AG News, let the AI write the code, read it, and approve a run. A run takes 1 to 2 minutes.
5. Open the report and ask the critic. If it proposes a change, approve it only if its quote supports it.
   Then approve the next run.
6. If tokens are left, add a second paper, choose both and compare them. Reading two papers for the first
   time can take about half of a day's limit, by estimate, so do this on another day.
7. Leave one question unasked, so that you can ask it live. Keep about 30,000 tokens for it.

If a step stops at the usage limit, press its retry button later. Finished steps are kept.

## Show

| Time | Page | Do | Say |
|---|---|---|---|
| 0:00 | Workspace | Write the goal "How does fastText capture word order if it averages word vectors?" | The supervisor picks the agent, and the research agent picks what to read |
| 0:30 | Workspace | Read the steps as they appear. Open a quote once the answer is there, or come back to it later | Code checks each quote against the PDF |
| 1:15 | Plan | Point at a value from the paper and at an assumption | The paper does not say everything, and the app does not hide that |
| 2:00 | Code | Show `model.py`, the tests and the check | It ran in the sandbox on a small part of the data first |
| 2:30 | Code | Approve a new run and open it | The approval covers exactly this code and data |
| 3:00 | Run | Follow the log | No network, 2 CPUs, a time limit |
| 3:30 | Report of the prepared run | Verdict, chart, assumptions, unread settings | Rules decide, not an AI. If the code skips a setting of the plan, a matching number is not enough |
| 4:10 | Report | The critic's steps, reasons and proposed change | It reads code and paper. It may correct a mismatch, but not try values until the number fits |
| 4:40 | Evaluation | Scores and what to keep in mind | How well the app itself works, including what is not measured |

By the end the live run has usually finished, and its report lists the prepared run as another run for the
same result.

## Likely questions

- **What makes this agentic?** Four agents choose their own next step from what they just read, and work
  can go round: run, critic, change, run. Code limits what each may do, and only you can approve.
- **Could the critic tune its way to 92.5?** Its change needs a quote or a fact that the code does not
  follow, the coding agent never gets the number, and the report names the earlier run.
- **Why did an earlier run get only "partially reproduced"?** Its code never read the batch size, and the
  paper selected its learning rate on a validation set, which the code does not do. A matching number does not show that the
  method was followed.
- **What if the AI just returns 92.5?** The AI that writes the code is never told the number. If the number appears in the code, the
  verdict is "inconclusive".
- **What if someone raises the tolerance afterwards?** The strictest tolerance from before the first
  result counts, and the report says so.
- **What stops the code from doing harm?** See the [threat model](threat-model.md).
