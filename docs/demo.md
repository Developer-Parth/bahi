# Three-minute demo

Setup: `docker compose up`, open `http://localhost:8080`, `make seed` already run so the shop has three weeks of entries.

**0:00 — the problem, one sentence.**
"Every shop closes the day by checking the drawer against the book, and the book lives in three places: a paper register, a phone, and a counter tablet. When the signal drops, the book splits."

**0:15 — cut the network.** Open devtools, set Network to Offline. The pill turns to "offline · 0 waiting".

**0:25 — record three entries with no network.** Type `chai 40`, then `ramesh ko udhaar 500`, then `upi 1200`. Point at the line under the box: the model on the device picks the kind and the amount, and it says "runs on this device". Save each. The pill counts them.

**0:55 — reload the page, still offline.** Everything is there. That is the service worker plus IndexedDB, not a cached API response.

**1:10 — the second device recorded the same ₹500 sale.** Bring the network back. The entries sync. The attention queue shows a possible duplicate with both devices and both times. Keep both, or reverse one. Balance moves by exactly ₹500 once, never twice.

**1:40 — day close.** Count ₹75,000 in the drawer. The ledger expects ₹75,405. The difference of ₹405 has to be booked with a reason; it becomes a real entry, not an edit.

**2:05 — the statement.** Import the UPI CSV. Three lines match, one does not, and one entry in the book has no line on the statement. Both sides are shown; nothing is silently reconciled.

**2:25 — the proof it is not a retry queue.** Run `python -m pytest tests/test_property.py -q` on screen: three devices, random batching, a third of the batches sent twice, and every replica converges to the same cash. Then `python -m app.cli verify-all`: every stored entry's signature re-verified.

**2:50 — close.** "Signed at the device, append-only, balances derived, and the one thing the system refuses to decide alone is whether two similar entries are the same payment."

## Questions to expect

- **Why not last-write-wins?** Because money is not a document. Two devices that both recorded a ₹500 sale did not disagree about a value; one of them made a mistake. LWW would silently delete a real payment.
- **Why not a CRDT library?** A document CRDT carries the whole document. This needs per-entry merge plus SQL reporting over the result, so the log and derived views fit better.
- **What if the device clock is wrong?** Ordering never uses the wall clock. The pull cursor is a server sequence; the ledger itself needs no global order because balances are sums.
- **What breaks at scale?** Pull is a full cursor scan per device; there is no snapshot bootstrap yet, so a device that has been offline for a year re-reads the whole log.
