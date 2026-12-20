export type Account = { id: string; kind: string; name: string; party_id: string | null };

export type StatementLine = {
  value_date: string;
  amount_minor: number;
  ref: string | null;
  matched_entry_id: string | null;
  match_kind: string | null;
};

export type StatementReport = {
  statement_id: string;
  matched: StatementLine[];
  unmatched_statement: StatementLine[];
  unmatched_entries: { id: string; occurred_at: string; amount_minor: number; kind: string; note: string }[];
};

export type Party = {
  id: string;
  name: string;
  phone: string | null;
  credit_limit_minor: number;
  balance_minor: number;
};

const base = import.meta.env.VITE_API_URL ?? "https://bahi-eozx.onrender.com";

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

async function call<T>(path: string, init: RequestInit = {}, token?: string): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json", ...(init.headers as Record<string, string>) };
  if (token) headers.Authorization = `Bearer ${token}`;
  let lastError: unknown = new Error("request failed");
  for (let attempt = 0; attempt < 4; attempt += 1) {
    try {
      const response = await fetch(`${base}/api/v1${path}`, { ...init, headers });
      if (response.ok) return (await response.json()) as T;
      const text = await response.text();
      if ([502, 503, 504].includes(response.status) && attempt < 3) {
        await sleep(2500 * (attempt + 1));
        continue;
      }
      throw new Error(`${response.status}: ${text}`);
    } catch (error) {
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
  createMerchant: (name: string) =>
    call<{ merchant_id: string; name: string; currency: string; accounts: Account[] }>("/merchants", {
      method: "POST",
      body: JSON.stringify({ name }),
    }),
  registerDevice: (merchantId: string, name: string, publicKeyPem: string) =>
    call<{ device_id: string; name: string; token: string }>(`/merchants/${merchantId}/devices`, {
      method: "POST",
      body: JSON.stringify({ name, public_key_pem: publicKeyPem }),
    }),
  accounts: (token: string) => call<Account[]>("/accounts", {}, token),
  parties: (token: string) => call<Party[]>("/parties", {}, token),
  createParty: (token: string, body: { name: string; phone?: string; credit_limit_minor: number }) =>
    call<Party>("/parties", { method: "POST", body: JSON.stringify(body) }, token),
  push: (token: string, entries: { payload: unknown; signature: string }[]) =>
    call<{ results: { id: string; status: string; reason?: string; server_seq?: number }[] }>(
      "/sync/push",
      { method: "POST", body: JSON.stringify({ entries }) },
      token,
    ),
  pull: (token: string, since: number) =>
    call<{ entries: { payload: unknown; signature: string; server_seq: number }[]; attention: unknown[]; next_since: number }>(
      `/sync/pull?since=${since}`,
      {},
      token,
    ),
  balances: (token: string) =>
    call<{ cash_minor: number; bank_minor: number; receivable_minor: number; income_minor: number; expense_minor: number }>(
      "/ledger/balances",
      {},
      token,
    ),
  dayClose: (token: string, untilMs: number, countedCashMinor: number) =>
    call<{ expected_cash_minor: number; counted_cash_minor: number; difference_minor: number }>(
      "/day-close/check",
      { method: "POST", body: JSON.stringify({ until_ms: untilMs, counted_cash_minor: countedCashMinor }) },
      token,
    ),
  statement: (token: string, csvText: string) =>
    call<StatementReport>(
      "/statements",
      { method: "POST", body: JSON.stringify({ source: "upi", filename: "statement.csv", csv_text: csvText }) },
      token,
    ),
  entries: (token: string, limit = 40) =>
    call<{ id: string; kind: string; amount_minor: number; occurred_at: string; note: string; device_id: string; server_seq: number; reverses_entry_id: string | null }[]>(
      `/entries?limit=${limit}`,
      {},
      token,
    ),
};
