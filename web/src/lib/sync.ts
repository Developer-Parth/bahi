import { api } from "./api";
import { canonicalBytes, payloadHash } from "./canonical";
import { db, getMeta, setMeta } from "./db";
import { signPayload } from "./crypto";
import type { EntryPayload } from "./canonical";

export type SyncState = {
  online: boolean;
  pending: number;
  lastSyncedAt: number | null;
  attention: number;
};

export async function saveLocalEntry(payload: EntryPayload, signature: string) {
  await db.entries.put({ id: payload.id, payload, signature, serverSeq: null, status: "pending" });
}

export async function pushPending(token: string, privateKey: CryptoKey): Promise<{ accepted: number; rejected: number }> {
  const pending = await db.entries.where("status").equals("pending").toArray();
  if (!pending.length) return { accepted: 0, rejected: 0 };
  const items = [];
  for (const row of pending) {
    const signature = row.signature || (await signPayload(privateKey, canonicalBytes(row.payload)));
    await payloadHash(row.payload);
    items.push({ payload: row.payload, signature });
  }
  const response = await api.push(token, items);
  let accepted = 0;
  let rejected = 0;
  for (const result of response.results) {
    if (result.status === "accepted" || result.status === "duplicate") {
      accepted += 1;
      const row = await db.entries.get(result.id);
      if (row) await db.entries.put({ ...row, status: "synced", serverSeq: result.server_seq ?? null });
    } else {
      rejected += 1;
      const row = await db.entries.get(result.id);
      if (row) await db.entries.put({ ...row, status: "rejected", reason: result.reason });
    }
  }
  return { accepted, rejected };
}

export async function pullRemote(token: string): Promise<number> {
  const since = Number((await getMeta("server_seq")) ?? "0");
  const page = await api.pull(token, since);
  for (const item of page.entries) {
    const payload = item.payload as EntryPayload;
    const existing = await db.entries.get(payload.id);
    if (existing) {
      await db.entries.put({ ...existing, serverSeq: item.server_seq, status: "synced" });
    } else {
      await db.entries.put({
        id: payload.id,
        payload,
        signature: item.signature,
        serverSeq: item.server_seq,
        status: "synced",
      });
    }
  }
  for (const item of page.attention as { id: string; kind: string; entry_ids: string[]; note: string; created_at: string }[]) {
    await db.attention.put(item);
  }
  if (page.next_since > since) await setMeta("server_seq", String(page.next_since));
  await setMeta("last_synced_at", String(Date.now()));
  return page.entries.length;
}

export async function syncNow(token: string, privateKey: CryptoKey) {
  const pushed = await pushPending(token, privateKey);
  const pulled = await pullRemote(token);
  return { ...pushed, pulled };
}
