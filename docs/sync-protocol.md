# Sync protocol

## Payload

The signed object is the entry itself, canonicalised: keys sorted, `lines` sorted by `(account_id, direction, amount_minor)`, integers in minor units, timestamps in epoch milliseconds. The signature is ECDSA P-256 over SHA-256 of those bytes, transmitted as raw `r||s` base64url.

## Push

`POST /api/v1/sync/push` with `{entries: [{payload, signature}]}`.

For each entry the server:

1. canonicalises the payload and rejects it if required fields are missing;
2. checks the payload's `device_id` and `merchant_id` match the authenticated device;
3. returns `duplicate` if the id already exists with the same payload hash, and `rejected` if the same id exists with different content;
4. verifies the signature against the device's registered public key;
5. rejects `occurred_at` more than the allowed skew in the future;
6. for a reversal, checks the target exists, belongs to this merchant, is not itself a reversal, and is not already reversed (a second reversal also raises an attention item);
7. validates double entry: at least two lines, debits equal credits, amount matches the lines, accounts belong to the merchant;
8. inserts the entry and its lines.

Per-entry status comes back as `accepted`, `duplicate` or `rejected` with a reason. A rejected entry is never dropped silently: the client stores it with its reason and it shows in the attention queue.

## Pull

`GET /api/v1/sync/pull?since=<server_seq>` returns entries from other devices with their payloads and signatures, plus open attention items. `server_seq` is a pull cursor and a display order. It never decides who wins, because nothing wins: balances are sums and sums commute.

## Why this is correct

A ledger needs a total order for statements, not for correctness. Two devices that both recorded entries offline end up with the same balance whatever order the entries arrive in. What they cannot do is decide for the user whether two similar entries are one payment or two, so the system surfaces that question instead of resolving it.

The signature is what makes the log trustworthy: a stored row cannot be altered without breaking verification (`python -m app.cli verify-all`), and one device cannot forge another's entry.
