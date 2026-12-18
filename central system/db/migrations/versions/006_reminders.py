"""Two conversation turns can independently request the same reminder time."""

from alembic import op

revision = "006"
down_revision = "005"


def upgrade():
    op.execute("""
        DROP INDEX pending_reminder;
        CREATE UNIQUE INDEX pending_reminder ON followups
            (incident_id,reason,due_at,expected_seq,task_id) NULLS NOT DISTINCT
            WHERE state='PENDING';
    """)
