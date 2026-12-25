import logging

import httpx
from celery import Celery, signals
from sqlalchemy import create_engine

from ledger.logging_config import configure_logging
from ledger.workers.outbox import handle
from ledger.workers.settings import WorkerSettings

settings = WorkerSettings()
log = logging.getLogger("ledger.worker")

celery = Celery("ledger", broker=settings.redis_url)
celery.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_ignore_result=True,
    task_publish_retry=False,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"socket_timeout": 5, "socket_connect_timeout": 2},
)


@signals.setup_logging.connect
def _configure_logging(**_):
    configure_logging()


# Connects lazily, so each forked worker opens its own connections.
engine = create_engine(settings.sync_database_url, pool_size=2, pool_pre_ping=True)


def settle(event_id: str, payload: dict) -> None:
    """The event id is the provider's idempotency key: we may call twice."""
    httpx.post(
        f"{settings.provider_url}/settle",
        json=payload,
        headers={"Idempotency-Key": event_id},
        timeout=3,
    ).raise_for_status()


@celery.task(name="ledger.settle")
def settle_event(event_id: str) -> None:
    result = handle(engine, event_id, settle, settings.max_attempts, settings.backoff_base)
    log.info("event handled", extra={"event_id": event_id, "result": result})
