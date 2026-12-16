"""Outbox state machine. All delivery state lives in Postgres, not Redis."""
import random
from typing import Callable

from sqlalchemy import Engine, text

DEAD = (
    "EXISTS (SELECT 1 FROM dead_letters d "
    "WHERE d.event_id = o.id AND d.replayed_at IS NULL)"
)
DONE = "EXISTS (SELECT 1 FROM processed_events p WHERE p.event_id = o.id)"


def relay_once(engine: Engine, publish: Callable[[str], None], limit: int = 100) -> int:
    """Publish due events. SKIP LOCKED lets several relays run safely."""
    sent = 0
    with engine.begin() as conn:
        ids = conn.execute(
            text(
                "SELECT id FROM outbox_events WHERE published_at IS NULL "
                "AND next_attempt_at <= now() ORDER BY next_attempt_at "
                "LIMIT :n FOR UPDATE SKIP LOCKED"
            ),
            {"n": limit},
        ).scalars().all()
        for event_id in ids:
            try:
                publish(str(event_id))
            except Exception:
                break  # broker down: the rest stay pending
            conn.execute(
                text("UPDATE outbox_events SET published_at = now() WHERE id = :i"),
                {"i": event_id},
            )
            sent += 1
    return sent


def sweep(engine: Engine, older_than: int) -> int:
    """Re-queue events that were published but never finished (lost messages)."""
    with engine.begin() as conn:
        return conn.execute(
            text(
                "UPDATE outbox_events SET published_at = NULL WHERE id IN ("
                "SELECT o.id FROM outbox_events o "
                "WHERE o.published_at < now() - make_interval(secs => :s) "
                f"AND NOT {DONE} AND NOT {DEAD} FOR UPDATE SKIP LOCKED)"
            ),
            {"s": older_than},
        ).rowcount


def handle(
    engine: Engine,
    event_id: str,
    settle: Callable[[str, dict], None],
    max_attempts: int,
    backoff_base: float,
) -> str:
    """Process one delivery. Safe to call any number of times."""
    with engine.begin() as conn:
        # Deliberately blocking, NOT SKIP LOCKED: the message can arrive before
        # the relay commits, and skipping would drop it.
        event = conn.execute(
            text(
                "SELECT id, aggregate_id, payload, attempts, published_at "
                "FROM outbox_events WHERE id = :i FOR NO KEY UPDATE"
            ),
            {"i": event_id},
        ).first()
        if event is None:
            return "missing"
        flags = conn.execute(
            text(f"SELECT {DONE} AS done, {DEAD} AS dead FROM outbox_events o WHERE o.id = :i"),
            {"i": event_id},
        ).one()
        if flags.done:
            return "duplicate"
        if flags.dead or event.published_at is None:
            return "stale"

        try:
            settle(str(event.id), event.payload)
        except Exception as exc:
            attempts = event.attempts + 1
            if attempts >= max_attempts:
                conn.execute(
                    text("UPDATE outbox_events SET attempts = :a WHERE id = :i"),
                    {"a": attempts, "i": event_id},
                )
                conn.execute(
                    text(
                        "INSERT INTO dead_letters (event_id, error, attempts) "
                        "VALUES (:i, :e, :a)"
                    ),
                    {"i": event_id, "e": repr(exc)[:500], "a": attempts},
                )
                return "dead"
            delay = backoff_base**attempts * random.uniform(1.0, 1.2)
            conn.execute(
                text(
                    "UPDATE outbox_events SET attempts = :a, published_at = NULL, "
                    "next_attempt_at = now() + make_interval(secs => :d) WHERE id = :i"
                ),
                {"a": attempts, "d": delay, "i": event_id},
            )
            return "retry"

        conn.execute(
            text("INSERT INTO processed_events (consumer, event_id) VALUES ('settlement', :i)"),
            {"i": event_id},
        )
        conn.execute(
            text("UPDATE transfers SET status = 'settled' WHERE id = :t"),
            {"t": event.aggregate_id},
        )
    return "settled"
