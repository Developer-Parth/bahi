export type Line = { account_id: string; direction: "debit" | "credit"; amount_minor: number };

export type EntryPayload = {
  id: string;
  merchant_id: string;
  device_id: string;
  device_seq: number;
  kind: string;
  amount_minor: number;
  currency: string;
  occurred_at_ms: number;
  recorded_at_ms: number;
  note: string;
  reverses_entry_id: string | null;
  lines: Line[];
};

export function sortLines(lines: Line[]): Line[] {
  return [...lines].sort((a, b) => {
    if (a.account_id !== b.account_id) return a.account_id < b.account_id ? -1 : 1;
    if (a.direction !== b.direction) return a.direction < b.direction ? -1 : 1;
    return a.amount_minor - b.amount_minor;
  });
}

export function canonicalise(payload: EntryPayload): EntryPayload {
  return {
    id: payload.id,
    merchant_id: payload.merchant_id,
    device_id: payload.device_id,
    device_seq: payload.device_seq,
    kind: payload.kind,
    amount_minor: payload.amount_minor,
    currency: payload.currency,
    occurred_at_ms: payload.occurred_at_ms,
    recorded_at_ms: payload.recorded_at_ms,
    note: payload.note ?? "",
    reverses_entry_id: payload.reverses_entry_id ?? null,
    lines: sortLines(payload.lines),
  };
}

export function canonicalJson(payload: EntryPayload): string {
  const value = canonicalise(payload) as unknown as Record<string, unknown>;
  const keys = Object.keys(value).sort();
  const parts = keys.map((key) => `${JSON.stringify(key)}:${encodeValue(value[key])}`);
  return `{${parts.join(",")}}`;
}

function encodeValue(value: unknown): string {
  if (value === null || value === undefined) return "null";
  if (Array.isArray(value)) return `[${value.map(encodeValue).join(",")}]`;
  if (typeof value === "object") {
    const record = value as Record<string, unknown>;
    const keys = Object.keys(record).sort();
    return `{${keys.map((key) => `${JSON.stringify(key)}:${encodeValue(record[key])}`).join(",")}}`;
  }
  if (typeof value === "string") return JSON.stringify(value);
  if (typeof value === "number") return Number.isInteger(value) ? String(value) : String(value);
  return JSON.stringify(value);
}

export function canonicalBytes(payload: EntryPayload): Uint8Array {
  return new TextEncoder().encode(canonicalJson(payload));
}

export async function payloadHash(payload: EntryPayload): Promise<Uint8Array> {
  const digest = await crypto.subtle.digest("SHA-256", canonicalBytes(payload) as unknown as BufferSource);
  return new Uint8Array(digest);
}
