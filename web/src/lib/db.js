import Dexie from "dexie";
class BahiDb extends Dexie {
    entries;
    meta;
    attention;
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
export async function getMeta(key) {
    const row = await db.meta.get(key);
    return row?.value ?? null;
}
export async function setMeta(key, value) {
    await db.meta.put({ key, value });
}
