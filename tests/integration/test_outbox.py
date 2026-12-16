import uuid

from sqlalchemy import create_engine, text

from ledger.workers.outbox import handle, relay_once, sweep
from ledger.workers.settings import WorkerSettings

engine = create_engine(WorkerSettings().sync_database_url)


def new_event(published: bool = True) -> str:
    with engine.begin() as conn:
        return str(conn.execute(
            text(
                "INSERT INTO outbox_events (aggregate_id, type, payload, published_at) "
                "VALUES (:a, 'test', '{}', CASE WHEN :p THEN now() END) RETURNING id"
            ),
            {"a": uuid.uuid4(), "p": published},
        ).scalar_one())


def column(event_id: str, name: str):
    with engine.connect() as conn:
        return conn.execute(
            text(f"SELECT {name} FROM outbox_events WHERE id = :i"), {"i": event_id}
        ).scalar_one()


def ok(event_id, payload):
    pass


def boom(event_id, payload):
    raise RuntimeError("provider down")


def test_duplicate_delivery_settles_once():
    event, calls = new_event(), []
    settle = lambda i, p: calls.append(i)
    assert handle(engine, event, settle, 5, 2) == "settled"
    assert handle(engine, event, settle, 5, 2) == "duplicate"
    assert calls == [event]


def test_failures_back_off_then_dead_letter():
    event = new_event()
    assert handle(engine, event, boom, 2, 2) == "retry"
    assert column(event, "published_at") is None
    assert handle(engine, event, boom, 2, 2) == "stale"
    with engine.begin() as conn:  # stand in for the relay
        conn.execute(text("UPDATE outbox_events SET published_at = now() WHERE id = :i"),
                     {"i": event})
    assert handle(engine, event, boom, 2, 2) == "dead"
    assert handle(engine, event, ok, 2, 2) == "stale"


def test_broker_outage_keeps_event_pending():
    event = new_event(published=False)

    def down(_):
        raise ConnectionError

    assert relay_once(engine, down, limit=100_000) == 0
    assert column(event, "published_at") is None
    sent = []
    relay_once(engine, sent.append, limit=100_000)
    assert event in sent


def test_sweeper_requeues_lost_message():
    event = new_event()
    with engine.begin() as conn:
        conn.execute(text(
            "UPDATE outbox_events SET published_at = now() - interval '1 hour' WHERE id = :i"
        ), {"i": event})
    sweep(engine, 60)
    assert column(event, "published_at") is None
