"""Core schema: multi-currency double-entry ledger, FX, outbox, audit.

Sign convention: credit raises an account balance, debit lowers it.
"""
from alembic import op

revision = "0001"
down_revision = None

SCHEMA = """
CREATE TABLE currencies (
  code     text PRIMARY KEY CHECK (code ~ '^[A-Z]{3}$'),
  exponent smallint NOT NULL CHECK (exponent BETWEEN 0 AND 4)
);

CREATE TABLE api_clients (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name       text NOT NULL,
  key_hash   text NOT NULL UNIQUE,
  role       text NOT NULL DEFAULT 'client' CHECK (role IN ('client','admin')),
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE accounts (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id  uuid REFERENCES api_clients,
  kind       text NOT NULL CHECK (kind IN ('wallet','house','external')),
  currency   text NOT NULL REFERENCES currencies,
  balance    bigint NOT NULL DEFAULT 0,
  version    bigint NOT NULL DEFAULT 0,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (id, currency),
  CONSTRAINT wallet_not_negative CHECK (kind <> 'wallet' OR balance >= 0),
  CONSTRAINT wallet_has_owner CHECK ((kind = 'wallet') = (client_id IS NOT NULL))
);
CREATE UNIQUE INDEX one_system_account ON accounts (kind, currency)
  WHERE kind <> 'wallet';

CREATE TABLE fx_rates (
  id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  base  text NOT NULL REFERENCES currencies,
  quote text NOT NULL REFERENCES currencies,
  rate  numeric(20,10) NOT NULL CHECK (rate > 0),
  as_of timestamptz NOT NULL DEFAULT now(),
  CHECK (base <> quote)
);
CREATE INDEX fx_rates_latest ON fx_rates (base, quote, as_of DESC);

CREATE TABLE fx_quotes (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id     uuid NOT NULL REFERENCES api_clients,
  base          text NOT NULL REFERENCES currencies,
  quote         text NOT NULL REFERENCES currencies,
  rate          numeric(20,10) NOT NULL CHECK (rate > 0),
  source_amount bigint NOT NULL CHECK (source_amount > 0),
  dest_amount   bigint NOT NULL CHECK (dest_amount > 0),
  expires_at    timestamptz NOT NULL,
  used_at       timestamptz,
  created_at    timestamptz NOT NULL DEFAULT now(),
  CHECK (base <> quote)
);

CREATE TABLE transfers (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  client_id         uuid NOT NULL REFERENCES api_clients,
  type              text NOT NULL CHECK (type IN ('deposit','transfer','fx')),
  status            text NOT NULL DEFAULT 'posted'
                    CHECK (status IN ('posted','settled','failed')),
  source_account_id uuid NOT NULL REFERENCES accounts,
  dest_account_id   uuid NOT NULL REFERENCES accounts,
  source_amount     bigint NOT NULL CHECK (source_amount > 0),
  dest_amount       bigint NOT NULL CHECK (dest_amount > 0),
  quote_id          uuid UNIQUE REFERENCES fx_quotes,
  created_at        timestamptz NOT NULL DEFAULT now(),
  CHECK (source_account_id <> dest_account_id),
  CHECK ((type = 'fx') = (quote_id IS NOT NULL))
);

CREATE TABLE ledger_entries (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  transfer_id uuid NOT NULL REFERENCES transfers,
  account_id  uuid NOT NULL,
  currency    text NOT NULL,
  direction   text NOT NULL CHECK (direction IN ('debit','credit')),
  amount      bigint NOT NULL CHECK (amount > 0),
  created_at  timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (account_id, currency) REFERENCES accounts (id, currency)
);
CREATE INDEX ledger_by_transfer ON ledger_entries (transfer_id);
CREATE INDEX ledger_by_account ON ledger_entries (account_id, id);

CREATE TABLE idempotency_keys (
  client_id     uuid NOT NULL REFERENCES api_clients,
  key           text NOT NULL CHECK (length(key) BETWEEN 8 AND 128),
  request_hash  text NOT NULL,
  response_code int,
  response_body jsonb,
  created_at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (client_id, key)
);

CREATE TABLE outbox_events (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  aggregate_id    uuid NOT NULL,
  type            text NOT NULL,
  payload         jsonb NOT NULL,
  created_at      timestamptz NOT NULL DEFAULT now(),
  published_at    timestamptz,
  attempts        int NOT NULL DEFAULT 0,
  next_attempt_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX outbox_pending ON outbox_events (next_attempt_at)
  WHERE published_at IS NULL;

CREATE TABLE processed_events (
  consumer     text NOT NULL,
  event_id     uuid NOT NULL REFERENCES outbox_events,
  processed_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (consumer, event_id)
);

CREATE TABLE dead_letters (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  event_id    uuid NOT NULL REFERENCES outbox_events,
  error       text NOT NULL,
  attempts    int NOT NULL,
  created_at  timestamptz NOT NULL DEFAULT now(),
  replayed_at timestamptz
);

CREATE TABLE audit_log (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  actor      text NOT NULL,
  action     text NOT NULL,
  target     text NOT NULL,
  request_id text,
  metadata   jsonb NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE FUNCTION forbid_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END $$;
CREATE TRIGGER ledger_immutable BEFORE UPDATE OR DELETE OR TRUNCATE
  ON ledger_entries FOR EACH STATEMENT EXECUTE FUNCTION forbid_change();
CREATE TRIGGER audit_immutable BEFORE UPDATE OR DELETE OR TRUNCATE
  ON audit_log FOR EACH STATEMENT EXECUTE FUNCTION forbid_change();

-- Checked at COMMIT: each currency in a transfer must net to zero.
CREATE FUNCTION check_balanced() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM ledger_entries WHERE transfer_id = NEW.transfer_id
    GROUP BY currency
    HAVING sum(CASE direction WHEN 'credit' THEN amount ELSE -amount END) <> 0
  ) THEN
    RAISE EXCEPTION 'unbalanced transfer %', NEW.transfer_id;
  END IF;
  RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER ledger_balanced AFTER INSERT ON ledger_entries
  DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION check_balanced();

INSERT INTO currencies VALUES ('USD',2), ('EUR',2), ('JPY',0);
INSERT INTO accounts (kind, currency)
  SELECT k, code FROM currencies, unnest(ARRAY['house','external']) AS k;

GRANT USAGE ON SCHEMA public TO ledger_app;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO ledger_app;
GRANT INSERT ON api_clients, accounts, fx_rates, fx_quotes, transfers,
  ledger_entries, idempotency_keys, outbox_events, processed_events,
  dead_letters, audit_log TO ledger_app;
GRANT UPDATE ON accounts, fx_quotes, transfers, idempotency_keys,
  outbox_events, dead_letters TO ledger_app;
"""


def upgrade() -> None:
    op.execute(SCHEMA)


def downgrade() -> None:
    raise NotImplementedError("Ledger migrations are forward-only")
