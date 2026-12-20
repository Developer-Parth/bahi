const base = import.meta.env.VITE_API_URL ?? "https://bahi-eozx.onrender.com";
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
async function call(path, init = {}, token) {
    const headers = { "Content-Type": "application/json", ...init.headers };
    if (token)
        headers.Authorization = `Bearer ${token}`;
    let lastError = new Error("request failed");
    for (let attempt = 0; attempt < 4; attempt += 1) {
        try {
            const response = await fetch(`${base}/api/v1${path}`, { ...init, headers });
            if (response.ok)
                return (await response.json());
            const text = await response.text();
            if ([502, 503, 504].includes(response.status) && attempt < 3) {
                await sleep(2500 * (attempt + 1));
                continue;
            }
            throw new Error(`${response.status}: ${text}`);
        }
        catch (error) {
            lastError = error;
            if (attempt < 3 && error instanceof TypeError) {
                await sleep(2500 * (attempt + 1));
                continue;
            }
            throw error;
        }
    }
    throw lastError;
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
