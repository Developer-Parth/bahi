import Dexie, { type Table } from "dexie";
import type { EntryPayload } from "./canonical";

export type LocalEntry = {
  id: string;
  payload: EntryPayload;
  signature: string;
  serverSeq: number | null;
  status: "pending" | "synced" | "rejected";
  reason?: string;
};

export type Meta = { key: string; value: string };

export type AttentionRow = {
  id: string;
  kind: string;
  entry_ids: string[];
  note: string;
  created_at: string;
};

class BahiDb extends Dexie {
  entries!: Table<LocalEntry, string>;
  meta!: Table<Meta, string>;
  attention!: Table<AttentionRow, string>;

  constructor() {
    super("bahi");
    this.version(1).stores({
      entries: "id, status, serverSeq",
      meta: "key",
      attention: "id",
    });
  }
}

export const db = new BahiDb();

export async function getMeta(key: string): Promise<string | null> {
  const row = await db.meta.get(key);
  return row?.value ?? null;
}

export async function setMeta(key: string, value: string): Promise<void> {
  await db.meta.put({ key, value });
}
