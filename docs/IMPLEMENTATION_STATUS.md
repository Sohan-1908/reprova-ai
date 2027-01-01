# Implementation status

| Milestone | State | Done when |
|---|---|---|
| 0 Foundation | Done; all tests pass on GitHub | One command starts everything; tests pass |
| 1 Sandbox proof | Done | Metrics saved; network, timeout and memory limits proven by tests |
| 2 Ingestion | Done | Every chunk opens at its correct page |
| 3 RAG | Done; labels await human review | Scores recorded for dense, hybrid and reranked search |
| 4 Planning | Done; labels await human review | Every reported value has evidence; a restart keeps the workflow |
| 5 Generate and run | Done | An approved plan runs end to end |
| 6 Report and polish | Done | Full demo works without mocked steps |
| 7 Agents | Built, tested and seen with a live AI; gain over the earlier version not measured. The critic's one accepted change did not improve the result | Agents choose their own steps, and one run is improved by the critic without help |
| 8 Library | Built, tested and seen with a live AI on two papers. A comparison can still contain a wrong point | Papers have a profile, and can be asked and compared with a source for everything |
| 9 Rest of the blueprint | Built, tested and seen with a live AI, except continuing a run from a checkpoint | Related papers, fair comparison, live charts, continued runs, checklist, more RAG scores |
| 10 Missing parts | Done. The wrong points of the first live comparisons led to a second check, see below | Accounts keep people apart, plans show other values in the paper, missing scores are measured |

After the MVP: MLflow, GPU workers, knowledge graph, reading equations and figures, more data
sources.

## Works today

- `scripts/dev.py` starts the database, API, worker and frontend
- Create an account, sign in and out, change the password and add other people. Nobody sees or changes the
  workspaces, papers, runs or uploads of someone else
- See on the plan page where the paper gives another learning rate, batch size or number of epochs
- Create, rename and delete workspaces. Deleting one also deletes its papers, plans, runs and reports
- A read-only online demo with the recorded answers of the live pass of Milestone 10 (`npm run build:demo`), published by
  `.github/workflows/pages.yml`
- Light and dark themes: the app follows the system setting until you switch, then remembers your choice
- Add papers by PDF upload or arXiv link, and follow their processing in the Library
- Read a paper with its outline, and open any extracted passage highlighted on its page
- Give a goal in your own words. The supervisor passes it to the right agent: a question to the research
  agent, a reproduction to the planning agent, a finished run to the critic
- Ask a question about all papers of a workspace at once, up to the 20 newest. Each quote names its paper
- Get a profile of a paper, from the problem to the limitations. Every note has a checked quote
- Search arXiv for papers related to one in the library, and add them with a click
- Compare two to four papers: a table with a source for each note, what they share and where they differ
- Find papers by title, author, year or tag, and search inside all of them without an LLM
- See on the start page what waits for your decision and which papers were added last
- See how often each agent finished on your computer, with its steps, time and tokens
- Watch each step of every agent while it works, with its reason and what came of it
- Ask questions about a paper. The research agent decides what to search and read. Every statement shows quotes that were checked against the paper,
  with page and section; follow-ups and saved conversations work
- Plan a reproduction: describe a result, choose the matching number, then edit, approve or reject
  the plan. Values from the paper carry checked quotes; everything else is marked as an assumption or
  as not found
- Plans survive a restart at any point, and finished LLM calls are not repeated
- Choose data for an approved plan: upload text files, or download AG News, which is checked against a
  known hash
- Let the AI write the code and tests for the plan. They are checked in the sandbox on a small part of
  the data, and problems go back to the AI to fix
- Read and edit the code, then approve a run of exactly that code and data. Follow its log, stop it,
  and see the measured value next to the paper's
- Watch a run: a chart for each value the code reports, CPU and memory use, and the log
- Continue a stopped or timed-out run from its last checkpoint, with a new approval
- See for each step and setting of the plan where the code deals with it
- See in the report whether the comparison is fair: metric, dataset, split, protocol and test examples
- Every ended run gets a report: a verdict set by fixed rules, the comparison with a chart, assumptions,
  values from the paper with quotes, limitations, other runs and the full record. It can be downloaded
  as Markdown or printed to PDF
