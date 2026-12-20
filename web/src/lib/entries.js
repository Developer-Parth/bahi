export const KIND_LABEL = {
    sale_cash: "cash sale",
    sale_upi: "UPI sale",
    sale_credit: "udhaar",
    receipt: "payment received",
    expense: "expense",
    adjustment: "adjustment",
    reversal: "reversal",
};
export function accountsByKind(accounts) {
    const map = {};
    for (const account of accounts)
        map[account.kind] = account;
    return map;
}
export function buildLines(kind, amountMinor, accounts, partyAccount, expenseAccount) {
    const cash = accounts.cash.id;
    const bank = accounts.bank.id;
    const income = accounts.income.id;
    const expense = expenseAccount?.id ?? accounts.expense.id;
    switch (kind) {
        case "sale_cash":
            return [
                { account_id: cash, direction: "debit", amount_minor: amountMinor },
                { account_id: income, direction: "credit", amount_minor: amountMinor },
            ];
        case "sale_upi":
            return [
                { account_id: bank, direction: "debit", amount_minor: amountMinor },
                { account_id: income, direction: "credit", amount_minor: amountMinor },
            ];
        case "sale_credit":
            if (!partyAccount)
                throw new Error("pick a party for udhaar");
            return [
                { account_id: partyAccount.id, direction: "debit", amount_minor: amountMinor },
                { account_id: income, direction: "credit", amount_minor: amountMinor },
            ];
        case "receipt":
            if (!partyAccount)
                throw new Error("pick a party for a receipt");
            return [
                { account_id: cash, direction: "debit", amount_minor: amountMinor },
                { account_id: partyAccount.id, direction: "credit", amount_minor: amountMinor },
            ];
        case "expense":
            return [
                { account_id: expense, direction: "debit", amount_minor: amountMinor },
                { account_id: cash, direction: "credit", amount_minor: amountMinor },
            ];
        default:
            throw new Error(`unsupported kind ${kind}`);
    }
}
export function buildPayload(input) {
    return {
        id: input.id,
        merchant_id: input.merchantId,
        device_id: input.deviceId,
        device_seq: input.deviceSeq,
        kind: input.kind,
        amount_minor: input.amountMinor,
        currency: "INR",
        occurred_at_ms: input.occurredAtMs,
        recorded_at_ms: Date.now(),
        note: input.note,
        reverses_entry_id: input.reversesEntryId ?? null,
        lines: input.lines,
    };
}
export function mirrorLines(lines) {
    return lines.map((line) => ({
        ...line,
        direction: line.direction === "debit" ? "credit" : "debit",
    }));
}
