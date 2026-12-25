from prometheus_client import Counter, Gauge

OUTBOX_PENDING = Gauge("ledger_outbox_pending", "Events waiting to be published")
OUTBOX_OLDEST = Gauge(
    "ledger_outbox_oldest_pending_seconds", "Age of the oldest waiting event"
)
DEAD_LETTERS = Gauge("ledger_dead_letters_active", "Dead letters not yet replayed")
RELAY_PUBLISHED = Counter("ledger_relay_published_total", "Events published to the broker")
RELAY_SWEPT = Counter("ledger_relay_swept_total", "Lost events re-queued by the sweeper")
