from __future__ import annotations

import json
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "model"))

from app.nlp import load_model, parse_amount_minor, parse_note, predict

MODEL_DIR = pathlib.Path(__file__).resolve().parents[2] / "model"


def test_metrics_meet_the_published_floor():
    metrics = json.loads((MODEL_DIR / "artifacts" / "metrics.json").read_text())
    assert metrics["rows"] >= 50
    assert metrics["accuracy"] >= 0.9
    assert metrics["macro_f1"] >= 0.85


def test_probabilities_match_the_python_training_run():
    parity = json.loads((MODEL_DIR / "artifacts" / "parity_vectors.json").read_text())
    model = load_model()
    for case in parity:
        ranked, _ = predict(case["text"])
        found = dict(ranked)
        for label, expected in case["probabilities"].items():
            assert abs(found[label] - expected) < 1e-5, (case["text"], label, found[label], expected)


@pytest.mark.parametrize(
    "text,expected",
    [
        ("chai 40", 4000),
        ("₹1,200 udhaar", 120000),
        ("chawal 5 kilo 350", 35000),
        ("doodh 2 litre 120", 12000),
        ("1.5k ka maal", 150000),
        ("3 hazaar salary", 300000),
        ("no number here", None),
    ],
)
def test_amount_parser(text, expected):
    assert parse_amount_minor(text) == expected


def test_confident_notes_map_to_a_ledger_kind():
    assert parse_note("bijli bill 2400")["kind"] == "expense"
    assert parse_note("ramesh ko udhaar 500")["kind"] == "sale_credit"
    assert parse_note("upi se 500 aaya")["kind"] == "sale_upi"
    assert parse_note("chai 40")["kind"] == "sale_cash"
    assert parse_note("ramesh se 500 mila")["kind"] == "receipt"


def test_unknown_text_abstains_instead_of_guessing():
    result = parse_note("kuch bhi")
    assert result["category"] == "unknown"
    assert result["kind"] == "unknown"


def test_training_is_reproducible():
    import train as trainer

    texts, labels = trainer.load_tsv(MODEL_DIR / "corpus" / "train.tsv")
    names = sorted(set(labels))
    first_w, first_b = trainer.train(texts, labels, names)
    second_w, second_b = trainer.train(texts, labels, names)
    assert (first_w == second_w).all()
    assert (first_b == second_b).all()


def test_the_published_weights_are_the_ones_the_trainer_produces():
    import train as trainer

    texts, labels = trainer.load_tsv(MODEL_DIR / "corpus" / "train.tsv")
    names = sorted(set(labels))
    W, b = trainer.train(texts, labels, names)
    published = json.loads((MODEL_DIR / "artifacts" / "note_model.json").read_text())
    for row in range(0, len(W), 97):
        for column in range(len(names)):
            assert abs(round(float(W[row][column]), 6) - published["weights"][row][column]) < 1e-6
    assert [round(float(value), 6) for value in b] == published["bias"]
