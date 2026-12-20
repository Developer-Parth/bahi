from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from .models import Account, Entry, EntryLine, Merchant

KINDS = {
    "sale_cash",
    "sale_upi",
    "sale_credit",
    "receipt",
    "expense",
    "adjustment",
    "reversal",
}

SIGNED_SUM = func.sum(
    case(
        (EntryLine.direction == "debit", EntryLine.amount_minor),
        else_=-EntryLine.amount_minor,
    )
)


class LedgerError(ValueError):
    pass


def ms_to_dt(value: int) -> datetime:
    return datetime.fromtimestamp(value / 1000, tz=timezone.utc)


def dt_to_ms(value: datetime) -> int:
    return int(value.timestamp() * 1000)


def validate_lines(session: Session, merchant: Merchant, payload: dict) -> list[EntryLine]:
    if payload["kind"] not in KINDS:
        raise LedgerError(f"unknown kind {payload['kind']}")
    lines = payload["lines"]
    if len(lines) < 2:
        raise LedgerError("an entry needs at least two lines")
    debit = sum(line["amount_minor"] for line in lines if line["direction"] == "debit")
    credit = sum(line["amount_minor"] for line in lines if line["direction"] == "credit")
    if debit != credit:
        raise LedgerError(f"unbalanced entry: debits {debit} credits {credit}")
    if debit != payload["amount_minor"]:
        raise LedgerError("amount does not match the entry lines")
    if payload["amount_minor"] <= 0:
        raise LedgerError("amount must be positive")
    for line in lines:
        if line["direction"] not in ("debit", "credit"):
            raise LedgerError("line direction must be debit or credit")
        if line["amount_minor"] <= 0:
            raise LedgerError("line amount must be positive")
    account_ids = {line["account_id"] for line in lines}
    found = session.scalars(
        select(Account).where(
            Account.merchant_id == merchant.id,
            Account.id.in_([uuid.UUID(a) for a in account_ids]),
        )
    ).all()
    if len(found) != len(account_ids):
        raise LedgerError("entry references an unknown account")
    return [
        EntryLine(
            entry_id=uuid.UUID(payload["id"]),
            account_id=uuid.UUID(line["account_id"]),
            direction=line["direction"],
            amount_minor=line["amount_minor"],
        )
        for line in lines
    ]


def validate_reversal(session: Session, merchant: Merchant, payload: dict) -> Entry:
    if payload["reverses_entry_id"] is None:
        raise LedgerError("a reversal must name the entry it reverses")
    original = session.get(Entry, uuid.UUID(payload["reverses_entry_id"]))
    if original is None or original.merchant_id != merchant.id:
        raise LedgerError("reversal target not found")
    if original.kind == "reversal":
        raise LedgerError("cannot reverse a reversal")
    if original.amount_minor != payload["amount_minor"]:
        raise LedgerError("reversal amount must match the original")
    return original


def account_balance(session: Session, merchant_id: uuid.UUID, kind: str) -> int:
    value = session.scalar(
        select(func.coalesce(SIGNED_SUM, 0))
        .select_from(EntryLine)
        .join(Account, Account.id == EntryLine.account_id)
        .where(Account.merchant_id == merchant_id, Account.kind == kind)
    )
    return int(value or 0)


def party_balance(session: Session, party_id: uuid.UUID) -> int:
    value = session.scalar(
        select(func.coalesce(SIGNED_SUM, 0))
        .select_from(EntryLine)
        .join(Account, Account.id == EntryLine.account_id)
        .where(Account.party_id == party_id)
    )
    return int(value or 0)


def merchant_totals(session: Session, merchant_id: uuid.UUID) -> dict[str, int]:
    rows = session.execute(
        select(Account.kind, func.coalesce(SIGNED_SUM, 0))
        .select_from(EntryLine)
        .join(Account, Account.id == EntryLine.account_id)
        .where(Account.merchant_id == merchant_id)
        .group_by(Account.kind)
    ).all()
    totals = {kind: int(total) for kind, total in rows}
    for kind in ("cash", "bank", "receivable", "income", "expense"):
        totals.setdefault(kind, 0)
    return totals


def expected_cash(session: Session, merchant_id: uuid.UUID, until: datetime) -> int:
    value = session.scalar(
        select(func.coalesce(SIGNED_SUM, 0))
        .select_from(EntryLine)
        .join(Account, Account.id == EntryLine.account_id)
        .join(Entry, Entry.id == EntryLine.entry_id)
        .where(
            Account.merchant_id == merchant_id,
            Account.kind == "cash",
            Entry.occurred_at <= until,
        )
    )
    return int(value or 0)


def duplicate_candidates(session: Session, entry: Entry, window_seconds: int) -> list[Entry]:
    lo = entry.occurred_at - timedelta(seconds=window_seconds)
    hi = entry.occurred_at + timedelta(seconds=window_seconds)
    rows = session.scalars(
        select(Entry).where(
            Entry.merchant_id == entry.merchant_id,
            Entry.id != entry.id,
            Entry.device_id != entry.device_id,
            Entry.kind == entry.kind,
            Entry.amount_minor == entry.amount_minor,
            Entry.occurred_at >= lo,
            Entry.occurred_at <= hi,
        )
    ).all()
    return list(rows)
