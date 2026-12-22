"""A small supervised 1-D k-nearest-neighbor classifier. No ML runtime needed."""
import csv
import json
import math
import random
from collections import Counter
from pathlib import Path

MODEL_PATH = Path(__file__).with_name("model.json")

def baseline(lux):
    if not math.isfinite(lux) or lux < 0:
        raise ValueError("lux must be a finite nonnegative number")
    return max(0, 5 - int(lux // 10)) if lux < 50 else 0

def train(rows, output=MODEL_PATH, origin="synthetic demonstration"):
    samples = []
    for row in rows:
        lux, count = float(row[0]), int(row[1])
        if not math.isfinite(lux) or not 0 <= lux <= 60000 or not 0 <= count <= 5:
            raise ValueError("Training values outside supported range")
        samples.append([lux, count])
    if len(samples) < 12 or len({r[1] for r in samples}) != 6:
        raise ValueError("Provide at least 12 samples covering labels 0 through 5")
    model = {"algorithm": "1D kNN", "k": 3, "origin": origin, "samples": samples}
    Path(output).write_text(json.dumps(model, ensure_ascii=False), encoding="utf-8")
    return model

def predict(model, lux):
    if not math.isfinite(lux) or not 0 <= lux <= 60000:
        raise ValueError("Invalid lux")
    neighbors = sorted(model["samples"], key=lambda row: abs(row[0] - lux))[:model["k"]]
    votes = Counter(row[1] for row in neighbors)
    label = max(votes, key=lambda item: (votes[item], -item))
    return label, votes[label] / len(neighbors)

def load_model():
    return json.loads(MODEL_PATH.read_text(encoding="utf-8"))

def synthetic_rows():
    # Even spacing covers boundaries. These are labels from a design rule,
    # not observations from a physical classroom or user preference study.
    return [(index / 10, baseline(index / 10)) for index in range(1001)]

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--csv", type=Path)
    args = parser.parse_args()
    if args.csv:
        with args.csv.open(encoding="utf-8-sig", newline="") as stream:
            rows = [(r["lux"], r["target_count"]) for r in csv.DictReader(stream)]
        train(rows, origin="user-labeled calibration CSV")
    else:
        rows = synthetic_rows()
        random.Random(5).shuffle(rows)
        split = int(len(rows) * 0.8)
        model = train(rows[:split])
        test = rows[split:]
        accuracy = sum(predict(model, x)[0] == y for x, y in test) / len(test)
        metrics = {"source": "synthetic_holdout", "train": split,
                   "test": len(test), "accuracy": accuracy,
                   "note": "Agreement with design labels; not hardware accuracy"}
        MODEL_PATH.with_name("model_metrics.json").write_text(
            json.dumps(metrics, indent=2), encoding="utf-8")
        print(json.dumps(metrics))

