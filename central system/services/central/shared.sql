-- One writer for sequence numbers. The S1 archive is retained for comparison.
LOCK TABLE conversations, messages, m2_threads, m2_messages IN ACCESS EXCLUSIVE MODE;
DO $$ BEGIN
 IF EXISTS (SELECT FROM m2_threads) THEN
    RAISE EXCEPTION 'Use an isolated worker database for cutover';
 END IF;
END $$;
ALTER TABLE messages RENAME TO phase1_archive;
CREATE FUNCTION reserve_shared() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 INSERT INTO m2_threads(conversation, farmer, farm, incident)
 SELECT NEW.id, NEW.farmer_id, f.id, NEW.incident_id FROM farms f
 WHERE f.farmer_id=NEW.farmer_id AND f.id=CASE WHEN NEW.incident_id IS NULL THEN NEW.farm_id
 ELSE (SELECT farm_id FROM incidents WHERE id=NEW.incident_id) END;
 IF NOT FOUND THEN RAISE EXCEPTION 'Invalid thread owner'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER reserve_thread AFTER INSERT ON conversations FOR EACH ROW EXECUTE FUNCTION reserve_shared();
INSERT INTO m2_threads
 SELECT t.id,t.farmer_id,coalesce(i.farm_id,t.farm_id),t.incident_id,t.next_seq-1
 FROM conversations t LEFT JOIN incidents i ON i.id=t.incident_id;
DO $$ BEGIN
 IF EXISTS (SELECT FROM m2_threads t LEFT JOIN farms f ON f.id=t.farm::uuid
   WHERE f.farmer_id IS DISTINCT FROM t.farmer::uuid)
 THEN RAISE EXCEPTION 'History ownership mismatch'; END IF;
END $$;
INSERT INTO m2_messages
 SELECT conversation_id,seq,id,kind,(payload || jsonb_build_object('seq',seq))::text
 FROM phase1_archive ORDER BY conversation_id,seq;
CREATE VIEW messages AS
 SELECT m.id::uuid id,t.farmer::uuid farmer_id,m.conversation::uuid conversation_id,
 m.seq,m.kind,CASE WHEN m.kind IN ('USER_MESSAGE','CONFIRMATION_RESPONSE')
 THEN m.body::jsonb-'seq' ELSE m.body::jsonb END payload
 FROM m2_messages m JOIN m2_threads t USING(conversation);
DO $$ BEGIN
 IF EXISTS (SELECT id,farmer_id,conversation_id,seq,kind,payload FROM phase1_archive EXCEPT SELECT * FROM messages)
 OR EXISTS (SELECT FROM m2_threads t LEFT JOIN m2_messages m USING(conversation)
 GROUP BY t.conversation,t.last_seq HAVING count(m.seq)<>t.last_seq OR coalesce(max(m.seq),0)<>t.last_seq
 OR coalesce(min(m.seq),1)<>1) THEN RAISE EXCEPTION 'History mismatch'; END IF;
END $$;

-- Only a stored resolution event may produce one final message after closure.
CREATE TABLE terminal_reply (conversation text PRIMARY KEY REFERENCES m2_threads);
CREATE FUNCTION check_shared() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
 SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE b jsonb := NEW.body::jsonb; t m2_threads; state text;
BEGIN
 SELECT * INTO STRICT t FROM m2_threads WHERE conversation=NEW.conversation;
 SELECT status INTO STRICT state FROM incidents WHERE id=t.incident::uuid FOR SHARE;
 IF NEW.seq<>t.last_seq OR (b->>'seq')::bigint IS DISTINCT FROM NEW.seq
 OR b->>'message_id' IS DISTINCT FROM NEW.id OR b->>'type' IS DISTINCT FROM NEW.kind
 OR b->>'conversation_id' IS DISTINCT FROM NEW.conversation THEN RAISE EXCEPTION 'Invalid frame'; END IF;
 IF state<>'OPEN' THEN
   IF NEW.kind<>'AGENT_MESSAGE' OR b->>'plan_id' IS NOT NULL OR NOT EXISTS (
    SELECT FROM outbox_events WHERE destination='SQS' AND event_id::text=current_setting('pilot.event',true)
    AND body->>'event_type'='FROST_RESOLVED' AND body->>'conversation_id'=t.conversation
   ) THEN RAISE EXCEPTION 'Closed thread'; END IF;
   INSERT INTO terminal_reply VALUES(t.conversation);
 END IF;
 IF NEW.kind='CONFIRMATION_REQUEST' THEN
   INSERT INTO confirmations(id,farmer_id,incident_id,conversation_id,resource_version,change,expires_at)
   SELECT (b->>'confirmation_id')::uuid,t.farmer::uuid,t.incident::uuid,t.conversation::uuid,
      version,b->'change',(b->>'expires_at')::timestamptz FROM farm_resources
   WHERE farm_id=t.farm::uuid AND version=(b->>'resource_version')::int
   AND (b->>'expires_at')::timestamptz>
    coalesce(nullif(current_setting('pilot.scenario',true),'')::timestamptz,now()) FOR SHARE;
   IF NOT FOUND THEN RAISE EXCEPTION 'Stale confirmation'; END IF;
 END IF;
 -- Compatibility projection for reminder readers, never an allocator.
 UPDATE conversations SET next_seq=NEW.seq+1 WHERE id=t.conversation::uuid AND next_seq=NEW.seq;
 IF NOT FOUND THEN RAISE EXCEPTION 'Sequence mismatch'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER shared_frame AFTER INSERT ON m2_messages FOR EACH ROW EXECUTE FUNCTION check_shared();

-- Workers may append a reply only for a real event in its original thread.
-- The login cannot update the sequence or insert a farmer turn directly.
CREATE FUNCTION append_worker(eid text, tid text, frame jsonb, scenario timestamptz)
 RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE n bigint;
BEGIN
 IF frame->>'type' NOT IN ('AGENT_MESSAGE','CONFIRMATION_REQUEST') OR NOT EXISTS (
   SELECT FROM outbox_events o JOIN m2_threads t ON t.conversation=tid
   WHERE o.event_id::text=eid AND o.destination='SQS' AND o.farmer_id::text=t.farmer
    AND o.body->>'conversation_id'=t.conversation AND o.body->>'incident_id'=t.incident
    AND o.body->>'farm_id'=t.farm AND NOT EXISTS (SELECT FROM m2_receipts WHERE event=eid)
 ) THEN RAISE EXCEPTION 'Wrong worker event'; END IF;
 PERFORM set_config('pilot.event',eid,true);
 PERFORM set_config('pilot.scenario',coalesce(scenario::text,''),true);
 UPDATE m2_threads SET last_seq=last_seq+1 WHERE conversation=tid RETURNING last_seq INTO STRICT n;
 INSERT INTO m2_messages VALUES(tid,n,frame->>'message_id',frame->>'type',
    (frame || jsonb_build_object('seq',n))::text);
 RETURN n;
END $$;
REVOKE ALL ON FUNCTION append_worker(text,text,jsonb,timestamptz) FROM PUBLIC;
CREATE TABLE shared_revision (version text PRIMARY KEY);
INSERT INTO shared_revision VALUES ('phase1-001');
