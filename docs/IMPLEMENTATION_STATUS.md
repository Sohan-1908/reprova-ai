# Implementation status

| Milestone | State | Done when |
|---|---|---|
| 0 Foundation | Done; CI not yet run | One command starts everything; tests pass |
| 1 Sandbox proof | Done | Metrics saved; network, timeout and memory limits proven by tests |
| 2 Ingestion | Done | Every chunk opens at its correct page |
| 3 RAG | Next | Scores recorded for dense, hybrid and reranked search |
| 4 Planning | Not started | Every reported value has evidence; a restart keeps the workflow |
| 5 Generate and run | Not started | An approved plan runs end to end |
| 6 Report and polish | Not started | Full demo works without mocked steps |

## Works today

- `scripts/dev.py` starts the database, API, worker and frontend
- Create and list workspaces in the UI
- Add papers by PDF upload or arXiv link, and follow their processing in the Library
- Read a paper with its outline, and open any extracted passage highlighted on its page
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
- Equations come out as loose symbols, and figures are not read
- Some headings are missed (see below); their text is then filed under the section before
- Old runs are never deleted from `storage/runs`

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