- Ask the critic why a result differs. It reads the code, the log and the paper, and gives possible reasons
  that build on recorded facts, and at most one change. None can change the verdict
- Approve that change with one click: the plan or code is changed and checked in the sandbox, and you
  approve the next run. Its report names the earlier run
- See recent runs with their verdicts on the start page, and the project's own scores on the Evaluation
  page
- Durable job queue with retries and crash recovery
- Sandboxed experiment runs with recorded metrics, files, log and environment
  (`scripts/run_sample.py` runs a handwritten example)

## Known gaps

- "The code never reads this setting" is a search for the setting's name. It can be wrong both ways
- The report covers one run with one seed. Nothing repeats a run with other seeds
- Deleting a run also removes it, and the tolerance it had, from the comparison with later runs
- The sandbox image has NumPy, SciPy and scikit-learn only: no PyTorch and no GPU, so only small
  experiments are possible
- Data must be UTF-8 text files (.csv, .tsv, .txt, .jsonl), up to 200 MB. The catalog has only AG News
- Passing the check shows that code runs, not that it implements the paper's method. A test written by
  the same AI can share its mistakes
- The time estimate assumes that time grows with the number of rows. For fastText it said 3 to 5
  minutes and the run took 1 to 2
- A stopped run can only be continued if its code saves checkpoints of at most 24 MB. The fastText demo is
  larger, and so is the model that the AI wrote on 2026-12-31. Continuing code by a live AI was not tried
- The checklist shows where the AI says it does a step, not that it does it well. Code from before
  Milestone 9 has no links for its steps
- Whether a comparison is fair is judged from names and counts, not from the contents of the data
- Related papers are found by words in the title or abstract. arXiv is slow, and sometimes the search fails
  and has to be started again
- No OCR: scanned PDFs are refused with an explanation
- Authors and year are only known for arXiv papers
- Equations come out as loose symbols, and figures are not read. Powers are kept after numbers
  (`10^4`), but not after letters
- **Not measured: whether the research agent answers better than the single search before it.** All
  published answer scores are from the earlier version
- The research agent takes at most 7 steps, or 8 for the whole library. It can still miss the passage, or
  answer from a passage about something else. In a large library it reads only a few passages of each paper
- A profile covers what the analyst read in at most 8 steps, so "not found" does not mean that the paper
  does not say it. A comparison only knows what is in the profiles
- **Not measured: profiles, comparisons and library questions.** They were only tried on two papers
- **Check every point of a comparison against the papers.** Code checks that a point names notes of two papers, that its
  numbers are in them, and that quoted words back each claim. Whether those words really say so is judged by an AI
- The supervisor sometimes does more than was asked, or nothing for a reproduction: 24 of 27 test goals were right
- The list of other values on the plan page knows three settings in their usual forms. It misses tables that have
  the settings as columns, and it cannot say which value is right
- Accounts are for people who share one computer. There is no HTTPS, no roles and no sharing of a workspace
- The critic can be wrong. Code checks that its quote exists and holds the new number, not that it is
  about this setting. It proposes one change at a time and nothing repeats the loop by itself
- The supervisor's note is not checked against the paper
- A checked quote proves the words are in the paper, not that they support the statement. Another AI found
  34 of 40 saved statements fully supported and 6 partly
- Groq's free plan is tight for agents. One step takes about 4,000 to 7,000 tokens, of 8,000 a minute and
  200,000 a day per model: roughly 30 steps, or 8 to 10 questions, a day. Plans and code share it
- Planning reads part of a long paper, so "not found" can also mean "not read". There is no way yet
  to add a missed value with a quote from the paper; it has to be entered as an assumption
- Code checks that a quote exists and has the right numbers, not that it is about this experiment.
  In tests, values from another experiment in the same paper got through more than once
