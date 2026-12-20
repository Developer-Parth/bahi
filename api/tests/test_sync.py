from __future__ import annotations

import time

from factories import build_entry, push, register_device, signed_item


def header(device):
    return {"Authorization": f"Bearer {device['token']}"}


def test_same_batch_sent_twice_is_a_no_op(client, shop, device):
    payload = build_entry(shop, device, "sale_cash", 25000)
    first = push(client, shop, device, [payload])
    assert first[0]["status"] == "accepted"

    item = signed_item(device, payload)
    second = client.post("/api/v1/sync/push", json={"entries": [item]}, headers=header(device)).json()
    assert second["results"][0]["status"] == "duplicate"

    balances = client.get("/api/v1/ledger/balances", headers=header(device)).json()
    assert balances["cash_minor"] == 25000


def test_tampered_payload_is_rejected(client, shop, device):
    payload = build_entry(shop, device, "sale_cash", 25000)
    item = signed_item(device, payload)
    item["payload"]["amount_minor"] = 250000
    item["payload"]["lines"][0]["amount_minor"] = 250000
    item["payload"]["lines"][1]["amount_minor"] = 250000

    response = client.post("/api/v1/sync/push", json={"entries": [item]}, headers=header(device)).json()
    assert response["results"][0]["status"] == "rejected"
    assert "signature" in response["results"][0]["reason"]


def test_entry_signed_by_one_device_cannot_claim_another(client, shop, device):
    other = register_device(client, shop, "phone")
    payload = build_entry(shop, other, "sale_cash", 10000)
    payload["device_id"] = device["device_id"]
    item = {"payload": payload, "signature": other["keys"].sign(payload)}

    response = client.post("/api/v1/sync/push", json={"entries": [item]}, headers=header(device)).json()
    assert response["results"][0]["status"] == "rejected"


def test_reused_device_sequence_is_rejected(client, shop, device):
    first = build_entry(shop, device, "sale_cash", 10000)
    push(client, shop, device, [first])

    second = build_entry(shop, device, "sale_cash", 20000)
    second["device_seq"] = first["device_seq"]
    response = client.post(
        "/api/v1/sync/push",
        json={"entries": [signed_item(device, second)]},
        headers=header(device),
    ).json()
    assert response["results"][0]["status"] == "rejected"
    assert "sequence" in response["results"][0]["reason"]


def test_pull_returns_other_devices_entries_with_verifiable_payloads(client, shop, device):
    other = register_device(client, shop, "phone")
    payload = build_entry(shop, other, "sale_upi", 80000, note="upi ref 4471")
    push(client, shop, other, [payload])

    pulled = client.get("/api/v1/sync/pull?since=0", headers=header(device)).json()
    assert len(pulled["entries"]) == 1
    returned = pulled["entries"][0]
    assert returned["payload"]["id"] == payload["id"]

    from app.canonical import canonical_bytes
    from app.signing import b64decode, load_public_key, verify_raw_signature

    assert verify_raw_signature(
        load_public_key(other["keys"].public_pem),
        b64decode(returned["signature"]),
        canonical_bytes(returned["payload"]),
    )

    later = client.get(f"/api/v1/sync/pull?since={pulled['next_since']}", headers=header(device)).json()
    assert later["entries"] == []


def test_two_devices_recording_the_same_sale_raise_a_duplicate(client, shop, device):
    other = register_device(client, shop, "phone")
    occurred = int(time.time() * 1000)
    push(client, shop, device, [build_entry(shop, device, "sale_cash", 50000, occurred_at_ms=occurred)])
    push(client, shop, other, [build_entry(shop, other, "sale_cash", 50000, occurred_at_ms=occurred + 30000)])

    attention = client.get("/api/v1/attention", headers=header(device)).json()
    duplicates = [item for item in attention if item["kind"] == "possible_duplicate"]
    assert len(duplicates) == 1

    resolved = client.post(
        f"/api/v1/attention/{duplicates[0]['id']}/resolve",
        json={"resolution": "keep_both", "note": "two customers paid the same amount"},
        headers=header(device),
    ).json()
    assert resolved["status"] == "resolved"

    remaining = client.get("/api/v1/attention", headers=header(device)).json()
    assert [item for item in remaining if item["kind"] == "possible_duplicate"] == []


def test_reversed_duplicate_leaves_one_charge(client, shop, device):
    other = register_device(client, shop, "phone")
    occurred = int(time.time() * 1000)
    first = build_entry(shop, device, "sale_cash", 50000, occurred_at_ms=occurred)
    second = build_entry(shop, other, "sale_cash", 50000, occurred_at_ms=occurred + 2000)
    push(client, shop, device, [first])
    push(client, shop, other, [second])

    reversal = build_entry(
        shop,
        other,
        "reversal",
        50000,
        reverses_entry_id=second["id"],
        lines=[
            {"account_id": shop["accounts"]["cash"]["id"], "direction": "credit", "amount_minor": 50000},
            {"account_id": shop["accounts"]["income"]["id"], "direction": "debit", "amount_minor": 50000},
        ],
    )
    push(client, shop, other, [reversal])

    balances = client.get("/api/v1/ledger/balances", headers=header(device)).json()
    assert balances["cash_minor"] == 50000
