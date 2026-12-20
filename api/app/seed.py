from __future__ import annotations

import base64
import csv
import hashlib
import random
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from sqlalchemy import select

from .canonical import canonical_bytes, entry_payload
from .db import SessionLocal
from .ledger import merchant_totals
from .models import Account, Device, Merchant, Party
from .sync import push

NOTES = {
    "sale_cash": ["chai 40", "sabun 35", "doodh 60", "namkeen 120", "aata 420", "chips 20", "sale 250"],
    "sale_upi": ["upi se 500", "gpay 250", "phonepe 300", "upi 1200", "qr se 300"],
    "expense": ["tempo bhada 300", "petrol 200", "bijli bill 2400", "recharge 299"],
}


def make_device(session, merchant: Merchant, name: str) -> tuple[Device, ec.EllipticCurvePrivateKey]:
    private_key = ec.generate_private_key(ec.SECP256R1())
    public_pem = (
        private_key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode("utf-8")
    )
    token = secrets.token_urlsafe(32)
    device = Device(
        merchant_id=merchant.id,
        name=name,
        public_key_pem=public_pem,
        token_hash=hashlib.sha256(token.encode()).hexdigest(),
    )
    session.add(device)
    session.flush()
    return device, private_key


def sign(private_key: ec.EllipticCurvePrivateKey, payload: dict) -> str:
    der = private_key.sign(canonical_bytes(entry_payload(payload)), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    return base64.urlsafe_b64encode(r.to_bytes(32, "big") + s.to_bytes(32, "big")).decode().rstrip("=")


def main() -> int:
    rng = random.Random(11)
    session = SessionLocal()
    merchant = Merchant(name="Demo Kirana")
    session.add(merchant)
    session.flush()
    cash = Account(merchant_id=merchant.id, kind="cash", name="Cash")
    bank = Account(merchant_id=merchant.id, kind="bank", name="Bank / UPI")
    income = Account(merchant_id=merchant.id, kind="income", name="Sales")
    expense = Account(merchant_id=merchant.id, kind="expense", name="Expenses")
    session.add_all([cash, bank, income, expense])
    parties = []
    for name, limit in (("Ramesh", 500000), ("Sunita", 300000), ("Imran", 800000)):
        party = Party(merchant_id=merchant.id, name=name, credit_limit_minor=limit)
        session.add(party)
        session.flush()
        receivable = Account(merchant_id=merchant.id, kind="receivable", name=name, party_id=party.id)
        session.add(receivable)
        parties.append((party, receivable))
    session.commit()

    counter, counter_key = make_device(session, merchant, "counter")
    phone, phone_key = make_device(session, merchant, "phone")
    session.commit()

    seq = {counter.id: 0, phone.id: 0}
    upi_rows: list[tuple[str, int, str]] = []
    now = datetime.now(timezone.utc)
    accepted = 0
    for day in range(21, -1, -1):
        for _ in range(rng.randint(1, 3)):
            device, key = (counter, counter_key) if rng.random() < 0.7 else (phone, phone_key)
            kind = rng.choice(["sale_cash", "sale_cash", "sale_cash", "sale_upi", "sale_upi", "sale_credit", "receipt", "expense"])
            amount = rng.choice([4000, 9000, 12000, 25000, 40000, 75000]) * 10
            if kind == "expense":
                amount = rng.choice([3000, 4500, 6000, 9000])
            occurred = now - timedelta(days=day, hours=rng.randint(1, 8))
            note = rng.choice(NOTES.get(kind, ["udhaar"]))
            if kind == "receipt":
                party, receivable = rng.choice(parties)
                lines = [
                    {"account_id": str(cash.id), "direction": "debit", "amount_minor": amount},
                    {"account_id": str(receivable.id), "direction": "credit", "amount_minor": amount},
                ]
                note = f"{party.name} se payment"
            elif kind == "sale_credit":
                party, receivable = rng.choice(parties)
                lines = [
                    {"account_id": str(receivable.id), "direction": "debit", "amount_minor": amount},
                    {"account_id": str(income.id), "direction": "credit", "amount_minor": amount},
                ]
                note = f"{party.name} ko udhaar"
            elif kind == "sale_upi":
                lines = [
                    {"account_id": str(bank.id), "direction": "debit", "amount_minor": amount},
                    {"account_id": str(income.id), "direction": "credit", "amount_minor": amount},
                ]
            elif kind == "expense":
                lines = [
                    {"account_id": str(expense.id), "direction": "debit", "amount_minor": amount},
                    {"account_id": str(cash.id), "direction": "credit", "amount_minor": amount},
                ]
            else:
                lines = [
                    {"account_id": str(cash.id), "direction": "debit", "amount_minor": amount},
                    {"account_id": str(income.id), "direction": "credit", "amount_minor": amount},
                ]
            seq[device.id] += 1
            payload = {
                "id": str(uuid.uuid4()),
                "merchant_id": str(merchant.id),
                "device_id": str(device.id),
                "device_seq": seq[device.id],
                "kind": kind,
                "amount_minor": amount,
                "currency": "INR",
                "occurred_at_ms": int(occurred.timestamp() * 1000),
                "recorded_at_ms": int(occurred.timestamp() * 1000),
                "note": note,
                "reverses_entry_id": None,
                "lines": lines,
            }
            results = push(session, merchant, device, [{"payload": payload, "signature": sign(key, payload)}])
            accepted += 1 if results[0]["status"] == "accepted" else 0
            if kind == "sale_upi":
                upi_rows.append((occurred.date().isoformat(), amount, f"ref{len(upi_rows) + 1001}"))

    common = now - timedelta(days=3)
    duplicate_amount = 50000
    for device, key in ((counter, counter_key), (phone, phone_key)):
        seq[device.id] += 1
        payload = {
            "id": str(uuid.uuid4()),
            "merchant_id": str(merchant.id),
            "device_id": str(device.id),
            "device_seq": seq[device.id],
            "kind": "sale_cash",
            "amount_minor": duplicate_amount,
            "currency": "INR",
            "occurred_at_ms": int(common.timestamp() * 1000),
            "recorded_at_ms": int(common.timestamp() * 1000),
            "note": "500 ka sale",
            "reverses_entry_id": None,
            "lines": [
                {"account_id": str(cash.id), "direction": "debit", "amount_minor": duplicate_amount},
                {"account_id": str(income.id), "direction": "credit", "amount_minor": duplicate_amount},
            ],
        }
        push(session, merchant, device, [{"payload": payload, "signature": sign(key, payload)}])

    statement = Path(__file__).resolve().parents[2] / "sample-statement.csv"
    with statement.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["date", "amount", "ref", "narration"])
        for date, amount, ref in upi_rows[:-1]:
            writer.writerow([date, f"{amount / 100:.2f}", ref, "UPI received"])
        writer.writerow([upi_rows[-1][0], f"{upi_rows[-1][1] / 100:.2f}", "ref9999", "UPI received"])
        writer.writerow([(now - timedelta(days=1)).date().isoformat(), "777.00", "ref7777", "UPI received"])

    totals = merchant_totals(session, merchant.id)
    print(f"merchant {merchant.id} ({merchant.name})")
    print(f"entries accepted: {accepted + 2}, cash {totals['cash']} minor units")
    print(f"parties: {len(parties)}")
    print(f"statement written to {statement} ({len(upi_rows) + 1} lines, one of them unmatched)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