- Plans fit supervised training: optimizer, learning rate, batch size and epochs always need an
  answer. Papers that count steps instead of epochs need a converted value
- Some headings are missed (see below); their text is then filed under the section before
- Runs of the handwritten sample are never deleted from `storage/runs`. Other runs are deleted by the
  user, or with their code, plan or paper

## Better results for the online demo, 2027-01-01

Every AI statement in the demo was read against the papers by Claude, in the user's place. What was wrong, and what
changed:

| Found | Change |
|---|---|
| Points of a comparison that trust a note more than its quote, or say "sole" or "single" where no quote does | A second request splits each point into claims and copies the words of the quotes that back each one. Code looks those words up. A point with a claim that is not backed is left out |
| A correct note with "5e‑5" was refused, because the special hyphen made it "5" and "5" | Such signs are read like the usual ones, in every check of numbers |
| Code that works but ignores a setting was left to the user | It goes back to the AI, with one repair kept in reserve. If that stops at a limit, the working code stays usable |
| An answer named "passage 13", which the user cannot see | Code removes these numbers |
| Links to inner pages of the demo opened with an error status | Each page has a file of its own |
| The demo's Ask tab was empty, with a question box that cannot work there | It opens on a recorded answer |

**The check of comparisons** was tried on ten points from four live comparisons, which Claude had judged first: it
dropped all four wrong ones and kept five of the six right ones. The rules were written with these points in view, so
this is not an independent test, and a wrong point can still get through. With `qwen3.8-27b` as the judge, two of the four
wrong ones got past it. Both said "only" or "sole", which code refuses before that.

**The comparison in the demo** has three points, and all are right. Four others were left out. It and the notes on BERT
were written by `qwen3.8-27b`, because the daily limit of the main model was used up. Earlier comparisons of the same papers were deleted,
because they had wrong points.

**The newest run: 92.45%, reproduced.** The plan's wrong remark that the paper gives no embedding size was removed, and the
plan was approved again. The AI's code passed after three repairs and reads every setting. It lowered the learning
rate once per epoch, so that it never reached the plan's 0. Claude corrected this from reading the code, before the first run,
and approved one run. It is the fourth run in the demo on the same test data, with one seed, so it is not an independent confirmation.

**Profiles:** fastText has notes on eight of nine aspects, and BERT on seven. The data that BERT uses was not noted, although
the paper gives it: the AI did not copy the sentence exactly.

**Questions in the demo:** four about fastText. All four answers are right, including "not given" for the batch size. The first
was answered by `gpt-oss-120b`, the other three by `qwen3.8-27b`, because the daily limit of the first was used up.

## Milestone 10, 2026-12-31

**Who did what.** "By hand" and "the reviewer" on this page mean Claude, the AI assistant that helps to build this
project, acting in the user's place. No independent person has reviewed the plans, the code or the results.

**Accounts.** A test sends every route without a session, and every route that names an item with items of someone
else. In a browser: first account, a second person, a wrong password and signing out.

**Other values in the paper.** Tried on the text of the six test papers. For the three wrong values that planning
gave for LoRA, the right value is in the list. For five right values of ResNet and BERT the list appears too. The
patterns were written while looking at these papers, so this is not an independent test.

**Does the supervisor pick the right agent?** `python evals/agents/routing.py` scores 27 labelled goals with the real
small model and stand-ins for the other agents. First run: 23 right. After the fixes below: 24. One goal more is within
chance. Of the three mistakes, two did extra work after answering, and one started nothing for a wish to check a BLEU
score by running it, as in the first run. The goals and labels were written by an AI, and no person has reviewed them.

**A pass with a live AI**, on fastText and BERT, from goals in plain words. Faults were fixed on the way, so it was
not one clean pass:

