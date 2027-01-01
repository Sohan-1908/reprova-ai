# Reproducibility report: fastText, h = 10, bigram on AG

**Reproduced under the stated conditions**

- The result differs from the paper by 0.05263 percentage points, which is within the tolerance of 0.5 percentage points.

The verdict follows fixed rules. No AI took part in it.

## Comparison

|  | Value |
| --- | --- |
| Paper | Bag of Tricks for Efficient Text Classification |
| Source | https://arxiv.org/abs/1607.01759v3 |
| Metric | Test accuracy |
| Reported by the paper | 92.5 percent |
| Measured by this run | 92.4474 percent |
| Difference | -0.05263 percentage points (-0.06% of the reported value) |
| Tolerance, fixed before the result | 0.5 percentage points |

Is the comparison fair?

|  | In the paper | In this run | Result |
| --- | --- | --- | --- |
| Metric | Test accuracy, in percent | Test accuracy, in percent | Same. Its name and unit come from the plan. Whether the code computes it correctly is for the tests and for you to check. |
| Dataset | AG | AG | Same. The plan follows the paper. |
| Split | not found | 120,000 training and 7,600 test articles | Not confirmed. It was not found in the paper, so the plan assumes it. |
| Protocol | test accuracy | test accuracy | Same. The plan follows the paper. |
| Data that was used | AG | AG News | Same. Compared by name only. |
| Test examples | not found | 7,600 of 7,600 rows in test.csv | Same. The code loaded the whole test file. |

Where the paper says it:

> Page 3: “Model \| AG \| Sogou \| DBP \| Yelp P. \| Yelp F. \| Yah. A. \| Amz. F. \| Amz. P.”
> Page 3: “fastText, h = 10, bigram \| 92.5 \| 96.8 \| 98.6 \| 95.7 \| 63.9 \| 72.3 \| 60.2 \| 94.6”

## Conditions

| Setting | Value | From |
| --- | --- | --- |
| dataset name | AG | Paper, page 3 |
| dataset version | AG News, 4 classes, version by Zhang et al. (2015) | Assumption: The version that can be downloaded here. |
| dataset split | 120,000 training and 7,600 test articles | Assumption: The official split. |
| dataset preprocessing | lowercase; keep words and single punctuation marks as tokens | Assumption: Close to fastText's own script. |
| architecture | linear classifier with bag-of-words averaged embeddings and softmax | Paper, page 1 |
| optimizer | stochastic gradient descent | Paper, page 2 |
| learning rate | 0.25 | Assumption: From the range that the paper searched. |
| batch size | 1 | Assumption: fastText updates after every example. |
| epochs | 5 | Paper, page 3 |
| seed | 1 | Assumption: Any fixed seed. |
| n-gram size | unigrams and bigrams together | Assumption: Bigrams are added to the words, they do not replace them. |
| hidden units | 10 | Paper, page 3 |
| target protocol | test accuracy | Paper, page 3 |

Choices the AI listed while writing the code:

- Initialize embedding matrix with uniform random values in \[-1/hidden\_units, 1/hidden\_units\].
- Ignore tokens not present in the training vocabulary during training and evaluation.
- Store the random generator state using numpy's get\_state / set\_state for reproducibility.

## Limitations

- This is one run with one random seed. How much the result varies between seeds was not measured.
- The code and its tests were written by the same AI, and nobody has compared them with the authors' code.
- The data is “AG News”. Whether the authors used exactly this version was not checked.

## Other runs for the same result

| Run | Measured | Verdict |
| --- | --- | --- |
| 91d88ad5-26d6-4fc0-a8a8-e73d1bb41efe | 91.8684 percent | Not reproduced |
| d5ec75d2-dc20-4df2-b8c5-527a51a56fe4 | 91.8553 percent | Not reproduced |
| 5c716982-7a22-4ab2-9aad-b1df31835701 | 92.3553 percent | Partially reproduced |

## Record

|  |  |
| --- | --- |
| Run | 8818fd04-9dcc-4f5c-983d-2396ad553f24 |
| Finished | 2027-01-01 12:33 UTC |
| Duration | 47 seconds |
| Code | written by openai/gpt-oss-120b; changed by the user: model.py |
| Code hash | c6fdcf80b9c3b8ae786b5bf5f28418063d02785152bbf49e63288f7fe0ca0ef6 |
| Data, test.csv | SHA-256 521465c2428ed7f02f8d6db6ffdd4b5447c1c701962353eb2c40d548c3c85699, 7600 rows |
| Data, train.csv | SHA-256 76a0a2d2f92b286371fe4d4044640910a04a803fdd2538e0f3f29a5c6f6b672e, 120000 rows |
| Limits | 2 CPUs, 3000 MB, 1800 seconds |
| image | reprova-sandbox:531d47adc336d8e9 |
| docker | 29.10.2 |
| kernel | 6.18.58.1-microsoft-standard-WSL2 |
| image id | sha256:6c7d78e55168f60f1e34939b592a809c8491552ef48135eff1f36654bc5e1157 |
| packages | numpy 2.4.6, scipy 1.17.1, joblib 1.6.0, narwhals 2.31.0, cloudpickle 3.1.3, scikit-learn 1.9.1, threadpoolctl 3.8.0 |
| host cpus | 8 |
| architecture | x86\_64 |
| host memory bytes | 8243544064 |
