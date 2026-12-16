"""The database must refuse bad data even if application code is wrong."""
import os

import psycopg
import pytest

URL = os.environ["DATABASE_URL"].replace("+asyncpg", "")


@pytest.fixture
def db():
    conn = psycopg.connect(URL)
    yield conn
    conn.rollback()
    conn.close()


def make_transfer(db):
    client = db.execute(
        "INSERT INTO api_clients (name, key_hash) "
        "VALUES ('t', gen_random_uuid()::text) RETURNING id"
    ).fetchone()[0]
    wallet = db.execute(
        "INSERT INTO accounts (client_id, kind, currency) "
        "VALUES (%s, 'wallet', 'USD') RETURNING id", (client,)
    ).fetchone()[0]
    external = db.execute(
        "SELECT id FROM accounts WHERE kind='external' AND currency='USD'"
    ).fetchone()[0]
    transfer = db.execute(
        "INSERT INTO transfers (client_id, type, source_account_id, "
        "dest_account_id, source_amount, dest_amount) "
        "VALUES (%s, 'deposit', %s, %s, 100, 100) RETURNING id",
        (client, external, wallet),
    ).fetchone()[0]
    return transfer, wallet, external


def entry(db, transfer, account, direction, amount, currency="USD"):
    db.execute(
        "INSERT INTO ledger_entries "
        "(transfer_id, account_id, currency, direction, amount) "
        "VALUES (%s, %s, %s, %s, %s)",
        (transfer, account, currency, direction, amount),
    )


def test_balanced_entries_pass(db):
    t, wallet, external = make_transfer(db)
    entry(db, t, external, "debit", 100)
    entry(db, t, wallet, "credit", 100)
    db.execute("SET CONSTRAINTS ALL IMMEDIATE")


def test_unbalanced_entries_fail(db):
    t, wallet, external = make_transfer(db)
    entry(db, t, external, "debit", 100)
    entry(db, t, wallet, "credit", 99)
    with pytest.raises(psycopg.errors.RaiseException):
        db.execute("SET CONSTRAINTS ALL IMMEDIATE")


def test_wrong_currency_fails(db):
    t, wallet, _ = make_transfer(db)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        entry(db, t, wallet, "credit", 100, "EUR")


def test_wallet_cannot_go_negative(db):
    _, wallet, _ = make_transfer(db)
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("UPDATE accounts SET balance = -1 WHERE id = %s", (wallet,))


def test_app_role_cannot_edit_ledger(db):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        db.execute("DELETE FROM ledger_entries")