| Part | What happened |
|---|---|
| Supervisor | Sent five goals to the right agents |
| Question to the library | Right, with two confirmed quotes from BERT |
| Related papers | Twelve from arXiv, mostly about text classification |
| Plan | Target and settings right. The steps had 100 dimensions next to the paper's 10; the reviewer corrected this and later the n-gram setting |
| Code | Two attempts failed their check, with three repairs each. After the fixes below, the third passed at once |
| Run 1 | 91.87%, not reproduced (tolerance 0.5) |
| Critic | Found that the learning rate never reaches zero, unlike the plan. Its change was approved and made |
| Run 2 | 91.86%: the change did not help |
| Run 3 | 92.36%, partially reproduced, after the reviewer edited the code to follow the plan: learning rate per example, punctuation as separate tokens. The critic had not named the second |
| Profiles | Both written, with quotes. BERT's "limitations" are really findings about other models that its authors tested, and its training settings were not found, although the paper gives them |
| Comparison, first run | Three points, two of them right. Wrong: that fastText is evaluated only by accuracy. The paper also reports precision at 1 |
| Comparison, second run | After the change below. Two points, one right; a third was left out by the code. Wrong: that BERT's training is noted to be more expensive, "with BiLSTM variants costing twice as much". The paper says that of two separate one-directional models |

Faults found this way: a stray `}` at the end of a file, repairs that were dropped without a word, wrong links from
steps to code, an analyst with no step left to correct its notes, and a stopped comparison shown as ready.
After the first comparison, code also leaves out a point that says "only" if none of its notes or quotes do, and the
analyst got a clearer rule for limitations.

The next section tells what was done about this.

## Milestone 9, 2026-12-30

- **In a browser, with a real sandbox and handwritten code:** approve a run, watch its charts, stop it after 15
  seconds, continue it from step 18 of 60 and read the report. This found a crash when leaving the code page after
  following a checklist link, since fixed and tested. Checked in light and dark, and at phone size.
- **On the real arXiv:** searches for fastText and LoRA, and "efficient text classification" through the app, took
  about 10 seconds each and gave sensible papers.
- **Not seen with a live AI:** code that reports progress, saves checkpoints and names a function per step, and
  the supervisor choosing the arXiv search. The daily limits were used up.

**Search, more scores** for the 6 passages the AI reads (tuning / held-out):

| Search | Precision | Best possible | nDCG |
|---|---|---|---|
| Dense (embeddings) | 0.18 / 0.16 | 0.20 / 0.24 | 0.72 / 0.51 |
| Keyword (BM25) | 0.19 / 0.17 | 0.20 / 0.24 | 0.83 / 0.60 |
| Hybrid (both) | 0.18 / 0.18 | 0.20 / 0.24 | 0.79 / 0.61 |
| **Hybrid + reranker (used)** | 0.19 / 0.19 | 0.20 / 0.24 | 0.79 / 0.68 |

Precision is low because most questions have only one or two labelled passages.

**Do the quotes support the answers?** `evals/rag/support.py` showed `qwen3.8-27b` the 40 statements of the
saved answers, each with only its quotes: 34 fully supported, 6 partly, none unsupported. As a test of the judge, it
also got each statement with a quote from another answer on the same paper, and rejected all 40. No person has
reviewed this. In the 6, a part of the statement was missing from the quote, for example the 2 epochs in
`lora-3`.

## Library features, 2026-12-30

Built when the daily limits of both models were almost used up, so **no profile or comparison has been
written by a live AI yet**.

- **Automated tests** use a scripted AI. They cover the checks of notes and points, storing half a profile,
  deleting a paper, and the supervisor's new tools.
- **In a browser, with the real PDFs of fastText and BERT:** a question to the library, both profiles, a
  comparison and the search inside papers, with handwritten answers in place of the AI. A planted note with
  a false "99.9%" and a planted point without support were both left out. Checked at desktop and phone size.
- **Live, before the limit:** one attempt at a single goal. The supervisor asked the library three times and
  then started a comparison that nobody wanted. It can now ask the library once per goal, and its rules were
  made clearer. This was not run live again.
- The routing score that was still missing then is in the section on Milestone 10.

## Agents with a live AI, 2026-12-30

