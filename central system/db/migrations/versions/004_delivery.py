"""Durable attempts, exact approvals and once-only task consumption."""

from alembic import op

revision = "004"
down_revision = "003"


def upgrade():
    op.execute("""
ALTER TABLE outbox_events ADD COLUMN lease_token uuid, ADD COLUMN last_error text,
 ADD COLUMN created_at timestamptz NOT NULL DEFAULT now(), ADD COLUMN finished_at timestamptz;
CREATE INDEX delivery_due ON outbox_events(destination,available_at) WHERE state='PENDING';
CREATE TABLE delivery_attempts(delivery_id uuid REFERENCES outbox_events,attempt int,
 started_at timestamptz DEFAULT now(),ended_at timestamptz,outcome text,PRIMARY KEY(delivery_id,attempt));
CREATE TABLE confirmations(id uuid PRIMARY KEY,farmer_id uuid NOT NULL REFERENCES farmers,
 incident_id uuid NOT NULL REFERENCES incidents,conversation_id uuid NOT NULL REFERENCES conversations,
 resource_version int NOT NULL,change jsonb NOT NULL,expires_at timestamptz NOT NULL,
 accepted boolean,consumed_at timestamptz);
CREATE TABLE consumption(incident_id uuid REFERENCES incidents,task_id uuid,amounts jsonb NOT NULL,
 actor uuid REFERENCES farmers,plan_version int,PRIMARY KEY(incident_id,task_id));
CREATE UNIQUE INDEX active_revision ON protection_plans(incident_id) WHERE status='ACTIVE';
CREATE TABLE worker_receipts(consumer text,event_id uuid,completed_at timestamptz DEFAULT now(),
 PRIMARY KEY(consumer,event_id));
CREATE UNIQUE INDEX single_callback ON receipts(digest) WHERE caller='callback-message';
""")
