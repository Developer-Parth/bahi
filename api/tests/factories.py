from __future__ import annotations

import base64
import time
import uuid

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from app.canonical import canonical_bytes, entry_payload


class DeviceKeys:
    def __init__(self) -> None:
        self.private_key = ec.generate_private_key(ec.SECP256R1())
        self.public_pem = (
            self.private_key.public_key()
            .public_bytes(
                serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            .decode("utf-8")
        )

    def sign(self, payload: dict) -> str:
        der = self.private_key.sign(canonical_bytes(entry_payload(payload)), ec.ECDSA(hashes.SHA256()))
        r, s = decode_dss_signature(der)
        raw = r.to_bytes(32, "big") + s.to_bytes(32, "big")
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def register_device(client, shop, name: str) -> dict:
    keys = DeviceKeys()
    response = client.post(
        f"/api/v1/merchants/{shop['merchant_id']}/devices",
        json={"name": name, "public_key_pem": keys.public_pem},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    return {"device_id": body["device_id"], "token": body["token"], "keys": keys, "name": name}


def build_entry(
    shop,
    device,
    kind,
    amount_minor,
    occurred_at_ms=None,
    note="",
    lines=None,
    reverses_entry_id=None,
    entry_id=None,
) -> dict:
    accounts = shop["accounts"]
    if lines is None:
        lines = default_lines(kind, amount_minor, accounts)
    now = int(time.time() * 1000)
    device["seq"] = device.get("seq", 0) + 1
    return {
        "id": entry_id or str(uuid.uuid4()),
        "merchant_id": shop["merchant_id"],
        "device_id": device["device_id"],
        "device_seq": device["seq"],
        "kind": kind,
        "amount_minor": amount_minor,
        "currency": "INR",
        "occurred_at_ms": occurred_at_ms if occurred_at_ms is not None else now,
        "recorded_at_ms": now,
        "note": note,
        "reverses_entry_id": reverses_entry_id,
        "lines": lines,
    }


def default_lines(kind, amount_minor, accounts, party_account=None):
    cash = accounts["cash"]["id"]
    bank = accounts["bank"]["id"]
    income = accounts["income"]["id"]
    expense = accounts["expense"]["id"]
    if kind == "sale_cash":
        return [
            {"account_id": cash, "direction": "debit", "amount_minor": amount_minor},
            {"account_id": income, "direction": "credit", "amount_minor": amount_minor},
        ]
    if kind == "sale_upi":
        return [
            {"account_id": bank, "direction": "debit", "amount_minor": amount_minor},
            {"account_id": income, "direction": "credit", "amount_minor": amount_minor},
        ]
    if kind == "sale_credit":
        return [
            {"account_id": party_account, "direction": "debit", "amount_minor": amount_minor},
            {"account_id": income, "direction": "credit", "amount_minor": amount_minor},
        ]
    if kind == "receipt":
        return [
            {"account_id": cash, "direction": "debit", "amount_minor": amount_minor},
            {"account_id": party_account, "direction": "credit", "amount_minor": amount_minor},
        ]
    if kind == "expense":
        return [
            {"account_id": expense, "direction": "debit", "amount_minor": amount_minor},
            {"account_id": cash, "direction": "credit", "amount_minor": amount_minor},
        ]
    raise ValueError(kind)


def signed_item(device, payload):
    return {"payload": payload, "signature": device["keys"].sign(payload)}


def push(client, shop, device, payloads):
    items = [signed_item(device, payload) for payload in payloads]
    response = client.post(
        "/api/v1/sync/push",
        json={"entries": items},
        headers={"Authorization": f"Bearer {device['token']}"},
    )
    assert response.status_code == 200, response.text
    return response.json()["results"]
