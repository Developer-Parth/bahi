import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from "react/jsx-runtime";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./lib/api";
import { canonicalBytes } from "./lib/canonical";
import { createDeviceKeys, importPrivateKey, signPayload } from "./lib/crypto";
import { db, getMeta, setMeta } from "./lib/db";
import { accountsByKind, buildLines, buildPayload, KIND_LABEL, mirrorLines } from "./lib/entries";
import { formatPaise, parseRupees } from "./lib/money";
import { parseNote, CATEGORY_LABEL } from "./lib/model";
import { syncNow } from "./lib/sync";
const DEVICE_NAME = "counter";
export default function App() {
    const [ready, setReady] = useState(false);
    const [merchantName, setMerchantName] = useState("");
    const [joinId, setJoinId] = useState("");
    const [merchantId, setMerchantId] = useState(null);
    const [token, setToken] = useState(null);
    const [accounts, setAccounts] = useState([]);
    const [parties, setParties] = useState([]);
    const [tab, setTab] = useState("today");
    const [note, setNote] = useState("");
    const [amountText, setAmountText] = useState("");
    const [kind, setKind] = useState("sale_cash");
    const [partyId, setPartyId] = useState(null);
    const [online, setOnline] = useState(navigator.onLine);
    const [pending, setPending] = useState(0);
    const [lastSynced, setLastSynced] = useState(null);
    const [attention, setAttention] = useState([]);
    const [rows, setRows] = useState([]);
    const [cash, setCash] = useState(0);
    const [counted, setCounted] = useState("");
    const [difference, setDifference] = useState(null);
    const [statement, setStatement] = useState(null);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState(null);
    const parsed = useMemo(() => (note.trim() ? parseNote(note) : null), [note]);
    const refresh = useCallback(async () => {
        const local = await db.entries.toArray();
        setRows(local
            .sort((a, b) => b.payload.occurred_at_ms - a.payload.occurred_at_ms)
            .slice(0, 40)
            .map((row) => ({ id: row.id, payload: row.payload, status: row.status })));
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
            if (balances)
                setCash(balances.cash_minor);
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
        }
        catch (err) {
            setError(String(err));
        }
        finally {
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
        }
        catch (err) {
            setError(String(err));
        }
        finally {
            setBusy(false);
        }
    };
    const doSync = async () => {
        if (!token)
            return;
        const jwk = await getMeta("private_key");
        if (!jwk)
            return;
        const privateKey = await importPrivateKey(JSON.parse(jwk));
        try {
            const result = await syncNow(token, privateKey);
            const balances = await api.balances(token);
            setCash(balances.cash_minor);
            setParties(await api.parties(token));
            setError(result.rejected ? `${result.rejected} entries were refused by the server` : null);
        }
        catch (err) {
            setError(String(err));
        }
        await refresh();
    };
    const save = async () => {
        if (!token || !merchantId)
            return;
        const amountMinor = parsed?.amountMinor ?? parseRupees(amountText);
        if (!amountMinor || amountMinor <= 0) {
            setError("enter an amount");
            return;
        }
        const jwk = await getMeta("private_key");
        const deviceId = await getMeta("device_id");
        if (!jwk || !deviceId)
            return;
        const privateKey = await importPrivateKey(JSON.parse(jwk));
        const accountsMap = accountsByKind(accounts);
        const party = parties.find((item) => item.id === partyId);
        const partyAccount = party
            ? { id: (accountsMap.receivable?.id ?? party.id), kind: "receivable", name: party.name, party_id: party.id }
            : undefined;
        try {
            const lines = buildLines(kind, amountMinor, accountsMap, partyAccount);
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
            if (navigator.onLine)
                await doSync();
        }
        catch (err) {
            setError(String(err));
        }
    };
    const reverse = async (id) => {
        if (!token || !merchantId)
            return;
        const row = await db.entries.get(id);
        const jwk = await getMeta("private_key");
        const deviceId = await getMeta("device_id");
        if (!row || !jwk || !deviceId)
            return;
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
        if (navigator.onLine)
            await doSync();
    };
    const checkClose = async () => {
        if (!token)
            return;
        const countedMinor = parseRupees(counted);
        if (countedMinor === null)
            return;
        const result = await api.dayClose(token, Date.now(), countedMinor);
        setDifference(result.difference_minor);
    };
    const importStatement = async (file) => {
        if (!token)
            return;
        const text = await file.text();
        setStatement(await api.statement(token, text));
    };
    const bookDifference = async () => {
        if (!token || !merchantId || difference === null || difference === 0)
            return;
        const jwk = await getMeta("private_key");
        const deviceId = await getMeta("device_id");
        if (!jwk || !deviceId)
            return;
        const privateKey = await importPrivateKey(JSON.parse(jwk));
        const accountsMap = accountsByKind(accounts);
        const amountMinor = Math.abs(difference);
        const cashId = accountsMap.cash.id;
        const expenseId = accountsMap.expense.id;
        const lines = difference < 0
            ? [
                { account_id: expenseId, direction: "debit", amount_minor: amountMinor },
                { account_id: cashId, direction: "credit", amount_minor: amountMinor },
            ]
            : [
                { account_id: cashId, direction: "debit", amount_minor: amountMinor },
                { account_id: expenseId, direction: "credit", amount_minor: amountMinor },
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
        if (navigator.onLine)
            await doSync();
    };
    const reverseDuplicate = async (item) => {
        const rows = await Promise.all(item.entry_ids.map((entryId) => db.entries.get(entryId)));
        const present = rows.filter(Boolean);
        if (present.length < 2) {
            await resolve(item.id, "dismissed");
            return;
        }
        const newer = present.sort((a, b) => b.payload.occurred_at_ms - a.payload.occurred_at_ms)[0];
        await reverse(newer.id);
        await resolve(item.id, "duplicate");
    };
    const resolve = async (id, resolution) => {
        if (!token)
            return;
        await fetch(`${import.meta.env.VITE_API_URL ?? "https://bahi-eozx.onrender.com"}/api/v1/attention/${id}/resolve`, {
            method: "POST",
            headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
            body: JSON.stringify({ resolution }),
        });
        await db.attention.delete(id);
        await refresh();
    };
    if (!ready)
        return _jsx("div", { className: "shell" });
    if (!token) {
        return (_jsxs("div", { className: "shell", children: [_jsx("header", { className: "top", children: _jsxs("div", { children: [_jsx("h1", { children: "Bahi" }), _jsx("p", { className: "muted", children: "A shop's day book that works with no network." })] }) }), _jsxs("section", { className: "card", children: [_jsx("h2", { children: "Start a shop" }), _jsx("p", { className: "muted", children: "This device gets its own key. Every entry you record is signed here before it syncs." }), _jsx("input", { value: merchantName, onChange: (event) => setMerchantName(event.target.value), placeholder: "Shop name" }), _jsx("button", { onClick: startShop, disabled: busy, children: busy ? "Setting up…" : "Create the shop" }), error && _jsx("p", { className: "error", children: error })] }), _jsxs("section", { className: "card", children: [_jsx("h2", { children: "Join a shop" }), _jsx("p", { className: "muted", children: "A second device on the same shop. Paste the shop id the other device shows under Parties; this device gets its own key and only ever pushes signed entries." }), _jsx("input", { value: joinId, onChange: (event) => setJoinId(event.target.value), placeholder: "shop id" }), _jsx("button", { onClick: joinShop, disabled: busy || joinId.trim().length < 32, children: "Join this device" })] })] }));
    }
    return (_jsxs("div", { className: "shell", children: [_jsxs("header", { className: "top", children: [_jsxs("div", { children: [_jsx("h1", { children: "Bahi" }), _jsxs("p", { className: "muted", children: ["Cash ", formatPaise(cash), " \u00B7 ", parties.length, " parties"] })] }), _jsx("button", { className: `pill ${online ? "ok" : "off"}`, onClick: doSync, children: online ? (pending ? `${pending} waiting` : "synced") : `offline · ${pending} waiting` })] }), _jsx("nav", { className: "tabs", children: ["today", "close", "parties", "reconcile"].map((item) => (_jsx("button", { className: tab === item ? "active" : "", onClick: () => setTab(item), children: item === "today" ? "Aaj" : item === "close" ? "Day close" : item === "parties" ? "Parties" : "Reconcile" }, item))) }), attention.length > 0 && (_jsxs("section", { className: "card attention", children: [_jsxs("h2", { children: [attention.length, " needs a look"] }), attention.map((item) => (_jsxs("div", { className: "row", children: [_jsxs("div", { children: [_jsx("strong", { children: item.kind.replace(/_/g, " ") }), _jsx("p", { className: "muted", children: item.note })] }), _jsxs("div", { className: "row-actions", children: [item.kind === "possible_duplicate" && (_jsx("button", { onClick: () => reverseDuplicate(item), children: "reverse the newer one" })), _jsx("button", { className: item.kind === "possible_duplicate" ? "ghost" : "", onClick: () => resolve(item.id, "keep_both"), children: "keep both" }), _jsx("button", { className: "ghost", onClick: () => resolve(item.id, "dismissed"), children: "dismiss" })] })] }, item.id)))] })), tab === "today" && (_jsxs(_Fragment, { children: [_jsxs("section", { className: "card", children: [_jsx("h2", { children: "New entry" }), _jsx("input", { className: "big", value: note, onChange: (event) => {
                                    setNote(event.target.value);
                                    const guess = parseNote(event.target.value);
                                    if (guess.kind !== "unknown")
                                        setKind(guess.kind);
                                    if (guess.amountMinor)
                                        setAmountText(String(guess.amountMinor / 100));
                                }, placeholder: "chai 40, udhaar 500 ramesh, bijli bill 2400" }), _jsx("div", { className: "guess", children: parsed ? (_jsxs("span", { children: [CATEGORY_LABEL[parsed.category] ?? parsed.category, " \u00B7 ", Math.round(parsed.confidence * 100), "% sure \u00B7 runs on this device"] })) : (_jsx("span", { className: "muted", children: "type a note; the model on this device fills the rest" })) }), _jsxs("div", { className: "fields", children: [_jsx("select", { value: kind, onChange: (event) => setKind(event.target.value), children: Object.entries(KIND_LABEL)
                                            .filter(([value]) => value !== "reversal" && value !== "adjustment")
                                            .map(([value, label]) => (_jsx("option", { value: value, children: label }, value))) }), _jsx("input", { value: amountText, onChange: (event) => setAmountText(event.target.value), placeholder: "amount \u20B9" }), (kind === "sale_credit" || kind === "receipt") && (_jsxs("select", { value: partyId ?? "", onChange: (event) => setPartyId(event.target.value), children: [_jsx("option", { value: "", children: "pick a party" }), parties.map((party) => (_jsx("option", { value: party.id, children: party.name }, party.id)))] }))] }), _jsx("button", { onClick: save, children: "Save entry" }), error && _jsx("p", { className: "error", children: error })] }), _jsxs("section", { className: "card", children: [_jsx("h2", { children: "Today" }), rows.length === 0 && _jsx("p", { className: "muted", children: "No entries yet." }), rows.map((row) => (_jsxs("div", { className: "row", children: [_jsxs("div", { children: [_jsx("strong", { children: formatPaise(row.payload.amount_minor) }), _jsxs("p", { className: "muted", children: [KIND_LABEL[row.payload.kind] ?? row.payload.kind, " \u00B7 ", row.payload.note || "no note", " \u00B7", " ", new Date(row.payload.occurred_at_ms).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })] })] }), _jsxs("div", { className: "row-actions", children: [_jsx("span", { className: `tag ${row.status}`, children: row.status }), row.payload.kind !== "reversal" && (_jsx("button", { className: "ghost", onClick: () => reverse(row.id), children: "reverse" }))] })] }, row.id)))] })] })), tab === "close" && (_jsxs("section", { className: "card", children: [_jsx("h2", { children: "Day close" }), _jsx("p", { className: "muted", children: "Count the drawer. Any difference has to be booked with a reason." }), _jsx("input", { value: counted, onChange: (event) => setCounted(event.target.value), placeholder: "counted cash \u20B9" }), _jsx("button", { onClick: checkClose, children: "Check" }), difference !== null && difference === 0 && _jsx("p", { className: "ok-text", children: "Drawer matches the ledger." }), difference !== null && difference !== 0 && (_jsxs("div", { children: [_jsxs("p", { className: "error", children: ["Difference ", formatPaise(difference)] }), _jsx("button", { onClick: bookDifference, children: "Book it as an adjustment" })] }))] })), tab === "parties" && (_jsxs("section", { className: "card", children: [_jsx("h2", { children: "Parties" }), _jsxs("p", { className: "muted", children: ["Shop id: ", merchantId] }), parties.length === 0 && _jsx("p", { className: "muted", children: "No parties yet." }), parties.map((party) => (_jsxs("div", { className: "row", children: [_jsxs("div", { children: [_jsx("strong", { children: party.name }), _jsx("p", { className: "muted", children: party.phone ?? "no phone" })] }), _jsx("strong", { children: formatPaise(party.balance_minor) })] }, party.id))), _jsx(NewParty, { token: token, onCreated: async () => setParties(await api.parties(token)) })] })), tab === "reconcile" && (_jsxs("section", { className: "card", children: [_jsx("h2", { children: "Statement" }), _jsx("p", { className: "muted", children: "Import the UPI statement CSV. Matching is exact ref, then same day, then \u00B13 days." }), _jsx("input", { type: "file", accept: ".csv", onChange: (event) => event.target.files && importStatement(event.target.files[0]) }), statement && (_jsxs(_Fragment, { children: [_jsxs("p", { className: "ok-text", children: [statement.matched.length, " matched"] }), statement.unmatched_statement.length > 0 && (_jsxs(_Fragment, { children: [_jsx("h3", { children: "On the statement, not in the book" }), statement.unmatched_statement.map((line) => (_jsx("div", { className: "row", children: _jsxs("div", { children: [_jsx("strong", { children: formatPaise(line.amount_minor) }), _jsxs("p", { className: "muted", children: [line.value_date, " \u00B7 ", line.ref ?? "no ref"] })] }) }, `${line.value_date}-${line.ref}-${line.amount_minor}`)))] })), statement.unmatched_entries.length > 0 && (_jsxs(_Fragment, { children: [_jsx("h3", { children: "In the book, not on the statement" }), statement.unmatched_entries.map((entry) => (_jsx("div", { className: "row", children: _jsxs("div", { children: [_jsx("strong", { children: formatPaise(entry.amount_minor) }), _jsxs("p", { className: "muted", children: [entry.occurred_at, " \u00B7 ", KIND_LABEL[entry.kind] ?? entry.kind, " \u00B7 ", entry.note || "no note"] })] }) }, entry.id)))] }))] }))] })), _jsx("footer", { className: "foot", children: _jsx("span", { className: "muted", children: lastSynced ? `last synced ${new Date(lastSynced).toLocaleTimeString("en-IN")}` : "not synced yet" }) })] }));
}
function NewParty({ token, onCreated }) {
    const [name, setName] = useState("");
    const [limit, setLimit] = useState("");
    return (_jsxs("div", { className: "row", children: [_jsx("input", { value: name, onChange: (event) => setName(event.target.value), placeholder: "party name" }), _jsx("input", { value: limit, onChange: (event) => setLimit(event.target.value), placeholder: "credit limit \u20B9" }), _jsx("button", { onClick: async () => {
                    await api.createParty(token, { name, credit_limit_minor: parseRupees(limit) ?? 0 });
                    setName("");
                    setLimit("");
                    onCreated();
                }, children: "add" })] }));
}
