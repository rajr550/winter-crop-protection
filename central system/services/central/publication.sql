-- Installation is explicit, on an isolated cluster shared with rag_eval only.
CREATE TABLE pilot_power(farm_id uuid REFERENCES farms, starts timestamptz, ends timestamptz,
 PRIMARY KEY(farm_id,starts), CHECK(ends>starts));
CREATE TABLE pilot_publications(incident_id uuid REFERENCES incidents, version int,
 decision uuid REFERENCES rag_eval.decisions, event_id uuid, PRIMARY KEY(incident_id,version),
 UNIQUE(decision), UNIQUE(event_id));
CREATE TABLE pilot_progress(incident_id uuid REFERENCES incidents, task_id uuid, actor uuid REFERENCES farmers,
 status text CHECK(status IN ('COMPLETED','INFEASIBLE')), version int, PRIMARY KEY(incident_id,task_id));
CREATE TABLE pilot_prompts(id uuid PRIMARY KEY REFERENCES confirmations, farm_id uuid REFERENCES farms,
 prior jsonb NOT NULL, proposed jsonb NOT NULL);
CREATE FUNCTION bind_pilot_prompt() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 INSERT INTO pilot_prompts SELECT NEW.id,f.farm_id,f.resources,f.resources || NEW.change
 FROM farm_resources f JOIN incidents i ON i.farm_id=f.farm_id
 WHERE i.id=NEW.incident_id AND f.version=NEW.resource_version;
 IF NOT FOUND THEN RAISE EXCEPTION 'Stale pilot approval'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER pilot_prompt AFTER INSERT ON confirmations FOR EACH ROW EXECUTE FUNCTION bind_pilot_prompt();

-- Revoking a passage or switching releases hides any affected active work immediately.
-- Never rewrite the original plan JSON or ledger.
CREATE FUNCTION retire_pilot_work() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
 SET search_path=pg_catalog,public,pg_temp AS $$
BEGIN
 WITH retired AS (
  UPDATE protection_plans p SET status='SUPERSEDED'
  WHERE p.status='ACTIVE' AND EXISTS (
   SELECT FROM jsonb_array_elements(p.data->'tasks') t
   CROSS JOIN jsonb_array_elements(t->'references') r
   WHERE t->>'status'='PENDING' AND
     (r->'grounding'->>'release' IS DISTINCT FROM (SELECT release FROM rag_eval.active)
      OR EXISTS(SELECT FROM rag_eval.revocations WHERE hash=r->'grounding'->>'passage')))
  RETURNING incident_id
 )
 UPDATE followups SET state='CANCELLED' WHERE state='PENDING' AND incident_id IN (SELECT incident_id FROM retired);
 RETURN NULL;
END $$;
CREATE TRIGGER retire_revoked AFTER INSERT ON rag_eval.revocations FOR EACH STATEMENT EXECUTE FUNCTION retire_pilot_work();
CREATE TRIGGER retire_switched AFTER INSERT OR UPDATE ON rag_eval.active FOR EACH STATEMENT EXECUTE FUNCTION retire_pilot_work();
ALTER TABLE followups ADD COLUMN pilot_version int;
CREATE TABLE pilot_revision(version text PRIMARY KEY);
INSERT INTO pilot_revision VALUES('pilot-1');
