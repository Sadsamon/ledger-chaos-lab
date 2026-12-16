import logging
import time

from ledger.workers.celery_app import celery, engine, settings
from ledger.workers.outbox import relay_once, sweep

log = logging.getLogger("ledger.relay")


def publish(event_id: str) -> None:
    celery.send_task("ledger.settle", args=[event_id])


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    while True:
        sent = 0
        try:
            swept = sweep(engine, settings.sweep_after_seconds)
            if swept:
                log.warning("requeued=%s", swept)
            sent = relay_once(engine, publish)
        except Exception:
            log.exception("relay cycle failed")
        if sent == 0:
            time.sleep(1)


if __name__ == "__main__":
    main()
