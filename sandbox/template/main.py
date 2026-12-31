"""Runs the experiment. This file comes from Reprova; the AI wrote data.py, model.py and tests.py.

Reads data files from /data and settings from config.json, and writes /output/metrics.json.
"""

import json
import random
import time
from pathlib import Path

import data
import model
import numpy as np
import progress

config = json.loads(Path("config.json").read_text("utf-8"))
random.seed(config["training"]["seed"])
np.random.seed(config["training"]["seed"])

started = time.monotonic()
train, test = data.load(Path("/data"), config)
if len(train) == 0 or len(test) == 0:
    raise SystemExit("data.load returned no training or no test examples")
print(f"{len(train)} training and {len(test)} test examples", flush=True)
fitted = model.train(train, config)
print(f"trained after {time.monotonic() - started:.1f} seconds", flush=True)
value = float(model.evaluate(fitted, test, config))
seconds = time.monotonic() - started

target = config["target"]
print(f"{target['metric']}: {value:.4f} {target['unit']}, after {seconds:.1f} seconds", flush=True)
in_percent = "percent" in target["unit"].lower() or "%" in target["unit"]
if in_percent and target["higher_is_better"] and 0 < value <= 1:
    raise SystemExit("model.evaluate seems to return a fraction, but the unit is percent")

metric = {"name": target["metric"][:100], "unit": target["unit"][:100], "split": "test"}
Path("/output/metrics.json").write_text(json.dumps({"metrics": [metric | {"value": value}]}))
facts = {"seconds": seconds, "train_examples": len(train), "test_examples": len(test)}
Path("/output/timing.json").write_text(json.dumps(facts))
progress.finished()