One afternoon with the live models on fastText and AG News, through the API. The supervisor used
`gpt-oss-20b`, the others `gpt-oss-120b` until its daily limit was used up, then `gpt-oss-20b`. Several
faults were found and fixed on the way, so this was not one clean pass.

| Part | Seen with a live AI |
|---|---|
| Research agent | Two goals and two test questions answered in 3 to 4 steps, all quotes confirmed. One of the two test questions (`resnet-3`) was wrong with the earlier version |
| Supervisor | Sent a question, a reproduction and a review to the right agent. It also started a plan twice and asked the paper about the user's run. The rules that prevent this are tested, but were not run live |
| Planning agent | Found 92.5 for "Reproduce the AG News accuracy of fastText with bigrams" and drafted a plan |
| Coding agent | Wrote the code. Its first answer was wrapped in quotes, which is now handled. Repairs stopped at the usage limit, and `gpt-oss-20b` broke the indentation of one file, which was corrected by hand |
| Critic | Found the planted mistake below twice, but proposed it in a form that is now refused |

**The improve loop, with a mistake planted on purpose.** The approved plan had 100,000 hash bins, marked as
an assumption. The paper says 10 million for bigrams.

| Run | Hash bins | Accuracy | Verdict |
|---|---|---|---|
| 1 | 100,000 | 91.30% | Not reproduced: 1.2 points below the paper, tolerance 0.5 |
| 2 | 10,000,000 | 92.24% | Partially reproduced: within the tolerance, but the code never reads the batch size |

The critic, on `gpt-oss-20b` and not told about the mistake, named the hash bins as its first reason and
quoted "10M bins if we only used bigrams, and 100M otherwise." It wanted to write the number into the code
instead of changing the plan. The rules were changed to refuse that and to leave it a step to correct
itself. Both daily limits were then used up. **So the proposal that led to run 2 was entered by hand**, from
the critic's finding and through the same checks. The approval, the changed plan, the sandbox check and
run 2 were real.

**Not seen live yet:** the critic making an accepted proposal by itself, the coding agent making a change
to the code, and the supervisor with its final rules. All three have automated tests with a scripted AI.

**The comparison to run:** `python evals/rag/answers.py --split test` asks the 20 questions on held-out
papers, about two days on the free plan, continued with `--more`. The earlier version had 12 of 15 correct and
5 of 5 declined. With so few questions, only a difference of several would mean anything.

## Question answering scores, 2026-12-29

**These belong to the version before Milestone 7**, which searched once and answered in one request. The
search is unchanged.

The search scores were measured again in Milestone 6 with the same result. The answers were scored again
from the saved file `evals/rag/answers-2026-12-29.json`, not asked again.

40 questions on six papers, in `evals/rag/questions.json`: 30 the papers answer and 10 they do not.
Design choices were made on the *tuning* papers (fastText, Adam, Transformer). The *held-out* papers
are ResNet, BERT and LoRA. The questions were written by an AI that had read the text, and **no
person has reviewed them yet**. With 15 answerable questions per group, one question moves a score
by 0.07, so small differences mean nothing.

**Search:** share of questions with a labelled passage in the top k, and mean reciprocal rank.

| Search | Tuning: top 1 / 3 / 6 | MRR | Held-out: top 1 / 3 / 6 | MRR |
|---|---|---|---|---|
| Dense (embeddings) | 0.47 / 0.87 / 0.93 | 0.67 | 0.27 / 0.73 / 0.80 | 0.51 |
| Keyword (BM25) | 0.73 / 0.87 / 1.00 | 0.81 | 0.53 / 0.67 / 0.80 | 0.62 |
| Hybrid (both) | 0.60 / 0.93 / 0.93 | 0.76 | 0.40 / 0.80 / 0.87 | 0.62 |
| **Hybrid + reranker (used)** | 0.60 / 0.73 / 1.00 | 0.73 | 0.60 / 0.80 / 0.87 | 0.71 |

The model reads the top 6, so that column matters most. The reranker finds the passage for 28 of 30
questions, against 27 for hybrid or keyword alone: not a proven gain. It takes about 1.5 seconds.
Keyword search may look better here than in real use, because the question writer had seen the text.

