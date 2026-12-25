import logging
import time

from prometheus_client import start_http_server
from sqlalchemy import text

from ledger.logging_config import configure_logging
from ledger.workers import metrics
from ledger.workers.celery_app import celery, engine, settings
from ledger.workers.outbox import relay_once, sweep

log = logging.getLogger("ledger.relay")


def publish(event_id: str) -> None:
    celery.send_task("ledger.settle", args=[event_id])


def refresh_gauges() -> None:
    """Cheap queries only: partial index and a small table. The observer must not
    become the load. (Published-but-unfinished events are deliberately not counted.)"""
    with engine.connect() as conn:
        pending, oldest = conn.execute(text(
            "SELECT count(*), COALESCE(extract(epoch FROM now() - min(created_at)), 0) "
            "FROM outbox_events WHERE published_at IS NULL"
        )).one()
        dead = conn.execute(text(
            "SELECT count(*) FROM dead_letters WHERE replayed_at IS NULL"
        )).scalar_one()
    metrics.OUTBOX_PENDING.set(pending)
    metrics.OUTBOX_OLDEST.set(float(oldest))
    metrics.DEAD_LETTERS.set(dead)


def main() -> None:
    configure_logging()
    start_http_server(9100)
    last_refresh = 0.0
    while True:
        sent = 0
        try:
            swept = sweep(engine, settings.sweep_after_seconds)
            if swept:
                metrics.RELAY_SWEPT.inc(swept)
                log.warning("requeued lost events", extra={"result": swept})
            sent = relay_once(engine, publish)
            metrics.RELAY_PUBLISHED.inc(sent)
            if time.time() - last_refresh > 5:
                refresh_gauges()
                last_refresh = time.time()
        except Exception:
            log.exception("relay cycle failed")
        if sent == 0:
            time.sleep(1)


if __name__ == "__main__":
    main()
