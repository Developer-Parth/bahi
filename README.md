# Bahi

A shop's day book that keeps working with no network, and merges every device's entries without losing, duplicating or overwriting a rupee.

**[Open the app](https://bahi-six.vercel.app)** · **[API docs](https://bahi-eozx.onrender.com/docs)** · **[Demo video](docs/bahi-demo.mp4)**

![The app at 1440px](docs/screenshot-desktop.png)

## The problem

A shop records a sale where the money changes hands, which is exactly where the signal is worst: a basement counter, a market with overloaded towers, a wedding venue. Every "offline" app solves this the same way — queue the write, retry it later.

That works until it doesn't:

- Two devices record the same ₹500 sale while offline. The queue replays both. The shop has been paid once and has recorded it twice.
- A credit sale pushes a customer past their limit. By the time the app knows, the goods have left the counter.
- The drawer is short at closing time and nobody can say which entry is wrong, because entries can be edited and the history is gone.

Bahi treats a ledger as what it is: a set of facts that accumulate. Entries are signed on the device, append-only, idempotent by construction, and corrections are reversing entries. Balances are always derived. When two devices disagree, the app does not guess — it puts the case in front of a person.

## What it does

- **Record with no signal.** Type `chai 40`; the model running on the device fills the kind and the amount. Save. The entry is signed, stored in IndexedDB, and the app keeps working across reloads with the network off.
- **Sync when the signal returns.** Push then pull, idempotent per entry, with a cursor the client can resume from. The pill in the corner says `offline · 2 waiting` or `synced`.
- **Catch the double entry.** Same kind, same amount, within ten minutes, from two devices raises a possible duplicate. Keep both, or reverse the newer one.
- **Close the day honestly.** Count the drawer; the ledger says what should be there; the difference has to be booked as an adjustment entry with a reason, not quietly edited away.
- **Match a statement.** Import a UPI CSV; lines match by reference, then same day, then within three days; whatever does not match is shown on both sides.

## How it is built

```
shop device ──sign──► IndexedDB ──push──► FastAPI ──► Postgres
     ▲                   │                   │
     └───── pull ◄───────┴─── attention ◄────┘
```

| Piece | What it is |
| --- | --- |
| `api/` | FastAPI, SQLAlchemy, one Alembic migration (13 tables, 2 views, 3 triggers), device tokens, sync push/pull, balances, day close, statement reconciliation, attention queue |
| `web/` | React + TypeScript PWA. IndexedDB is the read source, a service worker precaches the shell, the note model runs in the browser |
| `model/` | A small classifier trained in the repo with numpy, no framework |
| `api/tests/` | 34 tests including a convergence property test across three devices |

## The sync and conflict model

This is the part worth reading. Full detail in [`docs/sync-protocol.md`](docs/sync-protocol.md).

- **Entries are facts.** Each one is canonicalised (sorted keys, sorted lines, integer minor units, epoch milliseconds), hashed with SHA-256, and signed with an ECDSA P-256 key that lives on the device. The server verifies the signature before storing anything.
- **Idempotent by construction.** The id is generated on the device, so a replayed batch is a no-op and a lost response costs nothing.
- **Balances are derived.** Cash, receivables and the day's total are sums over `entry_lines`. There is no balance column to drift, and nothing to last-write-wins.
- **Corrections are reversing entries.** The ledger is never edited. A unique index on `reverses_entry_id` means two devices reversing the same entry offline is caught by the database, and the loser is told which device got there first.
- **Duplicates are a human decision.** The system cannot know whether two similar entries are one payment or two, so it asks.
- **Only profile fields merge per field.** A party's name, phone and credit limit are documents, not facts: those use a Lamport clock with a device tiebreak, and a concurrent edit keeps both values until a person picks.

Two invariants are enforced by the database rather than promised by the API: a deferred constraint trigger refuses any entry whose lines do not balance, and a trigger makes `entries` append-only.

```bash
make verify   # re-verify every stored signature, then recompute balances from the log
```

## The model

`model/train.py` trains a hashed character n-gram softmax regression in plain numpy on 216 hand-written shop notes (Hinglish, English, Devanagari), eight categories, and evaluates on 64 hand-written notes it never saw.

| Metric | Value |
| --- | --- |
| Accuracy | 0.969 |
| Macro F1 | 0.969 |
| Abstentions below 0.45 confidence | 4 of 64 |
| Training rows | 216 |

The two errors are worth naming: `baki chukaya 950` is read as udhaar instead of a receipt, and `upi 640 mila` as a receipt instead of a UPI sale. Both are genuinely ambiguous phrasings.

The same weights run in the browser, so the composer autofills with no network, and a test asserts the TypeScript probabilities match the Python training run to 1e-5. Model card: [`docs/model-card.md`](docs/model-card.md).

## Run it

```bash
docker compose up --build
```

Web on `http://localhost:8080`, API on `http://localhost:8000/docs`. The API applies migrations on start; `make seed` fills a demo shop with three weeks of signed entries, a duplicate and a credit breach.

Without Docker:

```bash
cd api
pip install -r requirements-dev.txt
export DATABASE_URL=postgresql+psycopg://bahi:bahi@localhost:5432/bahi
python -m alembic upgrade head
uvicorn app.main:app --reload
```

Tests:

```bash
cd api && python -m pytest -q      # 34 tests, needs Postgres
cd web && npx vitest run           # 10 tests: model parity, canonical payload, shipped weights
```

The convergence test generates entries across three devices, shuffles them into random batches, sends a third of those batches twice to simulate a lost response, and asserts every replica's derived cash equals the server's, that every entry exists exactly once, and that the injected duplicates are reported exactly once each.

## Deployment

Web on Vercel (auto-deploys from `main`), API on Render as a Docker web service, Postgres on Neon. All free tiers, no card anywhere. The API sleeps when idle, so the first request after a quiet spell takes about half a minute; the client retries a request that never reached the server, which is the same thing it does on a bad signal.

## What this is not

- No payment rails. Statement import is a CSV a human exports; there is no UPI or bank integration.
- No GST, invoicing, inventory or multi-currency.
- No native app yet. The API is versioned and the OpenAPI schema is checked in so a mobile client can be built against a contract.
- Authentication is a device token issued when a device joins a shop. There is no user login, no password reset, and no per-role permissions.
- The note model is trained on a small hand-written corpus that shares vocabulary with its evaluation set. The numbers show the pipeline works; they are not field accuracy.
