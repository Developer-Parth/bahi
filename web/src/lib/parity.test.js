import { describe, expect, it } from "vitest";
import { canonicalJson } from "./canonical";
import { PARITY_VECTORS, parseAmountMinor, parseNote, predict } from "./model";
describe("model parity with the python training run", () => {
    it("reproduces every published probability", () => {
        for (const vector of PARITY_VECTORS) {
            const ranked = predict(vector.text);
            const found = Object.fromEntries(ranked.map((item) => [item.label, item.probability]));
            for (const [label, expected] of Object.entries(vector.probabilities)) {
                expect(Math.abs(found[label] - expected)).toBeLessThan(1e-5);
            }
        }
    });
    it("parses amounts the same way", () => {
        expect(parseAmountMinor("chai 40")).toBe(4000);
        expect(parseAmountMinor("chawal 5 kilo 350")).toBe(35000);
        expect(parseAmountMinor("1.5k ka maal")).toBe(150000);
    });
    it("abstains instead of guessing", () => {
        expect(parseNote("kuch bhi").category).toBe("unknown");
    });
});
describe("canonical payload", () => {
    it("sorts lines so a signature survives a round trip", () => {
        const payload = {
            id: "e1",
            merchant_id: "m1",
            device_id: "d1",
            device_seq: 1,
            kind: "sale_cash",
            amount_minor: 4000,
            currency: "INR",
            occurred_at_ms: 1,
            recorded_at_ms: 2,
            note: "chai",
            reverses_entry_id: null,
            lines: [
                { account_id: "b", direction: "credit", amount_minor: 4000 },
                { account_id: "a", direction: "debit", amount_minor: 4000 },
            ],
        };
        const reversed = { ...payload, lines: [...payload.lines].reverse() };
        expect(canonicalJson(payload)).toBe(canonicalJson(reversed));
        expect(canonicalJson(payload).startsWith('{"amount_minor":4000,"currency":"INR"')).toBe(true);
    });
});
