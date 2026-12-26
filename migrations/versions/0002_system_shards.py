"""Shard the house and external accounts to relieve the hot-row bottleneck."""
from alembic import op

revision = "0002"
down_revision = "0001"

SQL = """
ALTER TABLE accounts ADD COLUMN shard smallint NOT NULL DEFAULT 0;
DROP INDEX one_system_account;
CREATE UNIQUE INDEX one_system_account_per_shard ON accounts (kind, currency, shard)
  WHERE kind <> 'wallet';
INSERT INTO accounts (kind, currency, shard)
  SELECT k, code, s FROM currencies,
    unnest(ARRAY['house','external']) AS k, generate_series(1, 15) AS s;
"""


def upgrade() -> None:
    op.execute(SQL)


def downgrade() -> None:
    raise NotImplementedError("Ledger migrations are forward-only")
