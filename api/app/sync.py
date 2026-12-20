from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .canonical import canonical_bytes, entry_payload, payload_hash
from .config import settings
from .ledger import (
    LedgerError,
    duplicate_candidates,
    ms_to_dt,
    party_balance,
    validate_lines,
    validate_reversal,
)
from .models import (
    Account,
    AttentionItem,
    Device,
    DuplicateAck,
    Entry,
    EntryLine,
    Merchant,
    Party,
)
from .signing import b64decode, b64encode, load_public_key, verify_raw_signature


def _reject(entry_id: str, reason: str) -> dict:
    return {"id": entry_id, "status": "rejected", "reason": reason}


def _payload_from_row(entry: Entry, lines: list[EntryLine]) -> dict:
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
        "lines": [
            {
                "account_id": str(line.account_id),
                "direction": line.direction,
                "amount_minor": line.amount_minor,
            }
            for line in sorted(lines, key=lambda item: (item.account_id.hex, item.direction, item.amount_minor))
        ],
    }


def push(session: Session, merchant: Merchant, device: Device, items: list[dict]) -> list[dict]:
    results: list[dict] = []
    accepted: list[Entry] = []
    for position, item in enumerate(items):
        raw_id = ""
        try:
            raw_id = str(item.get("payload", {}).get("id", ""))
            payload = entry_payload(item["payload"])
        except (KeyError, TypeError, ValueError) as exc:
            results.append(_reject(raw_id, f"bad payload: {exc}"))
            continue

        if payload["device_id"] != str(device.id) or payload["merchant_id"] != str(merchant.id):
            results.append(_reject(payload["id"], "payload does not belong to this device and merchant"))
            continue

        existing = session.get(Entry, uuid.UUID(payload["id"]))
        if existing is not None:
            if existing.payload_hash == payload_hash(payload):
                results.append({"id": payload["id"], "status": "duplicate", "server_seq": existing.server_seq})
            else:
                results.append(_reject(payload["id"], "id reused with different content"))
            continue

        try:
            signature = b64decode(item["signature"])
        except Exception:
            results.append(_reject(payload["id"], "signature is not valid base64"))
            continue

        if not verify_raw_signature(load_public_key(device.public_key_pem), signature, canonical_bytes(payload)):
            results.append(_reject(payload["id"], "signature does not verify"))
            continue

        occurred = ms_to_dt(payload["occurred_at_ms"])
        now = datetime.now(timezone.utc)
        if occurred > now + timedelta(seconds=settings.max_clock_skew_seconds):
            results.append(_reject(payload["id"], "occurred_at is too far in the future"))
            continue

        if payload["kind"] == "reversal":
            try:
                validate_reversal(session, merchant, payload)
            except LedgerError as exc:
                results.append(_reject(payload["id"], str(exc)))
                continue
            already = session.scalar(
                select(Entry).where(Entry.reverses_entry_id == uuid.UUID(payload["reverses_entry_id"]))
            )
            if already is not None:
                session.add(
                    AttentionItem(
                        merchant_id=merchant.id,
                        kind="second_reversal",
                        entry_ids=[payload["id"], str(already.id), payload["reverses_entry_id"]],
                        note="two devices tried to reverse the same entry",
                    )
                )
                results.append(_reject(payload["id"], f"already reversed by device {already.device_id}"))
                continue

        try:
            lines = validate_lines(session, merchant, payload)
        except LedgerError as exc:
            results.append(_reject(payload["id"], str(exc)))
            continue

        entry = Entry(
            id=uuid.UUID(payload["id"]),
            merchant_id=merchant.id,
            device_id=device.id,
            device_seq=payload["device_seq"],
            occurred_at=occurred,
            recorded_at=ms_to_dt(payload["recorded_at_ms"]),
            kind=payload["kind"],
            amount_minor=payload["amount_minor"],
            currency=payload["currency"],
            reverses_entry_id=None
            if payload["reverses_entry_id"] is None
            else uuid.UUID(payload["reverses_entry_id"]),
            note=payload["note"],
            payload_hash=payload_hash(payload),
            signature=signature,
        )
        session.add(entry)
        session.add_all(lines)
        try:
            session.flush()
        except IntegrityError as exc:
            session.rollback()
            results.append(_reject(payload["id"], f"rejected by the database: {_integrity_reason(exc)}"))
            return results + [
                _reject(str(rest.get("payload", {}).get("id", "")), "batch stopped after a database conflict")
                for rest in items[position + 1 :]
            ]
        accepted.append(entry)
        results.append({"id": payload["id"], "status": "accepted", "server_seq": entry.server_seq})

    session.flush()
    for entry in accepted:
        _flag_duplicates(session, entry)
        _flag_credit_breach(session, entry)
    device.last_seen_at = datetime.now(timezone.utc)
    session.commit()
    return results


