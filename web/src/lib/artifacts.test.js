import { describe, expect, it } from "vitest";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
const shippped = resolve(__dirname, "../model/note_model.json");
const canonical = resolve(__dirname, "../../../model/artifacts/note_model.json");
describe("shipped model weights", () => {
    it("are byte-identical to the artifact the trainer writes", () => {
        const digest = (path) => createHash("sha256").update(readFileSync(path)).digest("hex");
        expect(digest(shippped)).toBe(digest(canonical));
    });
});
