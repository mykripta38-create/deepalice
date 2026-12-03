from alembic import context
from sqlalchemy import create_engine, pool

config = context.config

if context.is_offline_mode():
    raise RuntimeError("Offline-режим не поддерживается")

engine = create_engine(config.get_main_option("sqlalchemy.url"), poolclass=pool.NullPool)
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=None)
    with context.begin_transaction():
        context.run_migrations()
