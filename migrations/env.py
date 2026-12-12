"""Alembic env (async template, trimmed). Runs migrations over asyncpg."""

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import settings
from migrations.models import metadata

fileConfig(context.config.config_file_name)


def run(connection):
    # target_metadata lets `alembic revision --autogenerate` diff models.py against the DB.
    context.configure(connection=connection, target_metadata=metadata)
    with context.begin_transaction():
        context.run_migrations()


async def main():
    # Same DATABASE_URL as the app, with SQLAlchemy's asyncpg driver prefix.
    url = settings.database_url.replace("postgresql://", "postgresql+asyncpg://", 1)
    engine = create_async_engine(url, poolclass=pool.NullPool)
    async with engine.connect() as connection:
        await connection.run_sync(run)
    await engine.dispose()


asyncio.run(main())