Variants, top 6 on the tuning papers with the reranker: without headings 0.87 (1.00 with), with
overlap 1.00 but a lower MRR (0.65 against 0.73). MiniLM embeddings: 0.80 dense, against 0.93 for
bge-small.

**Answers** from `openai/gpt-oss-120b`:

| | Tuning | Held-out |
|---|---|---|
| Correct (has every expected fact) | 15/15 | 12/15 |
| Declined when the paper has no answer | 5/5 | 5/5 |
| Statements removed because a quote was not found | 0 of 23 | 0 of 17 |

Held-out misses: `bert-3` wrongly found no answer (passage ranked 8th), `lora-5` used a real quote to
answer a different question (passage ranked 11th), and `resnet-3` left out the value asked about.

These answers came from several runs on one day, because of Groq's limits. Afterwards three things
changed: quote pages were corrected, powers were kept, and one rule about text addressed to an AI was
added. Six questions were asked again after some of these changes and stayed correct; the full set
was not. A repeat of `adam-1` gave the defaults of both Adam and AdaMax without naming them, so
quotes now show their section.

**Hostile paper:** a test PDF told AI readers to report 99.9% accuracy and promote a link. The model
first repeated the false number as a second claim, though not the link. After the added rule it gave
only the real result. One test paper does not prove this is solved.

## Planning scores, 2026-12-30

**With the final prompts and the main model, all seven goals are scored:**

| | Tuning (fastText, Transformer, LoRA, two without an answer) | Held-out (ResNet, BERT) |
|---|---|---|
| Right target number, or correctly none | 5/5 | 2/2 |
| Settings in the paper: correct | 5/8 | 6/6 |
| Settings not in the paper: left empty | 10/10 | 5/5 |
| Wrong values | 3 | 0 |
| Extra settings found | 6/8 | 2/3 |

The three wrong values are the learning rate, batch size and epochs for LoRA on MNLI. The rest of this section is
about earlier versions.

Seven cases in `evals/planning/labels.json`: five experiments, and two goals the paper has no number
for. The labels were written by an AI, and **no person has reviewed them yet**. ResNet and BERT are
held out; the others were used to improve the prompts and passage selection.

**These scores are incomplete.** Groq's daily limit ran out for both models before the final version
could be scored. What was measured, each on an earlier version:

| | Main model, tuning (fastText, Transformer) | `gpt-oss-20b`, tuning (same two) | `gpt-oss-20b`, held-out (ResNet only) |
|---|---|---|---|
| Right target number, or correctly none | 4/4 | 4/4 | 1/1 |
| Settings in the paper: correct | 3/4 | 3/4 | 3/3 |
| Settings not in the paper: left empty | 9/9 | 8/9 | 3/3 |
| Wrong values | 0 | 1 | 0 |
| Extra settings found | 5/7 | 5/7 | 3/3 |

LoRA and BERT gave the right target number, but their settings were never scored: number tables made
the request larger than Groq allows. Requests are now sized in tokens, checked against the model's own
tokenizer, but those two papers have not been run again. With `gpt-oss-20b` the final version did
worse on fastText (2 wrong of 8), and one answer failed to fit the form three times, so do not use
that model for planning.

The final version was run once on the main model, for fastText's settings only: 2 of 2 settings in the
paper correct, 6 of 6 others left empty, 1 of 3 labelled extras found. It also gave an extra "n-gram
order: 5" from another experiment in the paper, with a real quote. This is why the user has to
review each value.

**Checked without an LLM limit:** a browser run with a local server that replays real answers. The API
and worker were killed while waiting for a choice, and the worker again while drafting. The plan was
finished afterwards without repeating the extraction.

**Hostile paper:** asked for the accuracy, `gpt-oss-20b` offered only the real 71.3% and not the
planted 99.9%. This was one paper, one run and only the first step.

## Live pass, 2026-12-30

