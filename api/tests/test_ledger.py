from __future__ import annotations

import uuid

import pytest
from factories import build_entry, default_lines, push, register_device


def test_balanced_sale_moves_cash_and_income(client, shop, device):
    results = push(client, shop, device, [build_entry(shop, device, "sale_cash", 45000, note="evening sales")])
    assert results[0]["status"] == "accepted"

    balances = client.get("/api/v1/ledger/balances", headers={"Authorization": f"Bearer {device['token']}"}).json()
    assert balances["cash_minor"] == 45000
    assert balances["income_minor"] == -45000


def test_unbalanced_entry_is_rejected(client, shop, device):
    payload = build_entry(
        shop,
        device,
        "sale_cash",
        10000,
        lines=[
            {"account_id": shop["accounts"]["cash"]["id"], "direction": "debit", "amount_minor": 10000},
            {"account_id": shop["accounts"]["income"]["id"], "direction": "credit", "amount_minor": 9000},
        ],
    )
    results = push(client, shop, device, [payload])
    assert results[0]["status"] == "rejected"
    assert "unbalanced" in results[0]["reason"]


def test_database_refuses_unbalanced_lines_without_the_api(client, shop, device, session):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    entry_id = uuid.uuid4()
    session.execute(
        text(
            "insert into entries (id, merchant_id, device_id, device_seq, occurred_at, recorded_at, kind, amount_minor, currency, note, payload_hash, signature) "
            "values (:id, :merchant, :device, 99, now(), now(), 'sale_cash', 500, 'INR', '', '\\x00', '\\x00')"
        ),
        {"id": entry_id, "merchant": shop["merchant_id"], "device": device["device_id"]},
    )
    session.execute(
        text(
            "insert into entry_lines (entry_id, account_id, direction, amount_minor) values "
            "(:id, :cash, 'debit', 500), (:id, :income, 'credit', 400)"
        ),
        {"id": entry_id, "cash": shop["accounts"]["cash"]["id"], "income": shop["accounts"]["income"]["id"]},
    )
    with pytest.raises(DBAPIError):
        session.commit()
    session.rollback()


def test_entries_cannot_be_updated_in_place(client, shop, device, session):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    push(client, shop, device, [build_entry(shop, device, "sale_cash", 20000)])
    with pytest.raises(DBAPIError):
        session.execute(text("update entries set amount_minor = 1"))
        session.commit()
    session.rollback()


def test_reversal_nets_the_entry_to_zero(client, shop, device):
    sale = build_entry(shop, device, "sale_cash", 30000)
    push(client, shop, device, [sale])
    reversal = build_entry(
        shop,
        device,
        "reversal",
        30000,
        reverses_entry_id=sale["id"],
        lines=[
            {"account_id": shop["accounts"]["cash"]["id"], "direction": "credit", "amount_minor": 30000},
            {"account_id": shop["accounts"]["income"]["id"], "direction": "debit", "amount_minor": 30000},
        ],
    )
    results = push(client, shop, device, [reversal])
    assert results[0]["status"] == "accepted"

    balances = client.get("/api/v1/ledger/balances", headers={"Authorization": f"Bearer {device['token']}"}).json()
    assert balances["cash_minor"] == 0


def test_second_reversal_is_refused_and_flagged(client, shop, device):
    sale = build_entry(shop, device, "sale_cash", 15000)
    push(client, shop, device, [sale])
    lines = [
        {"account_id": shop["accounts"]["cash"]["id"], "direction": "credit", "amount_minor": 15000},
        {"account_id": shop["accounts"]["income"]["id"], "direction": "debit", "amount_minor": 15000},
    ]
    first = build_entry(shop, device, "reversal", 15000, reverses_entry_id=sale["id"], lines=lines)
    push(client, shop, device, [first])

    other = register_device(client, shop, "phone")
    second = build_entry(shop, other, "reversal", 15000, reverses_entry_id=sale["id"], lines=lines)
    results = push(client, shop, other, [second])
    assert results[0]["status"] == "rejected"
    assert "already reversed" in results[0]["reason"]

    attention = client.get("/api/v1/attention", headers={"Authorization": f"Bearer {device['token']}"}).json()
    assert any(item["kind"] == "second_reversal" for item in attention)


def test_credit_sale_over_the_limit_raises_attention(client, shop, device, party):
    accounts = client.get("/api/v1/accounts", headers={"Authorization": f"Bearer {device['token']}"}).json()
    party_account = next(
        account["id"] for account in accounts if account["kind"] == "receivable" and account["party_id"] == party["id"]
    )

    payload = build_entry(
        shop,
        device,
        "sale_credit",
        600000,
        lines=default_lines("sale_credit", 600000, shop["accounts"], party_account),
    )
    results = push(client, shop, device, [payload])
    assert results[0]["status"] == "accepted"

    attention = client.get("/api/v1/attention", headers={"Authorization": f"Bearer {device['token']}"}).json()
    assert any(item["kind"] == "credit_limit_breach" for item in attention)


def test_day_close_reports_the_difference(client, shop, device):
    push(client, shop, device, [build_entry(shop, device, "sale_cash", 320000)])
    response = client.post(
        "/api/v1/day-close/check",
        json={"until_ms": 4102444800000, "counted_cash_minor": 315000},
        headers={"Authorization": f"Bearer {device['token']}"},
    )
    body = response.json()
    assert body["expected_cash_minor"] == 320000
    assert body["difference_minor"] == -5000
