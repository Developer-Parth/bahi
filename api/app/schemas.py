from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field


class MerchantCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class AccountOut(BaseModel):
    id: uuid.UUID
    kind: str
    name: str
    party_id: uuid.UUID | None = None

    model_config = {"from_attributes": True}


class MerchantOut(BaseModel):
    merchant_id: uuid.UUID
    name: str
    currency: str
    accounts: list[AccountOut]


class DeviceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    public_key_pem: str


class DeviceOut(BaseModel):
    device_id: uuid.UUID
    name: str
    token: str


class PartyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    phone: str | None = None
    credit_limit_minor: int = 0


class PartyOut(BaseModel):
    id: uuid.UUID
    name: str
    phone: str | None
    credit_limit_minor: int
    balance_minor: int


class EntryItem(BaseModel):
    payload: dict[str, Any]
    signature: str


class PushRequest(BaseModel):
    entries: list[EntryItem]


class PushResult(BaseModel):
    id: str
    status: Literal["accepted", "duplicate", "rejected"]
    reason: str | None = None
    server_seq: int | None = None


class PushResponse(BaseModel):
    results: list[PushResult]


class PullResponse(BaseModel):
    entries: list[dict[str, Any]]
    attention: list[dict[str, Any]]
    next_since: int


class BalancesOut(BaseModel):
    cash_minor: int
    bank_minor: int
    receivable_minor: int
    income_minor: int
    expense_minor: int


class DayCloseRequest(BaseModel):
    until_ms: int
    counted_cash_minor: int


class DayCloseOut(BaseModel):
    expected_cash_minor: int
    counted_cash_minor: int
    difference_minor: int


class StatementIn(BaseModel):
    source: str = "upi"
    filename: str = "statement.csv"
    csv_text: str


class StatementLineOut(BaseModel):
    value_date: str
    amount_minor: int
    ref: str | None
    matched_entry_id: uuid.UUID | None
    match_kind: str | None


class StatementOut(BaseModel):
    statement_id: uuid.UUID
    matched: list[StatementLineOut]
    unmatched_statement: list[StatementLineOut]
    unmatched_entries: list[dict[str, Any]]


class AttentionOut(BaseModel):
    id: uuid.UUID
    kind: str
    entry_ids: list[str]
    note: str
    status: str
    created_at: str


class ResolveIn(BaseModel):
    resolution: Literal["keep_both", "duplicate", "dismissed", "not_a_breach"]
    note: str | None = None


class NoteParseIn(BaseModel):
    text: str


class NoteParseOut(BaseModel):
    kind: str
    category: str
    amount_minor: int | None
    confidence: float
    alternatives: list[dict[str, Any]]
