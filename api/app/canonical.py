from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def canonical_bytes(payload: dict[str, Any]) -> bytes:
    return canonical_json(payload).encode("utf-8")


def payload_hash(payload: dict[str, Any]) -> bytes:
    return hashlib.sha256(canonical_bytes(payload)).digest()


ENTRY_FIELDS = (
    "id",
    "merchant_id",
    "device_id",
    "device_seq",
    "kind",
    "amount_minor",
    "currency",
    "occurred_at_ms",
    "recorded_at_ms",
    "note",
    "reverses_entry_id",
    "lines",
)


def entry_payload(raw: dict[str, Any]) -> dict[str, Any]:
    missing = [f for f in ENTRY_FIELDS if f not in raw]
    if missing:
        raise ValueError(f"missing fields: {','.join(missing)}")
    lines = sorted(
        (
            {
                "account_id": str(line["account_id"]),
                "direction": str(line["direction"]),
                "amount_minor": int(line["amount_minor"]),
            }
            for line in raw["lines"]
        ),
        key=lambda line: (line["account_id"], line["direction"], line["amount_minor"]),
    )
    return {
        "id": str(raw["id"]),
        "merchant_id": str(raw["merchant_id"]),
        "device_id": str(raw["device_id"]),
        "device_seq": int(raw["device_seq"]),
        "kind": str(raw["kind"]),
        "amount_minor": int(raw["amount_minor"]),
        "currency": str(raw["currency"]),
        "occurred_at_ms": int(raw["occurred_at_ms"]),
        "recorded_at_ms": int(raw["recorded_at_ms"]),
        "note": str(raw["note"] or ""),
        "reverses_entry_id": None if raw["reverses_entry_id"] in (None, "") else str(raw["reverses_entry_id"]),
        "lines": lines,
    }
