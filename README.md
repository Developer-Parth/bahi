# Bahi

**A shop's day book that keeps working with no network, and merges every device's entries without losing, duplicating or overwriting a rupee.**

A shop records a sale where the money changes hands, which is exactly where the signal is worst: a basement counter, a market with overloaded towers, a wedding venue. Most "offline" apps queue the write and retry it later. That is fine until two people record the same ₹500 sale, or a credit sale pushes a customer past their limit while the phone is in airplane mode.

Bahi treats a ledger as what it is: a set of facts that accumulate. Entries are signed on the device, append-only, idempotent by construction, and corrections are reversing entries. Balances are always derived. When two devices disagree, the app does not guess — it puts the case in front of a human.

```
shop device ──sign──► local IndexedDB ──push──► FastAPI ──► Postgres
     ▲                     │                        │
     └───── pull ◄─────────┴──── attention ◄────────┘
```

## What is in the box

| Piece | What it does |
| --- | --- |
| `api/` | FastAPI service, SQLAlchemy models, one Alembic migration, device tokens, sync push/pull, day close, statement reconciliation, attention queue |
| `web/` | React + TypeScript PWA. IndexedDB is the read source; the app reloads with no network. The note model runs in the browser |
| `model/` | A small model trained in the repo (numpy, no framework) that turns a shop note into a ledger entry |
| `api/tests/` | 34 tests, including a convergence property test across three devices |

## Live

- App: https://bahi-six.vercel.app
- API: https://bahi-eozx.onrender.com/docs

![The app at 1440px](docs/screenshot-desktop.png)

![The app at 390px](docs/screenshot-mobile.png)

Both are on free tiers. The API sleeps when idle, so the first request after a quiet spell takes about half a minute; after that it is quick. The database is a dedicated `bahi` database on a free Neon Postgres instance.

## Run it

```bash
docker compose up --build
```

Web on `http://localhost:8080`, API on `http://localhost:8000/docs`. The API runs `alembic upgrade head` on start.

Without Docker:

```bash
cd api
pip install -r requirements-dev.txt
export DATABASE_URL=postgresql+psycopg://bahi:bahi@localhost:5432/bahi
python -m alembic upgrade head
uvicorn app.main:app --reload
```

## The conflict model

This is the part worth reading.

- **Entries are facts.** Each one is canonicalised (sorted keys, sorted lines, integer minor units, epoch milliseconds), hashed with SHA-256 and signed with an ECDSA P-256 key that lives on the device. The server verifies the signature before it stores anything.
- **Idempotent by construction.** The entry id is generated on the device. A replayed batch is a no-op, so a lost response costs nothing.
- **Balances are derived.** Cash in hand, receivables and the day's total are sums over `entry_lines`. There is no `balance` column to get out of sync, and nothing to last-write-wins.
- **Corrections are reversing entries.** The ledger is never edited. A unique index on `reverses_entry_id` means two devices reversing the same entry offline is caught by the database, and the loser gets a plain message naming the device that got there first.
- **Duplicates are a human decision.** Same kind, same amount, within ten minutes, from two devices is *possibly* the same real payment. The system cannot know, so it raises an attention item. "Keep both" records an acknowledgement; "this was double-entered" writes a reversing entry. Both are auditable.
- **Only profile fields merge per field.** A party's name, phone and credit limit are documents, not facts, so those use a Lamport clock with a device tiebreak, and a concurrent edit keeps both values until a person picks one.

Two invariants are enforced by the database rather than by the API: a deferred constraint trigger refuses any entry whose lines do not balance, and a trigger makes `entries` append-only.

```bash
make verify     # re-verify every stored signature, then recompute balances from the log
```

## The model

`model/train.py` trains a hashed char-n-gram softmax regression in plain numpy on 216 hand-written shop notes (Hinglish, English, Devanagari), eight categories, and evaluates on 64 hand-written notes it never saw.

| Metric | Value |
| --- | --- |
| Accuracy | 0.969 |
| Macro F1 | 0.969 |
| Abstentions below 0.45 confidence | 4 of 64 |
| Training rows | 216 |

The two errors are honest and worth naming: `baki chukaya 950` is read as udhaar instead of a receipt, and `upi 640 mila` is read as a receipt instead of a UPI sale. Both are genuinely ambiguous phrasings.

The same weights run in the browser (`web/src/lib/model.ts`), so the composer autofills with no network. A test asserts the TypeScript probabilities match the Python training run to 1e-5.

The corpus is hand-written, not collected from real shops, and it shares vocabulary between train and eval. Treat the numbers as evidence that the pipeline, the abstention rule and the parity test are real — not as field accuracy.

## Tests

```bash
cd api && python -m pytest -q      # 34 tests, needs Postgres
cd web && npx vitest run           # model parity and canonical payload
```

The convergence test generates entries across three devices, shuffles them into random batches, sends a third of those batches twice to simulate a lost response, and then asserts every replica's derived cash equals the server's, that every entry exists exactly once, and that the injected duplicates are reported exactly once each.

## What this is not

- No payment rails. Statement import is a CSV a human exports; there is no UPI or bank integration.
- No GST, invoicing, inventory or multi-currency.
- No native app yet; the API is versioned and the OpenAPI schema is checked in so a mobile client can be built against a contract.
- Authentication is a device token issued at pairing. There is no user login, no password reset and no multi-user permissions.
