from alembic import context

from app.workspace.database import config, engine
from app.workspace.models import Base

url = config().database_url
if not url:
    raise RuntimeError("Set DATABASE_URL before running migrations.")
if context.is_offline_mode():
    context.configure(url=url, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with engine(url).connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
