from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import API_PREFIX, APP_NAME, APP_TAGLINE, settings
from .db import get_session
from .ledger import account_balance, expected_cash, merchant_totals, ms_to_dt, party_balance
from .models import Account, AttentionItem, Device, DuplicateAck, Entry, Merchant, Party
from .reconcile import import_statement, statement_report
from .schemas import (
    AccountOut,
    AttentionOut,
    BalancesOut,
    DayCloseOut,
    DayCloseRequest,
    DeviceCreate,
    DeviceOut,
    EntryItem,
    MerchantCreate,
    MerchantOut,
    NoteParseIn,
    NoteParseOut,
    PartyCreate,
    PartyOut,
    PullResponse,
    PushRequest,
    PushResponse,
    ResolveIn,
    StatementIn,
    StatementOut,
)
from .sync import pull, push

app = FastAPI(title=APP_NAME, version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def auth(
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> tuple[Merchant, Device]:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="missing device token")
    token = authorization.split(" ", 1)[1].strip()
    device = session.scalar(select(Device).where(Device.token_hash == _hash_token(token)))
    if device is None:
        raise HTTPException(status_code=401, detail="unknown device token")
    merchant = session.get(Merchant, device.merchant_id)
    if merchant is None:
        raise HTTPException(status_code=401, detail="merchant not found")
    return merchant, device


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True, "app": APP_NAME}


@app.get(f"{API_PREFIX}/meta")
def meta() -> dict:
    return {"name": APP_NAME, "tagline": APP_TAGLINE, "version": "1.0.0"}


@app.post(f"{API_PREFIX}/merchants", response_model=MerchantOut)
def create_merchant(body: MerchantCreate, session: Session = Depends(get_session)) -> MerchantOut:
    merchant = Merchant(name=body.name)
    session.add(merchant)
    session.flush()
    accounts = [
        Account(merchant_id=merchant.id, kind="cash", name="Cash"),
        Account(merchant_id=merchant.id, kind="bank", name="Bank / UPI"),
        Account(merchant_id=merchant.id, kind="income", name="Sales"),
        Account(merchant_id=merchant.id, kind="expense", name="Expenses"),
    ]
    session.add_all(accounts)
    session.commit()
    return MerchantOut(
        merchant_id=merchant.id,
        name=merchant.name,
        currency=merchant.currency,
        accounts=[AccountOut.model_validate(a) for a in accounts],
    )


@app.post(f"{API_PREFIX}/merchants/{{merchant_id}}/devices", response_model=DeviceOut)
def register_device(
    merchant_id: uuid.UUID, body: DeviceCreate, session: Session = Depends(get_session)
) -> DeviceOut:
    merchant = session.get(Merchant, merchant_id)
    if merchant is None:
        raise HTTPException(status_code=404, detail="merchant not found")
    token = secrets.token_urlsafe(32)
    device = Device(
        merchant_id=merchant.id,
        name=body.name,
        public_key_pem=body.public_key_pem,
        token_hash=_hash_token(token),
    )
    session.add(device)
    session.commit()
    return DeviceOut(device_id=device.id, name=device.name, token=token)


@app.get(f"{API_PREFIX}/accounts", response_model=list[AccountOut])
def list_accounts(
    session: Session = Depends(get_session), ctx: tuple[Merchant, Device] = Depends(auth)
) -> list[AccountOut]:
    merchant, _ = ctx
    rows = session.scalars(select(Account).where(Account.merchant_id == merchant.id)).all()
    return [AccountOut.model_validate(row) for row in rows]


@app.post(f"{API_PREFIX}/parties", response_model=PartyOut)
def create_party(
    body: PartyCreate,
    session: Session = Depends(get_session),
    ctx: tuple[Merchant, Device] = Depends(auth),
) -> PartyOut:
    merchant, _ = ctx
    party = Party(
        merchant_id=merchant.id,
        name=body.name,
        phone=body.phone,
        credit_limit_minor=body.credit_limit_minor,
    )
    session.add(party)
    session.flush()
    session.add(Account(merchant_id=merchant.id, kind="receivable", name=party.name, party_id=party.id))
    session.commit()
    return PartyOut(
        id=party.id,
        name=party.name,
        phone=party.phone,
        credit_limit_minor=party.credit_limit_minor,
        balance_minor=party_balance(session, party.id),
    )


@app.get(f"{API_PREFIX}/parties", response_model=list[PartyOut])
def list_parties(
    session: Session = Depends(get_session), ctx: tuple[Merchant, Device] = Depends(auth)
) -> list[PartyOut]:
    merchant, _ = ctx
    rows = session.scalars(select(Party).where(Party.merchant_id == merchant.id).order_by(Party.name)).all()
    return [
        PartyOut(
            id=party.id,
            name=party.name,
            phone=party.phone,
            credit_limit_minor=party.credit_limit_minor,
            balance_minor=party_balance(session, party.id),
        )
        for party in rows
    ]


@app.post(f"{API_PREFIX}/sync/push", response_model=PushResponse)
def sync_push(
    body: PushRequest,
    session: Session = Depends(get_session),
    ctx: tuple[Merchant, Device] = Depends(auth),
) -> PushResponse:
    merchant, device = ctx
    items = [item.model_dump() for item in body.entries]
    results = push(session, merchant, device, items)
    return PushResponse.model_validate({"results": results})


