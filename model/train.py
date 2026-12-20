from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
DIM = 1024
NGRAM_MIN = 3
NGRAM_MAX = 5
EPOCHS = 400
LR = 0.35
L2 = 1e-4
SEED = 7
ABSTAIN_BELOW = 0.45
DIGITS = re.compile(r"\d+")


def normalise(text: str) -> str:
    lowered = text.lower().strip()
    lowered = DIGITS.sub("0", lowered)
    lowered = re.sub(r"[^0-9a-z\u0900-\u097f ]+", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


def fnv1a(value: str) -> int:
    digest = 0x811C9DC5
    for byte in value.encode("utf-8"):
        digest ^= byte
        digest = (digest * 0x01000193) & 0xFFFFFFFF
    return digest


def features(text: str) -> np.ndarray:
    normalised = normalise(text)
    vector = np.zeros(DIM, dtype=np.float64)
    padded = f" {normalised} "
    for size in range(NGRAM_MIN, NGRAM_MAX + 1):
        for index in range(len(padded) - size + 1):
            vector[fnv1a(padded[index : index + size]) % DIM] += 1.0
    for word in normalised.split():
        vector[fnv1a("w:" + word) % DIM] += 1.0
    norm = np.linalg.norm(vector)
    if norm > 0:
        vector /= norm
    return vector


def load_tsv(path: pathlib.Path) -> tuple[list[str], list[str]]:
    texts: list[str] = []
    labels: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        label, note = line.split("\t", 1)
        texts.append(note.strip())
        labels.append(label.strip())
    return texts, labels


def softmax(scores: np.ndarray) -> np.ndarray:
    shifted = scores - scores.max(axis=1, keepdims=True)
    exponentiated = np.exp(shifted)
    return exponentiated / exponentiated.sum(axis=1, keepdims=True)


def train(texts: list[str], labels: list[str], label_names: list[str]) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(SEED)
    X = np.vstack([features(text) for text in texts])
    index = {label: position for position, label in enumerate(label_names)}
    Y = np.zeros((len(texts), len(label_names)))
    for row, label in enumerate(labels):
        Y[row, index[label]] = 1.0
    W = np.zeros((DIM, len(label_names)))
    b = np.zeros(len(label_names))
    for epoch in range(EPOCHS):
        order = rng.permutation(len(texts))
        rate = LR / (1.0 + epoch / 120.0)
        for start in range(0, len(order), 16):
            batch = order[start : start + 16]
            probabilities = softmax(X[batch] @ W + b)
            gradient = (probabilities - Y[batch]) / len(batch)
            W -= rate * (X[batch].T @ gradient + L2 * W)
            b -= rate * gradient.sum(axis=0)
    return W, b


def evaluate(texts: list[str], labels: list[str], label_names: list[str], W: np.ndarray, b: np.ndarray) -> dict:
    X = np.vstack([features(text) for text in texts])
    probabilities = softmax(X @ W + b)
    predictions = [label_names[int(position)] for position in probabilities.argmax(axis=1)]
    index = {label: position for position, label in enumerate(label_names)}
    confusion = [[0] * len(label_names) for _ in label_names]
    for truth, predicted in zip(labels, predictions):
        confusion[index[truth]][index[predicted]] += 1
    correct = sum(1 for truth, predicted in zip(labels, predictions) if truth == predicted)
    per_class = {}
    for label in label_names:
        position = index[label]
        true_positive = confusion[position][position]
        false_positive = sum(confusion[other][position] for other in range(len(label_names)) if other != position)
        false_negative = sum(confusion[position][other] for other in range(len(label_names)) if other != position)
        precision = true_positive / (true_positive + false_positive) if true_positive + false_positive else 0.0
        recall = true_positive / (true_positive + false_negative) if true_positive + false_negative else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_class[label] = {"precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4)}
    abstained = int((probabilities.max(axis=1) < ABSTAIN_BELOW).sum())
    return {
        "rows": len(texts),
        "accuracy": round(correct / len(texts), 4),
        "macro_f1": round(sum(item["f1"] for item in per_class.values()) / len(label_names), 4),
        "abstained": abstained,
        "abstain_below": ABSTAIN_BELOW,
        "per_class": per_class,
        "confusion": confusion,
        "labels": label_names,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--train", default=str(HERE / "corpus" / "train.tsv"))
    parser.add_argument("--eval", default=str(HERE / "corpus" / "eval.tsv"))
    args = parser.parse_args()

    texts, labels = load_tsv(pathlib.Path(args.train))
    eval_texts, eval_labels = load_tsv(pathlib.Path(args.eval))
    label_names = sorted(set(labels))

    W, b = train(texts, labels, label_names)
    metrics = evaluate(eval_texts, eval_labels, label_names, W, b)

    artifacts = HERE / "artifacts"
    artifacts.mkdir(exist_ok=True)
    weights = {
        "version": 1,
        "dim": DIM,
        "ngram_min": NGRAM_MIN,
        "ngram_max": NGRAM_MAX,
        "labels": label_names,
        "weights": [[round(float(value), 6) for value in row] for row in W],
        "bias": [round(float(value), 6) for value in b],
        "abstain_below": ABSTAIN_BELOW,
        "training": {"rows": len(texts), "epochs": EPOCHS, "seed": SEED, "l2": L2, "learning_rate": LR},
    }
    (artifacts / "note_model.json").write_text(json.dumps(weights, separators=(",", ":")))
    metrics["training_rows"] = len(texts)
    metrics["weights_sha256"] = hashlib.sha256((artifacts / "note_model.json").read_bytes()).hexdigest()
    (artifacts / "metrics.json").write_text(json.dumps(metrics, indent=2))

    parity = []
    for text in ("chai 40", "upi se 500 aaya", "ramesh ko udhaar 500", "bijli bill 2400", "petrol 200", "kuch bhi"):
        vector = features(text)
        probabilities = softmax((vector @ W + b).reshape(1, -1))[0]
        parity.append(
            {
                "text": text,
                "probabilities": {label: round(float(probabilities[i]), 6) for i, label in enumerate(label_names)},
            }
        )
    (artifacts / "parity_vectors.json").write_text(json.dumps(parity, indent=2))

    print(json.dumps({k: metrics[k] for k in ("rows", "accuracy", "macro_f1", "abstained")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
