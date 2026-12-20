import weights from "../../../model/artifacts/note_model.json";
import parity from "../../../model/artifacts/parity_vectors.json";
const MODEL = weights;
export const KIND_BY_CATEGORY = {
    sale: "sale_cash",
    upi_sale: "sale_upi",
    udhaar: "sale_credit",
    receipt: "receipt",
    purchase: "expense",
    transport: "expense",
    bills: "expense",
    wages: "expense",
};
export const CATEGORY_LABEL = {
    sale: "cash sale",
    upi_sale: "UPI sale",
    udhaar: "udhaar",
    receipt: "payment received",
    purchase: "stock",
    transport: "transport",
    bills: "bills",
    wages: "wages",
    unknown: "not sure",
};
export function normalise(text) {
    return text
        .toLowerCase()
        .trim()
        .replace(/\d+/g, "0")
        .replace(/[^0-9a-z\u0900-\u097f ]+/g, " ")
        .replace(/\s+/g, " ")
        .trim();
}
export function fnv1a(value) {
    let digest = 0x811c9dc5;
    const bytes = new TextEncoder().encode(value);
    for (const byte of bytes) {
        digest ^= byte;
        digest = Math.imul(digest, 0x01000193) >>> 0;
    }
    return digest;
}
export function features(text) {
    const vector = new Array(MODEL.dim).fill(0);
    const normalised = normalise(text);
    const padded = ` ${normalised} `;
    for (let size = MODEL.ngram_min; size <= MODEL.ngram_max; size += 1) {
        for (let index = 0; index + size <= padded.length; index += 1) {
            vector[fnv1a(padded.slice(index, index + size)) % MODEL.dim] += 1;
        }
    }
    for (const word of normalised.split(" ")) {
        if (!word)
            continue;
        vector[fnv1a(`w:${word}`) % MODEL.dim] += 1;
    }
    let norm = 0;
    for (const value of vector)
        norm += value * value;
    norm = Math.sqrt(norm);
    if (norm > 0) {
        for (let index = 0; index < vector.length; index += 1)
            vector[index] /= norm;
    }
    return vector;
}
export function predict(text) {
    const vector = features(text);
    const scores = MODEL.labels.map((label, column) => {
        let score = MODEL.bias[column];
        for (let index = 0; index < vector.length; index += 1) {
            if (vector[index])
                score += vector[index] * MODEL.weights[index][column];
        }
        return { label, score };
    });
    const highest = Math.max(...scores.map((item) => item.score));
    const exponentiated = scores.map((item) => ({ label: item.label, value: Math.exp(item.score - highest) }));
    const total = exponentiated.reduce((sum, item) => sum + item.value, 0);
    return exponentiated
        .map((item) => ({ label: item.label, probability: item.value / total }))
        .sort((a, b) => b.probability - a.probability);
}
const UNITS = new Set([
    "kilo",
    "kg",
    "gram",
    "gm",
    "litre",
    "liter",
    "ltr",
    "ml",
    "piece",
    "pieces",
    "pc",
    "packet",
    "packets",
    "bottle",
    "bottles",
    "dozen",
    "bori",
    "thaili",
]);
export function parseAmountMinor(text) {
    const pattern = /(?<![\w.])(\d{1,3}(?:,\d{2,3})+|\d+(?:\.\d+)?)\s*(k|hazaar|hazar|thousand)?/gi;
    const candidates = [];
    for (const match of text.matchAll(pattern)) {
        let value = Number(match[1].replace(/,/g, ""));
        if (match[2])
            value *= 1000;
        const rest = text.slice((match.index ?? 0) + match[0].length).trim().split(" ");
        const next = (rest[0] ?? "").replace(/[.,]/g, "").toLowerCase();
        if (UNITS.has(next))
            continue;
        candidates.push(Math.round(value * 100));
    }
    return candidates.length ? candidates[candidates.length - 1] : null;
}
export function parseNote(text) {
    const ranked = predict(text);
    const confidence = ranked[0]?.probability ?? 0;
    const category = confidence < MODEL.abstain_below ? "unknown" : ranked[0].label;
    return {
        kind: KIND_BY_CATEGORY[category] ?? "unknown",
        category,
        amountMinor: parseAmountMinor(text),
        confidence,
        alternatives: ranked.slice(0, 3),
    };
}
export const PARITY_VECTORS = parity;
