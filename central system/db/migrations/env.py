from alembic import context

# The runner supplies the connection so tests never inherit a production URL.
connection = context.config.attributes["connection"]
context.configure(connection=connection)
with context.begin_transaction():
    context.run_migrations()
