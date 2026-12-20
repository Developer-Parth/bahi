from __future__ import annotations

from factories import build_entry, push


def header(device):
    return {"Authorization": f"Bearer {device['token']}"}


def test_statement_matches_entries_and_reports_both_sides(client, shop, device):
    first = build_entry(shop, device, "sale_upi", 45000, note="upi ref 88121")
    second = build_entry(shop, device, "sale_upi", 120000, note="upi ref 88144")
    push(client, shop, device, [first, second])

    day = first["occurred_at_ms"]
    import datetime

    date = datetime.datetime.fromtimestamp(day / 1000, tz=datetime.timezone.utc).date().isoformat()
    csv_text = (
        "date,amount,ref,narration\n"
        f"{date},450.00,88121,upi received\n"
        f"{date},1200.00,88144,upi received\n"
        f"{date},999.00,90001,upi received\n"
    )
    response = client.post(
        "/api/v1/statements",
        json={"source": "upi", "filename": "statement.csv", "csv_text": csv_text},
        headers=header(device),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["matched"]) == 2
    assert len(body["unmatched_statement"]) == 1
    assert body["unmatched_statement"][0]["amount_minor"] == 99900


def test_a_statement_line_is_never_used_twice(client, shop, device):
    entry = build_entry(shop, device, "sale_upi", 60000, note="ref 5511")
    push(client, shop, device, [entry])
    import datetime

    date = datetime.datetime.fromtimestamp(entry["occurred_at_ms"] / 1000, tz=datetime.timezone.utc).date().isoformat()
    csv_text = "date,amount,ref\n" + "\n".join([f"{date},600.00,5511"] * 3)
    body = client.post(
        "/api/v1/statements",
        json={"source": "upi", "filename": "statement.csv", "csv_text": csv_text},
        headers=header(device),
    ).json()
    assert len(body["matched"]) == 1
    assert len(body["unmatched_statement"]) == 2
    assert len({line["matched_entry_id"] for line in body["matched"]}) == 1


def test_unknown_columns_are_refused(client, shop, device):
    response = client.post(
        "/api/v1/statements",
        json={"source": "upi", "filename": "bad.csv", "csv_text": "when,howmuch\n1,2\n"},
        headers=header(device),
    )
    assert response.status_code == 400
