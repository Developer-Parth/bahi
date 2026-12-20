from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from app.db import get_session
from app.main import app

DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    os.environ.get("DATABASE_URL", "postgresql+psycopg://postgres@/bahi?host=/tmp/pgdata-bahi"),
)

engine = create_engine(DATABASE_URL, future=True)
TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)

TABLES = (
    "duplicate_acks",
    "statement_lines",
    "statements",
    "attention_items",
    "party_edits",
    "entry_lines",
    "entries",
    "sync_cursors",
    "accounts",
    "parties",
    "devices",
    "merchants",
)


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> None:
    root = pathlib.Path(__file__).resolve().parents[1]
    env = dict(os.environ, DATABASE_URL=DATABASE_URL)
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=root,
        env=env,
        check=True,
        capture_output=True,
    )


@pytest.fixture(autouse=True)
def clean_database() -> None:
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY CASCADE"))


@pytest.fixture()
def session():
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(session):
    def override():
        yield session

    app.dependency_overrides[get_session] = override
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def shop(client):
    response = client.post("/api/v1/merchants", json={"name": "Test Shop"})
    assert response.status_code == 200, response.text
    body = response.json()
    accounts = {account["kind"]: account for account in body["accounts"]}
    return {"merchant_id": body["merchant_id"], "accounts": accounts}


@pytest.fixture()
def device(client, shop):
    from factories import register_device

    registered = register_device(client, shop, "counter")
    shop["device"] = registered
    return registered


@pytest.fixture()
def party(client, shop, device):
    response = client.post(
        "/api/v1/parties",
        json={"name": "Ramesh", "phone": "9990001111", "credit_limit_minor": 500000},
        headers=auth_header(shop),
    )
    assert response.status_code == 200, response.text
    return response.json()


def auth_header(shop, device=None):
    device = device or shop["device"]
    return {"Authorization": f"Bearer {device['token']}"}