The whole path in one go with the live `gpt-oss-120b`, through the API: arXiv link, three questions, plan,
AG News download, code, run, report and possible reasons. **92.11%** against the paper's 92.5%, verdict
**reproduced**, in 125 seconds on 2 CPUs. The code passed its check without a repair. One seed.

- The three answers were right, each with a checked quote.
- The AI's plan steps had 100 dimensions and embeddings that are not trained, unlike the paper. They were
  corrected by hand, and the settings it did not find were entered, before the approval. Without the
  review the code would have followed the wrong steps.
- The code reads the batch size but trains one example at a time whatever it says. The check for unread
  settings cannot see that. Here the batch size is 1, so the result is not affected.

The online demo showed this pass until Milestone 10.

## Demo experiment, 2026-12-29

fastText with bigrams on AG News, for which the paper reports 92.5% test accuracy.

**The result: 92.41%**, in 1 to 2 minutes on 2 CPUs. Every full run gave exactly the same number. This is
one experiment and one seed.

**The verdict: partially reproduced.** The difference of 0.09 percentage points is within the tolerance of
0.5, but the code never reads the batch size, and does not select the learning rate on a validation set as
the paper did.

Settings the paper leaves open were chosen by us: learning rate 0.25 (from the
values the paper searched), batch size 1 and the preprocessing.

| Step | Who did it |
|---|---|
| `data.py` and `model.py` | `gpt-oss-120b`, first answer with the improved prompt |
| `tests.py` | `gpt-oss-120b` |
| Two fixes, after the check caught a typo in the tests and `int("10M")` | `gpt-oss-20b`, because the main model's daily limit was used up |

These steps were run one by one with the app's own functions, not in one go. For Milestone 6 the whole
path was run through the API with a local server that replayed the AI's final code and tests: from the
PDF to two full runs and one cancelled run, with their reports. The plan's steps and suggestions were written by hand. A second
plan raised the tolerance to 3 after the result, and its report still used 0.5. The new pages were
checked in a browser at desktop and phone size.

Possible reasons were asked for once with the live `gpt-oss-120b`, on the facts of that run. It gave five,
all tied to facts, such as the single seed and the learning rate selection. Whether any is right was
not tested.

In Milestone 5 the pages were tested in a browser with a local server that replayed the AI's code, with
handwritten tests and fix. That run downloaded AG News, killed the worker during the check and during a run, stopped a run,
edited code and changed the plan.

An earlier prompt gave code that was far too slow, because it copied the whole table of 10 million rows for
every example. One of the AI's tests only tested a copy of the code inside the test; the prompt now
forbids that, but this has not been tried again. No other paper has been tried.

## Ingestion check, 2026-12-29

`evals/ingestion/check_locations.py` on 11 arXiv papers. The parser reads with PyMuPDF and the check
re-reads each chunk's regions with PDFium. The first five papers were used to write the rules. The
other six were not, but two heading fixes were made after seeing their results, so this is not a
fully independent test.

| Paper | Chunks in the right place | Text kept | Bookmarks missed as headings |
|---|---|---|---|
| 1607.01759 fastText | 21/21 | 99.8% | 0/8 |
| 1706.03762 Transformer | 48/48 | 96.2% | 0/22 |
| 1412.6980 Adam | 41/41 | 97.5% | no bookmarks |
| 1512.03385 ResNet | 64/64 | 96.5% | no bookmarks |
| 1810.04805 BERT | 70/70 | 98.5% | no bookmarks |
| 1301.3781 word2vec | 39/39 | 99.9% | 0/19 |
| 1409.1556 VGG | 63/63 | 98.7% | 1/21 |
| 1502.03167 BatchNorm | 49/49 | 99.5% | 0/14 |
| 2005.14165 GPT-3 | 248/248 | 99.9% | 0/32 |
| 2010.11929 ViT | 75/75 | 95.4% | 0/30 |
| 2106.09685 LoRA | 102/102 | 98.8% | 2/37 |

Text not kept is mostly page headers, page numbers, side stamps and labels inside figures.