def _integrity_reason(exc: IntegrityError) -> str:
    text = str(getattr(exc, "orig", exc))
    if "uq_entry_device_seq" in text:
        return "this device sequence number was already used"
    if "uq_entry_reversal_once" in text:
        return "this entry was already reversed"
    return "integrity error"


def _flag_duplicates(session: Session, entry: Entry) -> None:
    for other in duplicate_candidates(session, entry, settings.duplicate_window_seconds):
        pair = sorted([str(entry.id), str(other.id)])
        acked = session.scalar(
            select(DuplicateAck).where(DuplicateAck.entry_a == uuid.UUID(pair[0]), DuplicateAck.entry_b == uuid.UUID(pair[1]))
        )
        if acked is not None:
            continue
        open_item = session.scalar(
            select(AttentionItem).where(
                AttentionItem.merchant_id == entry.merchant_id,
                AttentionItem.kind == "possible_duplicate",
                AttentionItem.status == "open",
                AttentionItem.entry_ids.contains(pair),
            )
        )
        if open_item is not None:
            continue
        session.add(
            AttentionItem(
                merchant_id=entry.merchant_id,
                kind="possible_duplicate",
                entry_ids=pair,
                note="two devices recorded the same amount close in time",
            )
        )


def _flag_credit_breach(session: Session, entry: Entry) -> None:
    if entry.kind != "sale_credit":
        return
    account_ids = session.scalars(select(EntryLine.account_id).where(EntryLine.entry_id == entry.id)).all()
    for account_id in account_ids:
        account = session.get(Account, account_id)
        if account is None or account.party_id is None:
            continue
        party_row = session.get(Party, account.party_id)
        if party_row is None or party_row.credit_limit_minor <= 0:
            continue
        balance = party_balance(session, party_row.id)
        if balance > party_row.credit_limit_minor:
            session.add(
                AttentionItem(
                    merchant_id=entry.merchant_id,
                    kind="credit_limit_breach",
                    entry_ids=[str(entry.id)],
                    note=f"{party_row.name} is at {balance} against a limit of {party_row.credit_limit_minor}",
                )
            )


def pull(session: Session, merchant: Merchant, since: int, limit: int) -> dict:
    rows = session.scalars(
        select(Entry)
        .where(Entry.merchant_id == merchant.id, Entry.server_seq > since)
        .order_by(Entry.server_seq)
        .limit(limit)
    ).all()
    entries = []
    for entry in rows:
        lines = session.scalars(select(EntryLine).where(EntryLine.entry_id == entry.id)).all()
        entries.append(
            {
                "payload": _payload_from_row(entry, list(lines)),
                "signature": b64encode(entry.signature),
                "server_seq": entry.server_seq,
            }
        )
    attention = session.scalars(
        select(AttentionItem)
        .where(AttentionItem.merchant_id == merchant.id, AttentionItem.status == "open")
        .order_by(AttentionItem.created_at)
    ).all()
    next_since = entries[-1]["server_seq"] if entries else since
    return {
        "entries": entries,
        "attention": [
            {
                "id": str(item.id),
                "kind": item.kind,
                "entry_ids": item.entry_ids,
                "note": item.note,
                "status": item.status,
                "created_at": item.created_at.isoformat(),
            }
            for item in attention
        ],
        "next_since": next_since,
    }
