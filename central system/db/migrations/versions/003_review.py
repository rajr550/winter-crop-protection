"""Wake local evaluations on farm inputs without forcing another network fetch."""

from alembic import op

revision = "003"
down_revision = "002"


def upgrade():
    op.execute("""
ALTER TABLE farms ALTER COLUMN review_at SET DEFAULT 'epoch';
UPDATE farms SET review_at='epoch' WHERE review_at='-infinity';
CREATE FUNCTION queue_crop_review() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE farms SET review_at='epoch' WHERE id IN
      (SELECT farm_id FROM plots WHERE id IN (NEW.plot_id,OLD.plot_id));
    RETURN NULL;
END $$;
CREATE TRIGGER changed_crop AFTER INSERT OR UPDATE OR DELETE ON crop_cycles
    FOR EACH ROW EXECUTE FUNCTION queue_crop_review();
CREATE FUNCTION queue_farm_review() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.review_at='epoch';
    RETURN NEW;
END $$;
CREATE TRIGGER changed_farm BEFORE UPDATE OF monitoring,location_id,location ON farms
    FOR EACH ROW EXECUTE FUNCTION queue_farm_review();
""")
