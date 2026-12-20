const base = import.meta.env.VITE_API_URL ?? "https://bahi-eozx.onrender.com";
async function call(path, init = {}, token) {
    const headers = { "Content-Type": "application/json", ...init.headers };
    if (token)
        headers.Authorization = `Bearer ${token}`;
    const response = await fetch(`${base}/api/v1${path}`, { ...init, headers });
    if (!response.ok) {
        const text = await response.text();
        throw new Error(`${response.status}: ${text}`);
    }
    return (await response.json());
}
export const api = {
    createMerchant: (name) => call("/merchants", {
        method: "POST",
        body: JSON.stringify({ name }),
    }),
    registerDevice: (merchantId, name, publicKeyPem) => call(`/merchants/${merchantId}/devices`, {
        method: "POST",
        body: JSON.stringify({ name, public_key_pem: publicKeyPem }),
    }),
    accounts: (token) => call("/accounts", {}, token),
    parties: (token) => call("/parties", {}, token),
    createParty: (token, body) => call("/parties", { method: "POST", body: JSON.stringify(body) }, token),
    push: (token, entries) => call("/sync/push", { method: "POST", body: JSON.stringify({ entries }) }, token),
    pull: (token, since) => call(`/sync/pull?since=${since}`, {}, token),
    balances: (token) => call("/ledger/balances", {}, token),
    dayClose: (token, untilMs, countedCashMinor) => call("/day-close/check", { method: "POST", body: JSON.stringify({ until_ms: untilMs, counted_cash_minor: countedCashMinor }) }, token),
    statement: (token, csvText) => call("/statements", { method: "POST", body: JSON.stringify({ source: "upi", filename: "statement.csv", csv_text: csvText }) }, token),
    entries: (token, limit = 40) => call(`/entries?limit=${limit}`, {}, token),
};
