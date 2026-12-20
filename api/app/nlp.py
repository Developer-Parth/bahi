from __future__ import annotations

import json
import pathlib
import re

ARTIFACT = pathlib.Path(__file__).resolve().parents[2] / "model" / "artifacts" / "note_model.json"
DIGITS = re.compile(r"\d+")
CLEAN = re.compile(r"[^0-9a-z\u0900-\u097f ]+")
NUMBER = re.compile(
    r"(?<![\w.])(\d{1,3}(?:,\d{2,3})+|\d+(?:\.\d+)?)\s*(k|hazaar|hazar|thousand)?", re.IGNORECASE
)
UNITS = {
    "kilo",
    "kg",
    "gram",
    "gm",
    "litre",
    "liter",
    "ltr",
    "ml",
    "piece",
    "pieces",
    "pc",
    "packet",
    "packets",
    "bottle",
    "bottles",
    "dozen",
    "bori",
    "thaili",
}

KIND_BY_CATEGORY = {
    "sale": "sale_cash",
    "upi_sale": "sale_upi",
    "udhaar": "sale_credit",
    "receipt": "receipt",
    "purchase": "expense",
    "transport": "expense",
    "bills": "expense",
    "wages": "expense",
}

_model: dict | None = None


def load_model() -> dict:
    global _model
    if _model is None:
        _model = json.loads(ARTIFACT.read_text())
    return _model


def normalise(text: str) -> str:
    lowered = text.lower().strip()
    lowered = DIGITS.sub("0", lowered)
    lowered = CLEAN.sub(" ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


def fnv1a(value: str) -> int:
    digest = 0x811C9DC5
    for byte in value.encode("utf-8"):
        digest ^= byte
        digest = (digest * 0x01000193) & 0xFFFFFFFF
    return digest


def features(text: str) -> list[float]:
    model = load_model()
    dim = model["dim"]
    vector = [0.0] * dim
    normalised = normalise(text)
    padded = f" {normalised} "
    for size in range(model["ngram_min"], model["ngram_max"] + 1):
        for index in range(len(padded) - size + 1):
            vector[fnv1a(padded[index : index + size]) % dim] += 1.0
    for word in normalised.split():
        vector[fnv1a("w:" + word) % dim] += 1.0
    norm = sum(value * value for value in vector) ** 0.5
    if norm > 0:
        vector = [value / norm for value in vector]
    return vector


def predict(text: str) -> tuple[list[tuple[str, float]], float]:
    model = load_model()
    vector = features(text)
    scores = []
    for column, label in enumerate(model["labels"]):
        score = model["bias"][column]
        for index, value in enumerate(vector):
            if value:
                score += value * model["weights"][index][column]
        scores.append((label, score))
    highest = max(score for _, score in scores)
    exponentiated = [(label, 2.718281828459045 ** (score - highest)) for label, score in scores]
    total = sum(value for _, value in exponentiated)
    ranked = sorted(((label, value / total) for label, value in exponentiated), key=lambda item: -item[1])
    return ranked, ranked[0][1]


def parse_amount_minor(text: str) -> int | None:
    candidates = []
    for match in NUMBER.finditer(text):
        value = float(match.group(1).replace(",", ""))
        suffix = (match.group(2) or "").lower()
        if suffix:
            value *= 1000
        following = text[match.end() :].strip().split(" ")
        next_word = following[0].strip(".,").lower() if following and following[0].strip() else ""
        if next_word in UNITS:
            continue
        candidates.append(int(round(value * 100)))
    if not candidates:
        return None
    return candidates[-1]


def parse_note(text: str) -> dict:
    model = load_model()
    ranked, confidence = predict(text)
    category = ranked[0][0]
    if confidence < model["abstain_below"]:
        category = "unknown"
    return {
        "kind": KIND_BY_CATEGORY.get(category, "unknown"),
        "category": category,
        "amount_minor": parse_amount_minor(text),
        "confidence": round(confidence, 4),
        "alternatives": [{"category": label, "probability": round(value, 4)} for label, value in ranked[:3]],
    }
