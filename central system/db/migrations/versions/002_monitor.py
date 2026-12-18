"""Keep upstream cursors separate from per-farm assessment work."""

from alembic import op

revision = "002"
down_revision = "001"


def upgrade():
    op.execute("""
ALTER TABLE weather_locations ADD COLUMN failures int NOT NULL DEFAULT 0,
 ADD COLUMN last_error text, ADD COLUMN last_success timestamptz,
 ADD COLUMN last_change timestamptz, ADD COLUMN forecast_id uuid REFERENCES weather_forecasts;
ALTER TABLE weather_forecasts ADD COLUMN content_hash text;
ALTER TABLE farms ADD COLUMN review_at timestamptz DEFAULT '-infinity',
 ADD COLUMN current_assessment uuid REFERENCES risk_assessments,
 ADD COLUMN current_forecast uuid REFERENCES weather_forecasts;
CREATE INDEX pending_farms ON farms(review_at) WHERE monitoring;
CREATE TABLE regional_snapshots(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 location_id uuid REFERENCES weather_locations,forecast_id uuid REFERENCES weather_forecasts,
 evaluated_at timestamptz NOT NULL,next_review timestamptz NOT NULL,data jsonb NOT NULL);
CREATE INDEX region_history ON regional_snapshots(location_id,evaluated_at DESC);
CREATE TABLE bulletins(location_id uuid REFERENCES weather_locations,issuer text,reference text,
 issued_at timestamptz,valid_until timestamptz,document jsonb NOT NULL,
 PRIMARY KEY(location_id,issuer,reference,issued_at));
CREATE TABLE followups(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),incident_id uuid REFERENCES incidents,
 due_at timestamptz NOT NULL,reason text NOT NULL,expected_seq bigint,task_id uuid,
 state text NOT NULL DEFAULT 'PENDING');
CREATE INDEX pending_followups ON followups(due_at) WHERE state='PENDING';
""")
