# Implementation status

| Milestone | State | Done when |
|---|---|---|
| 0 Foundation | Done; CI not yet run | One command starts everything; tests pass |
| 1 Sandbox proof | Done | Metrics saved; network, timeout and memory limits proven by tests |
| 2 Ingestion | Done | Every chunk opens at its correct page |
| 3 RAG | Done; labels await human review | Scores recorded for dense, hybrid and reranked search |
| 4 Planning | Next | Every reported value has evidence; a restart keeps the workflow |
| 5 Generate and run | Not started | An approved plan runs end to end |
| 6 Report and polish | Not started | Full demo works without mocked steps |

## Works today

- `scripts/dev.py` starts the database, API, worker and frontend
- Create and list workspaces in the UI
- Add papers by PDF upload or arXiv link, and follow their processing in the Library
- Read a paper with its outline, and open any extracted passage highlighted on its page
- Ask questions about a paper. Every statement shows quotes that were checked against the paper,
  with page and section; follow-ups and saved conversations work
- Durable job queue with retries and crash recovery
- Experiment plan schema with provenance rules, approval blockers and content hash
- Sandboxed experiment runs with recorded metrics, files, log and environment
  (`scripts/run_sample.py` runs a handwritten example)

## Known gaps

- The CI workflow has not been run: there is no GitHub remote yet
- Runs can only be started and cancelled from code or `run_sample.py`; the API and UI come in
  Milestone 5
- The sandbox image has NumPy, SciPy and scikit-learn only. Datasets are not mounted yet; the
  sample uses one bundled with scikit-learn
- No OCR: scanned PDFs are refused with an explanation
- Authors and year are only known for arXiv papers
- Equations come out as loose symbols, and figures are not read. Powers are kept after numbers
  (`10^4`), but not after letters
- Questions cover one paper at a time, and only the 6 best passages are read. If search misses, the
  app can wrongly say there is no answer, or answer from a passage about something else
- A checked quote proves the words are in the paper, not that they support the statement
- Groq's free plan allows roughly 50 questions a day and 2 a minute
- Some headings are missed (see below); their text is then filed under the section before
- Old runs are never deleted from `storage/runs`

## Question answering scores, 2026-12-29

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
