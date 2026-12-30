# Reproducibility report: fastText, h = 10, bigram on AG

**Reproduced under the stated conditions**

- The result differs from the paper by 0.3947 percentage points, which is within the tolerance of 0.5 percentage points.

The verdict follows fixed rules. No AI took part in it.

## Comparison

|  | Value |
| --- | --- |
| Paper | Bag of Tricks for Efficient Text Classification |
| Source | https://arxiv.org/abs/1607.01759v3 |
| Metric | test accuracy |
| Reported by the paper | 92.5 percent |
| Measured by this run | 92.1053 percent |
| Difference | -0.3947 percentage points (-0.43% of the reported value) |
| Tolerance, fixed before the result | 0.5 percentage points |

Where the paper says it:

> Page 3: “fastText, h = 10, bigram \| 92.5 \| 96.8 \| 98.6 \| 95.7 \| 63.9 \| 72.3 \| 60.2 \| 94.6”

## Conditions

| Setting | Value | From |
| --- | --- | --- |
| dataset name | AG | Paper, page 3 |
| dataset version | AG News, 4 classes | Assumption: The usual benchmark |
| dataset split | Official train and test files | Assumption: Usual for this benchmark |
| dataset preprocessing | Lowercase; Split off punctuation | Assumption: Usual for this method |
| architecture | bag of words linear classifier with averaged word embeddings | Paper, page 1 |
| optimizer | stochastic gradient descent | Paper, page 2 |
| learning rate | 0.25 | Assumption: One of the values the paper tried |
| batch size | 1 | Assumption: Plain stochastic gradient descent |
| epochs | 5 | Paper, page 3 |
| seed | 0 | Assumption: Any fixed seed makes the run repeatable |
| n-grams | bigram | Paper, page 3 |
| hash bins | 10M | Assumption: The paper gives this for bigrams, but the AI did not find it |
| hidden units | 10 | Paper, page 3 |
| target protocol | test accuracy | Paper, page 3 |

Choices the AI listed while writing the code:

- Initialize embeddings and classifier with small normal random values using the configured seed.
- Use a deterministic MD5 hash of the feature string modulo the number of hash bins for both unigrams and bigrams.
- Average the embeddings of all feature indices (including duplicates) to obtain the document representation.
- Apply a linear decay of the learning rate from the initial value to zero over the configured number of epochs.

## Limitations

- This is one run with one random seed. How much the result varies between seeds was not measured.
- The code and its tests were written by the same AI, and nobody has compared them with the authors' code.
- The data is “AG News”. Whether the authors used exactly this version was not checked.

## Possible reasons for the difference

Hypotheses by openai/gpt-oss-120b, not findings.

- The AG News version used in the reproduction may differ from the one the authors used, leading to a slight shift in class distribution and thus a small accuracy gap.
  - Based on: From the paper, dataset name: AG / Assumed, dataset version: AG News, 4 classes (The usual benchmark) / The data is “AG News”. Whether the authors used exactly this version was not checked.
  - To check: Identify the exact dataset release (e.g., download the same archive or use the same preprocessing script) used in the paper and rerun the experiment on that version to see if the accuracy aligns.
- The single fixed random seed could cause a modest deviation; the reported result might be an average over several seeds or a different seed, so the observed 0.4% drop could be due to seed variance.
  - Based on: Assumed, seed: 0 (Any fixed seed makes the run repeatable) / Chosen by the AI that wrote the code: Initialize embeddings and classifier with small normal random values using the configured seed. / This is one run with one random seed. How much the result varies between seeds was not measured.
  - To check: Run the training multiple times with different seeds (including seed 0) and compute the mean and standard deviation of test accuracy; compare the range to the reported value.
- The deterministic MD5 hashing of feature strings may produce a different collision pattern than the authors' original hash function, subtly altering the feature representation.
  - Based on: Assumed, hash bins: 10M (The paper gives this for bigrams, but the AI did not find it) / Chosen by the AI that wrote the code: Use a deterministic MD5 hash of the feature string modulo the number of hash bins for both unigrams and bigrams.
  - To check: Replace the MD5‑based hashing with the exact hashing method described by the authors (e.g., murmurhash) and measure whether the test accuracy moves closer to 92.5%.
- The linear decay of the learning rate might be implemented differently from the paper’s schedule, affecting convergence and final performance.
  - Based on: From the paper, optimizer: stochastic gradient descent / Chosen by the AI that wrote the code: Apply a linear decay of the learning rate from the initial value to zero over the configured number of epochs.
  - To check: Train the model using the learning‑rate schedule reported in the paper (e.g., constant LR or a specific decay formula) and compare the resulting accuracy.
- Minor differences in preprocessing—such as how punctuation is split or lowercasing is applied—could change the set of bigrams and thus the classifier’s effectiveness.
  - Based on: Assumed, dataset preprocessing: Lowercase; Split off punctuation (Usual for this method) / From the paper, architecture: bag of words linear classifier with averaged word embeddings
  - To check: Apply the exact preprocessing pipeline used by the authors (e.g., use their tokenization script) and re‑evaluate to see if the accuracy gap disappears.

## Record

|  |  |
| --- | --- |
| Run | f46e6057-f85f-48da-84ef-a9750067a0e3 |
| Finished | 2026-12-30 08:45 UTC |
| Duration | 123 seconds |
| Code | written by openai/gpt-oss-120b |
| Code hash | c4a43ea32092fcbbd4243653e54d94fd722508691f55da04b58874591b6b21f9 |
| Data, test.csv | SHA-256 521465c2428ed7f02f8d6db6ffdd4b5447c1c701962353eb2c40d548c3c85699, 7600 rows |
| Data, train.csv | SHA-256 76a0a2d2f92b286371fe4d4044640910a04a803fdd2538e0f3f29a5c6f6b672e, 120000 rows |
| Limits | 2 CPUs, 2048 MB, 1200 seconds |
| image | reprova-sandbox:6efaa47ae5bbb348 |
| docker | 29.10.2 |
| kernel | 6.18.58.1-microsoft-standard-WSL2 |
| image id | sha256:71e8b7a95f8d5d26159322dbbe83661f78c44add76787b5af107e086c5494db0 |
| packages | numpy 2.4.6, scipy 1.17.1, joblib 1.6.0, narwhals 2.31.0, cloudpickle 3.1.3, scikit-learn 1.9.1, threadpoolctl 3.8.0 |
| host cpus | 8 |
| architecture | x86\_64 |
| host memory bytes | 8243544064 |