@app.get(f"{API_PREFIX}/sync/pull", response_model=PullResponse)
def sync_pull(
    since: int = 0,
    limit: int | None = None,
    session: Session = Depends(get_session),
    ctx: tuple[Merchant, Device] = Depends(auth),
) -> PullResponse:
    merchant, _ = ctx
    payload = pull(session, merchant, since, limit or settings.pull_page_size)
    return PullResponse.model_validate(payload)


@app.get(f"{API_PREFIX}/ledger/balances", response_model=BalancesOut)
def balances(
    session: Session = Depends(get_session), ctx: tuple[Merchant, Device] = Depends(auth)
) -> BalancesOut:
    merchant, _ = ctx
    totals = merchant_totals(session, merchant.id)
    return BalancesOut(
        cash_minor=totals["cash"],
        bank_minor=totals["bank"],
        receivable_minor=totals["receivable"],
        income_minor=totals["income"],
        expense_minor=totals["expense"],
    )


@app.post(f"{API_PREFIX}/day-close/check", response_model=DayCloseOut)
def day_close(
    body: DayCloseRequest,
    session: Session = Depends(get_session),
    ctx: tuple[Merchant, Device] = Depends(auth),
) -> DayCloseOut:
    merchant, _ = ctx
    until = ms_to_dt(body.until_ms)
    expected = expected_cash(session, merchant.id, until)
    return DayCloseOut(
        expected_cash_minor=expected,
        counted_cash_minor=body.counted_cash_minor,
        difference_minor=body.counted_cash_minor - expected,
    )


@app.post(f"{API_PREFIX}/statements", response_model=StatementOut)
def upload_statement(
    body: StatementIn,
    session: Session = Depends(get_session),
    ctx: tuple[Merchant, Device] = Depends(auth),
) -> StatementOut:
    merchant, _ = ctx
    try:
        statement = import_statement(session, merchant, body.source, body.filename, body.csv_text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return StatementOut.model_validate(statement_report(session, merchant, statement))


@app.get(f"{API_PREFIX}/attention", response_model=list[AttentionOut])
def attention(
    session: Session = Depends(get_session), ctx: tuple[Merchant, Device] = Depends(auth)
) -> list[AttentionOut]:
    merchant, _ = ctx
    rows = session.scalars(
        select(AttentionItem)
        .where(AttentionItem.merchant_id == merchant.id, AttentionItem.status == "open")
        .order_by(AttentionItem.created_at)
    ).all()
    return [
        AttentionOut(
            id=row.id,
            kind=row.kind,
            entry_ids=row.entry_ids,
            note=row.note,
            status=row.status,
            created_at=row.created_at.isoformat(),
        )
        for row in rows
    ]


@app.post(f"{API_PREFIX}/attention/{{item_id}}/resolve", response_model=AttentionOut)
def resolve_attention(
    item_id: uuid.UUID,
    body: ResolveIn,
    session: Session = Depends(get_session),
    ctx: tuple[Merchant, Device] = Depends(auth),
) -> AttentionOut:
    merchant, _ = ctx
    item = session.get(AttentionItem, item_id)
    if item is None or item.merchant_id != merchant.id:
        raise HTTPException(status_code=404, detail="attention item not found")
    if body.resolution == "keep_both" and len(item.entry_ids) >= 2:
        a, b = sorted(item.entry_ids[:2])
        session.add(DuplicateAck(merchant_id=merchant.id, entry_a=uuid.UUID(a), entry_b=uuid.UUID(b)))
    item.status = "resolved"
    item.resolution = body.resolution
    item.resolution_note = body.note
    item.resolved_at = datetime.now(timezone.utc)
    session.commit()
    return AttentionOut(
        id=item.id,
        kind=item.kind,
        entry_ids=item.entry_ids,
        note=item.note,
        status=item.status,
        created_at=item.created_at.isoformat(),
    )


@app.post(f"{API_PREFIX}/notes/parse", response_model=NoteParseOut)
def parse_note(body: NoteParseIn, ctx: tuple[Merchant, Device] = Depends(auth)) -> NoteParseOut:
    from .nlp import parse_note as run

    result = run(body.text)
    return NoteParseOut.model_validate(result)


@app.get(f"{API_PREFIX}/entries")
def list_entries(
    limit: int = 50,
    session: Session = Depends(get_session),
    ctx: tuple[Merchant, Device] = Depends(auth),
) -> list[dict]:
    merchant, _ = ctx
    rows = session.scalars(
        select(Entry).where(Entry.merchant_id == merchant.id).order_by(Entry.server_seq.desc()).limit(limit)
    ).all()
    return [
        {
            "id": str(entry.id),
            "kind": entry.kind,
            "amount_minor": entry.amount_minor,
            "occurred_at": entry.occurred_at.isoformat(),
            "note": entry.note,
            "device_id": str(entry.device_id),
            "server_seq": entry.server_seq,
            "reverses_entry_id": None if entry.reverses_entry_id is None else str(entry.reverses_entry_id),
        }
        for entry in rows
    ]


@app.get(f"{API_PREFIX}/cash")
def cash(
    session: Session = Depends(get_session), ctx: tuple[Merchant, Device] = Depends(auth)
) -> dict:
    merchant, _ = ctx
    return {"cash_minor": account_balance(session, merchant.id, "cash")}
