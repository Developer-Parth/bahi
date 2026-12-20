from __future__ import annotations

import argparse
import hashlib
import sys
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text

from .canonical import canonical_bytes, payload_hash
from .db import SessionLocal
from .ledger import account_balance, merchant_totals
from .models import Account, Device, Entry, EntryLine, Merchant
from .signing import load_public_key, verify_raw_signature


def _payload(entry: Entry, lines: list[EntryLine]) -> dict:
    return {
        "id": str(entry.id),
        "merchant_id": str(entry.merchant_id),
        "device_id": str(entry.device_id),
        "device_seq": entry.device_seq,
        "kind": entry.kind,
        "amount_minor": entry.amount_minor,
        "currency": entry.currency,
        "occurred_at_ms": int(entry.occurred_at.timestamp() * 1000),
        "recorded_at_ms": int(entry.recorded_at.timestamp() * 1000),
        "note": entry.note or "",
        "reverses_entry_id": None if entry.reverses_entry_id is None else str(entry.reverses_entry_id),
        "lines": sorted(
            (
                {
                    "account_id": str(line.account_id),
                    "direction": line.direction,
                    "amount_minor": line.amount_minor,
                }
                for line in lines
            ),
            key=lambda line: (line["account_id"], line["direction"], line["amount_minor"]),
        ),
    }


def verify_all() -> int:
    session = SessionLocal()
    entries = session.scalars(select(Entry).order_by(Entry.server_seq)).all()
    checked = 0
    failures = 0
    keys: dict[uuid.UUID, str] = {}
    for entry in entries:
        device = session.get(Device, entry.device_id)
        if device is None:
            print(f"entry {entry.id}: device missing")
            failures += 1
            continue
        public_key = load_public_key(device.public_key_pem)
        lines = list(session.scalars(select(EntryLine).where(EntryLine.entry_id == entry.id)).all())
        payload = _payload(entry, lines)
        if payload_hash(payload) != entry.payload_hash:
            print(f"entry {entry.id}: payload hash mismatch")
            failures += 1
            continue
        if not verify_raw_signature(public_key, entry.signature, canonical_bytes(payload)):
            print(f"entry {entry.id}: signature does not verify")
            failures += 1
            continue
        checked += 1
    print(f"verified {checked} entries, {failures} failures")
    return 0 if failures == 0 else 1


def recompute_check() -> int:
    session = SessionLocal()
    failures = 0
    for merchant in session.scalars(select(Merchant)).all():
        accounts = session.scalars(select(Account).where(Account.merchant_id == merchant.id)).all()
        view_rows = {
            row.account_id: row.balance_minor
            for row in session.execute(
                text("select account_id, balance_minor from account_balances where merchant_id = :m"),
                {"m": merchant.id},
            )
        }
        for account in accounts:
            total = 0
            for line in session.scalars(select(EntryLine).where(EntryLine.account_id == account.id)).all():
                total += line.amount_minor if line.direction == "debit" else -line.amount_minor
            if total != view_rows.get(account.id):
                print(f"account {account.name}: replay {total} != view {view_rows.get(account.id)}")
                failures += 1
        totals = merchant_totals(session, merchant.id)
        cash = account_balance(session, merchant.id, "cash")
        if cash != totals["cash"]:
            print("cash mismatch between two code paths")
            failures += 1
    print(f"recompute check finished with {failures} failures")
    return 0 if failures == 0 else 1


def stats() -> int:
    session = SessionLocal()
    rows = session.execute(
        text(
            "select m.name, count(e.id) as entries, coalesce(sum(e.amount_minor), 0) as total "
            "from merchants m left join entries e on e.merchant_id = m.id group by m.name order by m.name"
        )
    ).all()
    for row in rows:
        print(f"{row.name}: {row.entries} entries, {row.total} minor units")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bahi")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("verify-all", help="re-verify every stored entry signature")
    sub.add_parser("recompute-check", help="recompute balances from the log and compare with the views")
    sub.add_parser("stats", help="counts per merchant")
    args = parser.parse_args(argv)
    if args.command == "verify-all":
        return verify_all()
    if args.command == "recompute-check":
        return recompute_check()
    if args.command == "stats":
        return stats()
    return 1


if __name__ == "__main__":
    sys.exit(main())
