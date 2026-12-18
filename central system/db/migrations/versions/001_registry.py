"""Initial pilot schema. JSONB retains wire snapshots alongside relational keys."""

from alembic import op

revision = "001"
down_revision = None


def upgrade():
    op.execute("""
CREATE TABLE farmers(id uuid PRIMARY KEY,issuer text NOT NULL,subject text NOT NULL,profile jsonb,queue_seq bigint DEFAULT 0,UNIQUE(issuer,subject));
CREATE TABLE weather_locations(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),provider text NOT NULL,area_key text NOT NULL,point jsonb,next_check_at timestamptz DEFAULT now(),lease_until timestamptz,lease_token uuid,UNIQUE(provider,area_key));
CREATE INDEX due_locations ON weather_locations(next_check_at);
CREATE TABLE farms(id uuid PRIMARY KEY,farmer_id uuid NOT NULL REFERENCES farmers,location_id uuid NOT NULL REFERENCES weather_locations,location jsonb NOT NULL,total_area_acres numeric NOT NULL CHECK(total_area_acres>0),monitoring boolean NOT NULL DEFAULT false);
CREATE INDEX owner_farms ON farms(farmer_id,id);
CREATE INDEX area_farms ON farms(location_id);
CREATE TABLE plots(id uuid PRIMARY KEY,farm_id uuid NOT NULL REFERENCES farms,ordinal int,area_acres numeric NOT NULL CHECK(area_acres>0),boundary jsonb,soil_type text,UNIQUE(farm_id,ordinal));
CREATE TABLE crop_cycles(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),plot_id uuid NOT NULL REFERENCES plots,crop text NOT NULL,variety text,sowing_date date,growth_stage text,active boolean DEFAULT true);
CREATE UNIQUE INDEX active_crop ON crop_cycles(plot_id) WHERE active;
CREATE TABLE farm_resources(farm_id uuid PRIMARY KEY REFERENCES farms,version int DEFAULT 1 CHECK(version>0),resources jsonb NOT NULL);
CREATE TABLE weather_forecasts(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),location_id uuid REFERENCES weather_locations,source text,issued_at timestamptz,fetched_at timestamptz DEFAULT now(),valid_until timestamptz,data jsonb NOT NULL);
CREATE TABLE risk_assessments(id uuid PRIMARY KEY,farm_id uuid REFERENCES farms,forecast_id uuid REFERENCES weather_forecasts,rule_version text,data jsonb NOT NULL);
CREATE TABLE incidents(id uuid PRIMARY KEY,farm_id uuid REFERENCES farms,hazard text,assessment_id uuid REFERENCES risk_assessments,status text,revision int CHECK(revision>0),opened_at timestamptz DEFAULT now(),closed_at timestamptz,reason text);
CREATE UNIQUE INDEX open_hazard ON incidents(farm_id,hazard) WHERE status='OPEN';
CREATE TABLE conversations(id uuid PRIMARY KEY,farmer_id uuid REFERENCES farmers,incident_id uuid UNIQUE REFERENCES incidents,next_seq bigint NOT NULL DEFAULT 1);
CREATE TABLE messages(id uuid,farmer_id uuid REFERENCES farmers,conversation_id uuid REFERENCES conversations,seq bigint NOT NULL,kind text,payload jsonb NOT NULL,created_at timestamptz DEFAULT now(),PRIMARY KEY(farmer_id,id),UNIQUE(conversation_id,seq));
CREATE TABLE agent_memory(id uuid PRIMARY KEY,conversation_id uuid REFERENCES conversations,data jsonb);
CREATE TABLE tool_executions(id uuid PRIMARY KEY,conversation_id uuid REFERENCES conversations,data jsonb);
CREATE TABLE knowledge_documents(id uuid PRIMARY KEY,data jsonb);
CREATE TABLE protection_plans(plan_id uuid,incident_id uuid REFERENCES incidents,version int CHECK(version>0),resource_version int,assessment_id uuid REFERENCES risk_assessments,status text,data jsonb,PRIMARY KEY(plan_id,version),UNIQUE(incident_id,version));
CREATE TABLE plan_tasks(plan_id uuid,version int,task_id uuid,plot_id uuid REFERENCES plots,status text,data jsonb,PRIMARY KEY(plan_id,version,task_id),FOREIGN KEY(plan_id,version) REFERENCES protection_plans);
CREATE TABLE notifications(id uuid PRIMARY KEY,farmer_id uuid REFERENCES farmers,incident_id uuid REFERENCES incidents,revision int,language text,title text,body text,created_at timestamptz DEFAULT now(),acknowledged_at timestamptz,UNIQUE(incident_id,revision));
CREATE TABLE push_subscriptions(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),farmer_id uuid REFERENCES farmers,endpoint text UNIQUE,keys jsonb,enabled boolean DEFAULT true);
CREATE TABLE websocket_connections(id uuid PRIMARY KEY,farmer_id uuid REFERENCES farmers,instance uuid,expiry timestamptz);
CREATE TABLE outbox_events(delivery_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),event_id uuid NOT NULL,destination text,target text,farmer_id uuid REFERENCES farmers,sequence bigint,body jsonb NOT NULL,state text DEFAULT 'PENDING',attempt int DEFAULT 0,available_at timestamptz DEFAULT now(),lease_until timestamptz,UNIQUE(event_id,destination,target),UNIQUE(farmer_id,sequence));
CREATE TABLE receipts(caller text,method text,path text,key uuid,digest text,result jsonb,PRIMARY KEY(caller,method,path,key));
CREATE TABLE tickets(hash text PRIMARY KEY,farmer_id uuid REFERENCES farmers,expires_at timestamptz,session_end timestamptz);
""")
