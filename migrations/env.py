import os
from alembic import context
from backend.database import Base, make_engine

def run():
    engine=make_engine(os.environ['DATABASE_URL'])
    with engine.connect() as connection:
        context.configure(connection=connection,target_metadata=Base.metadata)
        with context.begin_transaction(): context.run_migrations()
    engine.dispose()

run()
