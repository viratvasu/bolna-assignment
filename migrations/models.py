"""Table definitions: the source of truth for the schema.

Used only by Alembic, to autogenerate migrations. The app never imports this;
it reads and writes with raw SQL through asyncpg.

Change a table here, then: alembic revision --autogenerate --rev-id 000N -m "..."
"""

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Identity,
    Integer,
    MetaData,
    PrimaryKeyConstraint,
    SmallInteger,
    Table,
    Text,
    Uuid,
    func,
    text,
)

metadata = MetaData()

tenant = Table(
    "tenant",
    metadata,
    Column("id", Integer, Identity(always=True), primary_key=True),
    Column("name", Text, nullable=False),
    Column("api_key_hash", Text, nullable=False, unique=True),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

# Column order is widest first (8, 8, 16, 4, 2 bytes) so rows have no padding.
# No foreign key on tenant_id and no indexes besides the primary key (see README).
usage_event = Table(
    "usage_event",
    metadata,
    Column("ts", DateTime(timezone=True), nullable=False),
    Column("quantity", BigInteger, nullable=False, server_default=text("1")),
    Column("event_id", Uuid, nullable=False),
    Column("tenant_id", Integer, nullable=False),
    Column("event_type", SmallInteger, nullable=False),
    PrimaryKeyConstraint("tenant_id", "ts", "event_id"),
)
