# Model card: shop note to ledger entry

## What it does

Takes a free-text shop note ("chai 40", "ramesh ko udhaar 500", "bijli bill 2400") and predicts one of eight categories, which the app maps to a ledger entry kind. A separate parser extracts the amount, skipping numbers followed by a unit word ("chawal 5 kilo 350" is ₹350, not ₹5).

## Categories

`bills`, `purchase`, `receipt`, `sale`, `transport`, `udhaar`, `upi_sale`, `wages`

`sale`, `upi_sale`, `udhaar` and `receipt` map to ledger kinds directly. `purchase`, `transport`, `bills` and `wages` map to an expense.

## Training

Hashed character 3-5 grams plus word unigrams, 1024 buckets, FNV-1a, L2 normalised. Multinomial logistic regression, plain numpy, full-batch SGD in mini-batches of 16, 400 epochs, learning rate 0.35 with decay, L2 1e-4, seed 7. Digits are normalised to `0` before hashing, so amounts never influence the category.

Reproducible: training twice with the same seed produces identical weights, and a test checks that the committed weights are the ones the trainer produces.

## Evaluation

64 hand-written notes, never seen in training, eight per category.

| Metric | Value |
| --- | --- |
| Accuracy | 0.969 |
| Macro F1 | 0.969 |
| Abstentions (confidence < 0.45) | 4 |

Per class F1: bills 1.00, purchase 1.00, sale 1.00, transport 1.00, wages 1.00, udhaar 0.94, upi_sale 0.93, receipt 0.88.

## Known limits

- The corpus is hand-written and shares vocabulary with the evaluation set, so these numbers measure the pipeline, not field accuracy.
- Code-mixed Hinglish with unusual word order is the weak spot; "baki chukaya 950" and "upi 640 mila" are both misread.
- No party-name extraction yet: the model picks the kind, not who the udhaar belongs to.
- 216 training rows is small enough that a new category would need its own hand-written set.

## Where it runs

In the browser, from committed weights, so the composer works with no network. A test asserts the TypeScript implementation matches the Python run to 1e-5.
