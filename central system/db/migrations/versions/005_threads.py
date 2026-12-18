from alembic import op

revision = "005"
down_revision = "004"


def upgrade():
    op.execute("""
ALTER TABLE conversations ADD COLUMN farm_id uuid REFERENCES farms;
CREATE UNIQUE INDEX farm_thread ON conversations(farm_id) WHERE incident_id IS NULL;
CREATE UNIQUE INDEX pending_reminder ON followups(incident_id,reason,due_at) WHERE state='PENDING';
""")
