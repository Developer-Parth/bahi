from __future__ import annotations

import random
import time

from factories import build_entry, register_device, signed_item

KINDS = ("sale_cash", "sale_upi", "expense")
AMOUNTS = (5000, 12000, 25000, 40000, 75000, 120000)


def header(device):
    return {"Authorization": f"Bearer {device['token']}"}


def replica_cash(entries, cash_id):
    total = 0
    for payload in entries.values():
        for line in payload["lines"]:
            if line["account_id"] != cash_id:
                continue
            total += line["amount_minor"] if line["direction"] == "debit" else -line["amount_minor"]
    return total


def run_convergence(client, seed: int, devices: int = 3, per_device: int = 12) -> dict:
    rng = random.Random(seed)
    merchant = client.post("/api/v1/merchants", json={"name": f"prop {seed}"}).json()
    accounts = {account["kind"]: account for account in merchant["accounts"]}
    shop = {"merchant_id": merchant["merchant_id"], "accounts": accounts}
    cash_id = accounts["cash"]["id"]

    peers = [register_device(client, shop, f"device-{index}") for index in range(devices)]
    local = {peer["device_id"]: {} for peer in peers}
    everything = {}

    for peer in peers:
        peer["outbox"] = []
        for _ in range(per_device):
            kind = rng.choice(KINDS)
            amount = rng.choice(AMOUNTS)
            payload = build_entry(
                shop,
                peer,
                kind,
                amount,
                occurred_at_ms=int(time.time() * 1000) - rng.randint(0, 86400000),
            )
            local[peer["device_id"]][payload["id"]] = payload
            everything[payload["id"]] = payload
            peer["outbox"].append(payload)

    common_ms = int(time.time() * 1000) - 7200000
    for peer in peers:
        twin = build_entry(shop, peer, "sale_cash", 99000, occurred_at_ms=common_ms)
        local[peer["device_id"]][twin["id"]] = twin
        everything[twin["id"]] = twin
        peer["outbox"].append(twin)
    injected = len(peers) * (len(peers) - 1) // 2

    order = list(peers)
    rng.shuffle(order)
    for peer in order:
        outbox = peer["outbox"][:]
        rng.shuffle(outbox)
        while outbox:
            size = rng.randint(1, 4)
            batch, outbox = outbox[:size], outbox[size:]
            items = [signed_item(peer, payload) for payload in batch]
            if rng.random() < 0.35:
                client.post("/api/v1/sync/push", json={"entries": items}, headers=header(peer))
            response = client.post("/api/v1/sync/push", json={"entries": items}, headers=header(peer))
            assert response.status_code == 200, response.text

    for peer in peers:
        cursor = 0
        while True:
            pulled = client.get(f"/api/v1/sync/pull?since={cursor}&limit=200", headers=header(peer)).json()
            for item in pulled["entries"]:
                local[peer["device_id"]][item["payload"]["id"]] = item["payload"]
            if not pulled["entries"]:
                break
            cursor = pulled["next_since"]

    return {
        "server_entries": client.get("/api/v1/entries?limit=500", headers=header(peers[0])).json(),
        "server_cash": client.get("/api/v1/ledger/balances", headers=header(peers[0])).json()["cash_minor"],
        "attention": client.get("/api/v1/attention", headers=header(peers[0])).json(),
        "replica_balances": {peer["device_id"]: replica_cash(local[peer["device_id"]], cash_id) for peer in peers},
        "local": local,
        "everything": everything,
        "injected": injected,
    }


def test_three_devices_converge_on_the_same_balances(client):
    for seed in (1, 2, 3, 4, 5):
        result = run_convergence(client, seed)
        assert all(balance == result["server_cash"] for balance in result["replica_balances"].values()), seed
        assert len(result["server_entries"]) == len(result["everything"]), seed
        ids = [entry["id"] for entry in result["server_entries"]]
        assert len(ids) == len(set(ids)), seed
        for replica in result["local"].values():
            assert set(replica) == set(result["everything"]), seed


def test_every_injected_duplicate_is_reported_exactly_once(client):
    result = run_convergence(client, 7)
    duplicates = [item for item in result["attention"] if item["kind"] == "possible_duplicate"]
    assert len(duplicates) == result["injected"]


def test_debits_equal_credits_across_the_whole_log(client, session):
    from sqlalchemy import text

    run_convergence(client, 11)
    row = session.execute(
        text(
            "select coalesce(sum(amount_minor) filter (where direction = 'debit'), 0) as debits, "
            "coalesce(sum(amount_minor) filter (where direction = 'credit'), 0) as credits from entry_lines"
        )
    ).one()
    assert row.debits == row.credits > 0
