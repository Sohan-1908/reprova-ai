"""Handwritten sample: logistic regression on scikit-learn's bundled digits dataset.

It proves the run pipeline works. It does not reproduce any paper.
"""

import json
from pathlib import Path

from sklearn.datasets import load_digits
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

config = json.loads(Path("config.json").read_text())
print("config:", config)

features, labels = load_digits(return_X_y=True)
x_train, x_test, y_train, y_test = train_test_split(
    features,
    labels,
    test_size=config["test_size"],
    random_state=config["seed"],
    stratify=labels,
)
print(f"train: {len(x_train)} rows, test: {len(x_test)} rows")

model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=config["max_iter"]))
model.fit(x_train, y_train)
predictions = model.predict(x_test)

metrics = [
    {"name": "accuracy", "value": accuracy_score(y_test, predictions)},
    {"name": "macro_f1", "value": f1_score(y_test, predictions, average="macro")},
]
for metric in metrics:
    metric |= {"unit": "fraction", "split": "test"}
    print(f"{metric['name']}: {metric['value']:.4f}")

Path("/output/metrics.json").write_text(json.dumps({"metrics": metrics}))
Path("/output/predictions.csv").write_text(
    "label,prediction\n" + "".join(f"{a},{b}\n" for a, b in zip(y_test, predictions, strict=True))
)
