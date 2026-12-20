import { useCallback, useEffect, useMemo, useState } from "react";
import { api, type Account, type Party, type StatementReport } from "./lib/api";
import { canonicalBytes } from "./lib/canonical";
import { createDeviceKeys, importPrivateKey, signPayload } from "./lib/crypto";
import { db, getMeta, setMeta } from "./lib/db";
import { accountsByKind, buildLines, buildPayload, KIND_LABEL, mirrorLines } from "./lib/entries";
import { formatPaise, parseRupees } from "./lib/money";
import { parseNote, CATEGORY_LABEL } from "./lib/model";
import { syncNow } from "./lib/sync";

type Tab = "today" | "close" | "parties" | "reconcile";

const DEVICE_NAME = "counter";

export default function App() {
  const [ready, setReady] = useState(false);
  const [merchantName, setMerchantName] = useState("");
  const [joinId, setJoinId] = useState("");
  const [merchantId, setMerchantId] = useState<string | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [parties, setParties] = useState<Party[]>([]);
  const [tab, setTab] = useState<Tab>("today");
  const [note, setNote] = useState("");
  const [amountText, setAmountText] = useState("");
  const [kind, setKind] = useState("sale_cash");
  const [partyId, setPartyId] = useState<string | null>(null);
  const [online, setOnline] = useState(navigator.onLine);
  const [pending, setPending] = useState(0);
  const [lastSynced, setLastSynced] = useState<number | null>(null);
  const [attention, setAttention] = useState<{ id: string; kind: string; note: string; entry_ids: string[] }[]>([]);
  const [rows, setRows] = useState<{ id: string; payload: { kind: string; amount_minor: number; note: string; occurred_at_ms: number }; status: string }[]>([]);
  const [cash, setCash] = useState(0);
  const [counted, setCounted] = useState("");
  const [difference, setDifference] = useState<number | null>(null);
  const [statement, setStatement] = useState<StatementReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const parsed = useMemo(() => (note.trim() ? parseNote(note) : null), [note]);

  const refresh = useCallback(async () => {
    const local = await db.entries.toArray();
    setRows(
      local
        .sort((a, b) => b.payload.occurred_at_ms - a.payload.occurred_at_ms)
        .slice(0, 40)
        .map((row) => ({ id: row.id, payload: row.payload, status: row.status })),
    );
    setPending(local.filter((row) => row.status === "pending").length);
    const synced = await getMeta("last_synced_at");
    setLastSynced(synced ? Number(synced) : null);
    setAttention(await db.attention.toArray());
  }, []);

  const bootstrap = useCallback(async () => {
    const storedToken = await getMeta("token");
    const storedMerchant = await getMeta("merchant_id");
    const jwk = await getMeta("private_key");
    if (storedToken && storedMerchant && jwk) {
      setToken(storedToken);
      setMerchantId(storedMerchant);
      setAccounts(await api.accounts(storedToken).catch(() => []));
      setParties(await api.parties(storedToken).catch(() => []));
      const balances = await api.balances(storedToken).catch(() => null);
      if (balances) setCash(balances.cash_minor);
      setReady(true);
      await refresh();
      return;
    }
    setReady(true);
  }, [refresh]);

  useEffect(() => {
    void bootstrap();
    const on = () => setOnline(true);
    const off = () => setOnline(false);
    window.addEventListener("online", on);
    window.addEventListener("offline", off);
    return () => {
      window.removeEventListener("online", on);
      window.removeEventListener("offline", off);
    };
  }, [bootstrap]);

  const startShop = async () => {
    setBusy(true);
    setError(null);
    try {
      const merchant = await api.createMerchant(merchantName || "My shop");
      const keys = await createDeviceKeys();
      const device = await api.registerDevice(merchant.merchant_id, DEVICE_NAME, keys.publicPem);
      const jwk = await crypto.subtle.exportKey("jwk", keys.privateKey);
      await setMeta("merchant_id", merchant.merchant_id);
      await setMeta("device_id", device.device_id);
      await setMeta("token", device.token);
      await setMeta("private_key", JSON.stringify(jwk));
      setMerchantId(merchant.merchant_id);
      setToken(device.token);
      setAccounts(merchant.accounts);
      setReady(true);
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  };

  const joinShop = async () => {
    setBusy(true);
    setError(null);
    try {
      const keys = await createDeviceKeys();
      const device = await api.registerDevice(joinId.trim(), DEVICE_NAME, keys.publicPem);
      const jwk = await crypto.subtle.exportKey("jwk", keys.privateKey);
      await setMeta("merchant_id", joinId.trim());
      await setMeta("device_id", device.device_id);
      await setMeta("token", device.token);
      await setMeta("private_key", JSON.stringify(jwk));
      setMerchantId(joinId.trim());
      setToken(device.token);
      setAccounts(await api.accounts(device.token));
      setParties(await api.parties(device.token));
      setReady(true);
      await refresh();
      await doSync();
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  };

  const doSync = async () => {
    if (!token) return;
    const jwk = await getMeta("private_key");
    if (!jwk) return;
    const privateKey = await importPrivateKey(JSON.parse(jwk));
    try {
      const result = await syncNow(token, privateKey);
      const balances = await api.balances(token);
      setCash(balances.cash_minor);
      setParties(await api.parties(token));
      setError(result.rejected ? `${result.rejected} entries were refused by the server` : null);
    } catch (err) {
      setError(String(err));
    }
    await refresh();
  };

  const save = async () => {
    if (!token || !merchantId) return;
    const amountMinor = parsed?.amountMinor ?? parseRupees(amountText);
    if (!amountMinor || amountMinor <= 0) {
      setError("enter an amount");
      return;
    }
    const jwk = await getMeta("private_key");
    const deviceId = await getMeta("device_id");
    if (!jwk || !deviceId) return;
    const privateKey = await importPrivateKey(JSON.parse(jwk));
    const accountsMap = accountsByKind(accounts);
    const party = parties.find((item) => item.id === partyId);
    const partyAccount = party
      ? { id: (accountsMap.receivable?.id ?? party.id), kind: "receivable", name: party.name, party_id: party.id }
      : undefined;
    try {
      const lines = buildLines(kind as "sale_cash", amountMinor, accountsMap, partyAccount);
      const seq = Number((await getMeta("device_seq")) ?? "0") + 1;
      await setMeta("device_seq", String(seq));
      const payload = buildPayload({
        id: crypto.randomUUID(),
        merchantId,
        deviceId,
        deviceSeq: seq,
        kind,
        amountMinor,
        note,
        lines,
        occurredAtMs: Date.now(),
      });
      const signature = await signPayload(privateKey, canonicalBytes(payload));
      await db.entries.put({ id: payload.id, payload, signature, serverSeq: null, status: "pending" });
      setNote("");
      setAmountText("");
      setError(null);
      await refresh();
      if (navigator.onLine) await doSync();
    } catch (err) {
      setError(String(err));
    }
  };

  const reverse = async (id: string) => {
    if (!token || !merchantId) return;
    const row = await db.entries.get(id);
    const jwk = await getMeta("private_key");
    const deviceId = await getMeta("device_id");
    if (!row || !jwk || !deviceId) return;
    const privateKey = await importPrivateKey(JSON.parse(jwk));
    const seq = Number((await getMeta("device_seq")) ?? "0") + 1;
    await setMeta("device_seq", String(seq));
    const payload = buildPayload({
      id: crypto.randomUUID(),
      merchantId,
      deviceId,
      deviceSeq: seq,
      kind: "reversal",
      amountMinor: row.payload.amount_minor,
      note: `reversal of ${row.payload.note || row.id.slice(0, 8)}`,
      lines: mirrorLines(row.payload.lines),
      occurredAtMs: Date.now(),
      reversesEntryId: row.payload.id,
    });
    const signature = await signPayload(privateKey, canonicalBytes(payload));
    await db.entries.put({ id: payload.id, payload, signature, serverSeq: null, status: "pending" });
    await refresh();
    if (navigator.onLine) await doSync();
  };

  const checkClose = async () => {
    if (!token) return;
    const countedMinor = parseRupees(counted);
    if (countedMinor === null) return;
    const result = await api.dayClose(token, Date.now(), countedMinor);
    setDifference(result.difference_minor);
  };

  const importStatement = async (file: File) => {
    if (!token) return;
    const text = await file.text();
    setStatement(await api.statement(token, text));
  };

  const bookDifference = async () => {
    if (!token || !merchantId || difference === null || difference === 0) return;
    const jwk = await getMeta("private_key");
    const deviceId = await getMeta("device_id");
    if (!jwk || !deviceId) return;
    const privateKey = await importPrivateKey(JSON.parse(jwk));
    const accountsMap = accountsByKind(accounts);
    const amountMinor = Math.abs(difference);
    const cashId = accountsMap.cash.id;
    const expenseId = accountsMap.expense.id;
    const lines =
      difference < 0
        ? [
            { account_id: expenseId, direction: "debit" as const, amount_minor: amountMinor },
            { account_id: cashId, direction: "credit" as const, amount_minor: amountMinor },
          ]
        : [
            { account_id: cashId, direction: "debit" as const, amount_minor: amountMinor },
            { account_id: expenseId, direction: "credit" as const, amount_minor: amountMinor },
          ];
    const seq = Number((await getMeta("device_seq")) ?? "0") + 1;
    await setMeta("device_seq", String(seq));
    const payload = buildPayload({
      id: crypto.randomUUID(),
      merchantId,
      deviceId,
      deviceSeq: seq,
      kind: "adjustment",
      amountMinor,
      note: `cash difference at close: counted ${counted}`,
      lines,
      occurredAtMs: Date.now(),
    });
    const signature = await signPayload(privateKey, canonicalBytes(payload));
    await db.entries.put({ id: payload.id, payload, signature, serverSeq: null, status: "pending" });
    setCounted("");
    setDifference(null);
    await refresh();
    if (navigator.onLine) await doSync();
  };

  const reverseDuplicate = async (item: { id: string; entry_ids: string[] }) => {
    const rows = await Promise.all(item.entry_ids.map((entryId) => db.entries.get(entryId)));
    const present = rows.filter(Boolean) as { id: string; payload: { occurred_at_ms: number } }[];
    if (present.length < 2) {
      await resolve(item.id, "dismissed");
      return;
    }
    const newer = present.sort((a, b) => b.payload.occurred_at_ms - a.payload.occurred_at_ms)[0];
    await reverse(newer.id);
    await resolve(item.id, "duplicate");
  };

  const resolve = async (id: string, resolution: string) => {
    if (!token) return;
    await fetch(`${import.meta.env.VITE_API_URL ?? "https://bahi-eozx.onrender.com"}/api/v1/attention/${id}/resolve`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify({ resolution }),
    });
    await db.attention.delete(id);
    await refresh();
  };

  if (!ready) return <div className="shell" />;

  if (!token) {
    return (
      <div className="shell">
        <header className="top">
          <div>
            <h1>Bahi</h1>
            <p className="muted">A shop's day book that works with no network.</p>
          </div>
        </header>
        <section className="card">
          <h2>Start a shop</h2>
          <p className="muted">This device gets its own key. Every entry you record is signed here before it syncs.</p>
          <input value={merchantName} onChange={(event) => setMerchantName(event.target.value)} placeholder="Shop name" />
          <button onClick={startShop} disabled={busy}>
            {busy ? "Setting up…" : "Create the shop"}
          </button>
          {error && <p className="error">{error}</p>}
        </section>
        <section className="card">
          <h2>Join a shop</h2>
          <p className="muted">
            A second device on the same shop. Paste the shop id the other device shows under Parties; this device gets its own key and
            only ever pushes signed entries.
          </p>
          <input value={joinId} onChange={(event) => setJoinId(event.target.value)} placeholder="shop id" />
          <button onClick={joinShop} disabled={busy || joinId.trim().length < 32}>
            Join this device
          </button>
        </section>
      </div>
    );
  }

  return (
    <div className="shell">
      <header className="top">
        <div>
          <h1>Bahi</h1>
          <p className="muted">
            Cash {formatPaise(cash)} · {parties.length} parties
          </p>
        </div>
        <button className={`pill ${online ? "ok" : "off"}`} onClick={doSync}>
          {online ? (pending ? `${pending} waiting` : "synced") : `offline · ${pending} waiting`}
        </button>
      </header>

      <nav className="tabs">
        {(["today", "close", "parties", "reconcile"] as Tab[]).map((item) => (
          <button key={item} className={tab === item ? "active" : ""} onClick={() => setTab(item)}>
            {item === "today" ? "Aaj" : item === "close" ? "Day close" : item === "parties" ? "Parties" : "Reconcile"}
          </button>
        ))}
      </nav>

      {attention.length > 0 && (
        <section className="card attention">
          <h2>{attention.length} needs a look</h2>
          {attention.map((item) => (
            <div key={item.id} className="row">
              <div>
                <strong>{item.kind.replace(/_/g, " ")}</strong>
                <p className="muted">{item.note}</p>
              </div>
              <div className="row-actions">
                {item.kind === "possible_duplicate" && (
                  <button onClick={() => reverseDuplicate(item)}>reverse the newer one</button>
                )}
                <button className={item.kind === "possible_duplicate" ? "ghost" : ""} onClick={() => resolve(item.id, "keep_both")}>
                  keep both
                </button>
                <button className="ghost" onClick={() => resolve(item.id, "dismissed")}>
                  dismiss
                </button>
              </div>
            </div>
          ))}
        </section>
      )}

      {tab === "today" && (
        <>
          <section className="card">
            <h2>New entry</h2>
            <input
              className="big"
              value={note}
              onChange={(event) => {
                setNote(event.target.value);
                const guess = parseNote(event.target.value);
                if (guess.kind !== "unknown") setKind(guess.kind);
                if (guess.amountMinor) setAmountText(String(guess.amountMinor / 100));
              }}
              placeholder="chai 40, udhaar 500 ramesh, bijli bill 2400"
            />
            <div className="guess">
              {parsed ? (
                <span>
                  {CATEGORY_LABEL[parsed.category] ?? parsed.category} · {Math.round(parsed.confidence * 100)}% sure · runs on this
                  device
                </span>
              ) : (
                <span className="muted">type a note; the model on this device fills the rest</span>
              )}
            </div>
            <div className="fields">
              <select value={kind} onChange={(event) => setKind(event.target.value)}>
                {Object.entries(KIND_LABEL)
                  .filter(([value]) => value !== "reversal" && value !== "adjustment")
                  .map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
              </select>
              <input value={amountText} onChange={(event) => setAmountText(event.target.value)} placeholder="amount ₹" />
              {(kind === "sale_credit" || kind === "receipt") && (
                <select value={partyId ?? ""} onChange={(event) => setPartyId(event.target.value)}>
                  <option value="">pick a party</option>
                  {parties.map((party) => (
                    <option key={party.id} value={party.id}>
                      {party.name}
                    </option>
                  ))}
                </select>
              )}
            </div>
            <button onClick={save}>Save entry</button>
            {error && <p className="error">{error}</p>}
          </section>

          <section className="card">
            <h2>Today</h2>
            {rows.length === 0 && <p className="muted">No entries yet.</p>}
            {rows.map((row) => (
              <div key={row.id} className="row">
                <div>
                  <strong>{formatPaise(row.payload.amount_minor)}</strong>
                  <p className="muted">
                    {KIND_LABEL[row.payload.kind] ?? row.payload.kind} · {row.payload.note || "no note"} ·{" "}
                    {new Date(row.payload.occurred_at_ms).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}
                  </p>
                </div>
                <div className="row-actions">
                  <span className={`tag ${row.status}`}>{row.status}</span>
                  {row.payload.kind !== "reversal" && (
                    <button className="ghost" onClick={() => reverse(row.id)}>
                      reverse
                    </button>
                  )}
                </div>
              </div>
            ))}
          </section>
        </>
      )}

      {tab === "close" && (
        <section className="card">
          <h2>Day close</h2>
          <p className="muted">Count the drawer. Any difference has to be booked with a reason.</p>
          <input value={counted} onChange={(event) => setCounted(event.target.value)} placeholder="counted cash ₹" />
          <button onClick={checkClose}>Check</button>
          {difference !== null && difference === 0 && <p className="ok-text">Drawer matches the ledger.</p>}
          {difference !== null && difference !== 0 && (
            <div>
              <p className="error">Difference {formatPaise(difference)}</p>
              <button onClick={bookDifference}>Book it as an adjustment</button>
            </div>
          )}
        </section>
      )}

      {tab === "parties" && (
        <section className="card">
          <h2>Parties</h2>
          <p className="muted">Shop id: {merchantId}</p>
          {parties.length === 0 && <p className="muted">No parties yet.</p>}
          {parties.map((party) => (
            <div key={party.id} className="row">
              <div>
                <strong>{party.name}</strong>
                <p className="muted">{party.phone ?? "no phone"}</p>
              </div>
              <strong>{formatPaise(party.balance_minor)}</strong>
            </div>
          ))}
          <NewParty token={token} onCreated={async () => setParties(await api.parties(token))} />
        </section>
      )}

      {tab === "reconcile" && (
        <section className="card">
          <h2>Statement</h2>
          <p className="muted">Import the UPI statement CSV. Matching is exact ref, then same day, then ±3 days.</p>
          <input type="file" accept=".csv" onChange={(event) => event.target.files && importStatement(event.target.files[0])} />
          {statement && (
            <>
              <p className="ok-text">{statement.matched.length} matched</p>
              {statement.unmatched_statement.length > 0 && (
                <>
                  <h3>On the statement, not in the book</h3>
                  {statement.unmatched_statement.map((line) => (
                    <div key={`${line.value_date}-${line.ref}-${line.amount_minor}`} className="row">
                      <div>
                        <strong>{formatPaise(line.amount_minor)}</strong>
                        <p className="muted">
                          {line.value_date} · {line.ref ?? "no ref"}
                        </p>
                      </div>
                    </div>
                  ))}
                </>
              )}
              {statement.unmatched_entries.length > 0 && (
                <>
                  <h3>In the book, not on the statement</h3>
                  {statement.unmatched_entries.map((entry) => (
                    <div key={entry.id} className="row">
                      <div>
                        <strong>{formatPaise(entry.amount_minor)}</strong>
                        <p className="muted">
                          {entry.occurred_at} · {KIND_LABEL[entry.kind] ?? entry.kind} · {entry.note || "no note"}
                        </p>
                      </div>
                    </div>
                  ))}
                </>
              )}
            </>
          )}
        </section>
      )}

      <footer className="foot">
        <span className="muted">
          {lastSynced ? `last synced ${new Date(lastSynced).toLocaleTimeString("en-IN")}` : "not synced yet"}
        </span>
      </footer>
    </div>
  );
}

function NewParty({ token, onCreated }: { token: string; onCreated: () => void }) {
  const [name, setName] = useState("");
  const [limit, setLimit] = useState("");
  return (
    <div className="row">
      <input value={name} onChange={(event) => setName(event.target.value)} placeholder="party name" />
      <input value={limit} onChange={(event) => setLimit(event.target.value)} placeholder="credit limit ₹" />
      <button
        onClick={async () => {
          await api.createParty(token, { name, credit_limit_minor: parseRupees(limit) ?? 0 });
          setName("");
          setLimit("");
          onCreated();
        }}
      >
        add
      </button>
    </div>
  );
}
