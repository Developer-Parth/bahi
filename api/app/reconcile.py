from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Account, Entry, EntryLine, Merchant, Statement, StatementLine


def parse_statement_csv(text: str) -> list[dict]:
    reader = csv.DictReader(io.StringIO(text.strip()))
    rows = []
    for raw in reader:
        lowered = {str(k).strip().lower(): (v or "").strip() for k, v in raw.items()}
        date_value = lowered.get("date") or lowered.get("value_date") or lowered.get("txn date")
        amount_value = lowered.get("amount") or lowered.get("amount_minor")
        if not date_value or not amount_value:
            raise ValueError("statement needs a date and an amount column")
        rows.append(
            {
                "value_date": _parse_date(date_value),
                "amount_minor": _parse_amount(amount_value),
                "ref": lowered.get("ref") or lowered.get("reference") or lowered.get("utr") or None,
                "narration": lowered.get("narration") or lowered.get("description") or None,
            }
        )
    return rows


def _parse_date(value: str) -> datetime:
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    raise ValueError(f"unreadable date {value}")


def _parse_amount(value: str) -> int:
    cleaned = value.replace(",", "").replace("₹", "").replace("INR", "").strip()
    negative = cleaned.startswith("-")
    cleaned = cleaned.lstrip("-")
    minor = int(round(float(cleaned) * 100))
    return -minor if negative else minor


def import_statement(session: Session, merchant: Merchant, source: str, filename: str, csv_text: str) -> Statement:
    statement = Statement(merchant_id=merchant.id, source=source, filename=filename)
    session.add(statement)
    session.flush()
    for row in parse_statement_csv(csv_text):
        session.add(
            StatementLine(
                statement_id=statement.id,
                value_date=row["value_date"],
                amount_minor=row["amount_minor"],
                ref=row["ref"],
                narration=row["narration"],
            )
        )
    session.flush()
    match_statement(session, merchant, statement)
    session.commit()
    return statement


def _bank_entries(session: Session, merchant: Merchant) -> list[Entry]:
    return list(
        session.scalars(
            select(Entry)
            .join(EntryLine, EntryLine.entry_id == Entry.id)
            .join(Account, Account.id == EntryLine.account_id)
            .where(Account.merchant_id == merchant.id, Account.kind == "bank", Entry.kind != "reversal")
            .distinct()
        ).all()
    )


def match_statement(session: Session, merchant: Merchant, statement: Statement) -> None:
    lines = list(
        session.scalars(
            select(StatementLine)
            .where(StatementLine.statement_id == statement.id)
            .order_by(StatementLine.value_date, StatementLine.id)
        ).all()
    )
    candidates = _bank_entries(session, merchant)
    used: set[uuid.UUID] = set()

    def take(line: StatementLine, kind: str, predicate) -> bool:
        for entry in sorted(candidates, key=lambda e: (e.occurred_at, str(e.id))):
            if entry.id in used or entry.amount_minor != line.amount_minor:
                continue
            if predicate(entry, line):
                used.add(entry.id)
                line.matched_entry_id = entry.id
                line.match_kind = kind
                return True
        return False

    for line in lines:
        if line.ref:
            if take(
                line,
                "exact",
                lambda e, l: (l.ref or "").lower() in (e.note or "").lower(),
            ):
                continue
        if take(line, "same_day", lambda e, l: e.occurred_at.date() == l.value_date.date()):
            continue
        take(
            line,
            "near_day",
            lambda e, l: abs((e.occurred_at - l.value_date).days) <= 3,
        )


def statement_report(session: Session, merchant: Merchant, statement: Statement) -> dict:
    lines = list(
        session.scalars(
            select(StatementLine)
            .where(StatementLine.statement_id == statement.id)
            .order_by(StatementLine.value_date, StatementLine.id)
        ).all()
    )
    matched = [line for line in lines if line.matched_entry_id is not None]
    unmatched = [line for line in lines if line.matched_entry_id is None]
    used_ids = {line.matched_entry_id for line in matched}
    bank_entries = [entry for entry in _bank_entries(session, merchant) if entry.id not in used_ids]

    def render(line: StatementLine) -> dict:
        return {
            "value_date": line.value_date.date().isoformat(),
            "amount_minor": line.amount_minor,
            "ref": line.ref,
            "matched_entry_id": line.matched_entry_id,
            "match_kind": line.match_kind,
        }

    return {
        "statement_id": statement.id,
        "matched": [render(line) for line in matched],
        "unmatched_statement": [render(line) for line in unmatched],
        "unmatched_entries": [
            {
                "id": str(entry.id),
                "occurred_at": entry.occurred_at.date().isoformat(),
                "amount_minor": entry.amount_minor,
                "kind": entry.kind,
                "note": entry.note,
            }
            for entry in bank_entries
        ],
    }
