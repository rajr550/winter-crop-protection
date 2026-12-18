# Member 3 on AWS

The [worker](worker.yaml) already signs HTTPS requests to the advisor. Its Bedrock model handles conversation. This service uses a separate regional Bedrock model to assess which reviewed actions the retrieved evidence supports. Both endpoints keep the [v1 contract](../agentic-intelligence/shared/contracts/advisor-v1.md).

**Default state** — Local mode makes no AWS calls. The operational catalogue has no approved rules. An empty catalogue returns null even with Bedrock enabled. The simulated chat always uses local fixtures. The templates and tests do not provision infrastructure.

## Request and evidence flow

1. Member 1 supplies risk and weather. The advisor checks freshness, location, stage, exclusions, task history and eligibility before cloud retrieval.
2. Only approved rules with pinned evidence hashes participate in Bedrock mode. The query contains the topic, condition signals, temperature range and eligible rule descriptions in English. It omits farm and plot IDs, chat, resource records and credentials.
3. [Titan Text Embeddings V2](https://docs.aws.amazon.com/bedrock/latest/userguide/model-parameters-titan-embed-text.html) generates normalized 1,024-dimensional vectors. [pgvector](https://github.com/pgvector/pgvector) computes exact cosine distance over the approved hash list for this model. The application verifies the text hash again and chooses the closest passage per rule.
4. [Bedrock Converse tool use](https://docs.aws.amazon.com/bedrock/latest/userguide/tool-use-inference-call.html) selects a subset of the supplied rule IDs. The model receives the retrieved passages, eligible actions and optional reviewer-written rationale. It cannot add tasks, edit resource rates, set priorities or write farmer records. Only catalogue translations and deterministic plan text reach the farmer.
5. Empty matches or model abstention return success with null data. A provider failure, corrupt result or invalid selection produces a retryable 503. There is no silent switch to ungrounded advice. More than 12 distinct pinned candidate rules or a query longer than 6,000 characters exceeds this pilot's retrieval budget. Narrow the catalogue if those limits recur. Repeated calls can incur repeated model costs.

## Local verification

Run from the repository root with Python 3.11 and the combined environment from the [README](../README.md).

~~~powershell
.\.venv\Scripts\python.exe -B -X utf8 -m unittest -v
.\.venv\Scripts\python.exe -B -X utf8 -m agent.demo --member3 --lang hi
Push-Location agentic-intelligence
..\.venv\Scripts\python.exe -B -X utf8 -m intelligence.ingestion.index
Pop-Location
~~~

The index command above only counts approved excerpts. The tests use botocore stubs for S3, Titan and Converse, and simulated database calls for the worker workflow. To check the actual SQL independently using Node 22 and an in-memory PostgreSQL runtime, run the following commands.

~~~powershell
npm.cmd install --prefix .venv/pgcheck --ignore-scripts --no-audit --no-fund @electric-sql/pglite@0.6.3 @electric-sql/pglite-pgvector@0.1.3
.\.venv\Scripts\python.exe -B tests/member3/check_pgvector.py
~~~

Use a separate development environment for cfn-lint. Run `cfn-lint -t infra/advisor-storage.yaml infra/advisor.yaml infra/worker.yaml`. These checks do not verify AWS permissions, model availability, Docker builds or live PostgreSQL connections.

## Prepare the data

- Follow the [field review procedure](../agentic-intelligence/intelligence/knowledge_base/REVIEW.md). For each approved rule include up to eight SHA-256 strings in `evidence_sha256`. Each hash binds the exact bytes of a reviewed UTF-8 passage of 1–2,400 characters, including its line endings. Each passage should stand alone and establish locality and scope. Optional `evidence_reason` contains reviewer-approved en, hi and mr strings of up to 160 characters each.
- Store originals separately under `originals/` when licensing permits. A reviewer extracts and checks passages. The indexer deliberately does not accept arbitrary PDFs or unreviewed uploads. Only the `reviewed/` prefix is accessible to its task role. Do not put farmer data in either prefix.
- Use a database with pgvector available. Apply [schema.sql](../agentic-intelligence/intelligence/retrieval/schema.sql) as the database owner. Provide two separate login roles. For example, if the team created m3_reader and m3_indexer, grant them the following privileges in the selected database.

~~~sql
GRANT USAGE ON SCHEMA public TO m3_reader, m3_indexer;
GRANT SELECT ON public.m3_excerpts TO m3_reader;
GRANT SELECT, INSERT, UPDATE ON public.m3_excerpts TO m3_indexer;
~~~

Use PostgreSQL hostnames matching the server certificate. Both roles use verify-full TLS. The container downloads the [commercial RDS trust bundle](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/UsingWithRDS.SSL.html) at build time. Outside the image set PGSSLROOTCERT or provide sslrootcert in each DSN. Apply the migration once and keep schema privileges separate from the service.

## Deployment order

The following operations create billable AWS resources. Use the team's approved account, region, network and deployment process. The storage resources are retained when the stack is deleted. An internal load balancer can incur charges even with zero running tasks.

1. Deploy [advisor-storage.yaml](advisor-storage.yaml). Note BucketName and RepositoryUri. Upload the reviewed text under its hash. For PowerShell, set $BucketName and $Passage to the approved bucket and local text file.

~~~powershell
$hash = (Get-FileHash -LiteralPath $Passage -Algorithm SHA256).Hash.ToLowerInvariant()
aws s3 cp $Passage "s3://$BucketName/reviewed/$hash.txt"
~~~

2. Add the same digest to the reviewed rule in rules.json, validate the catalogue and bake it into a new image. Use a unique immutable tag and the **agentic-intelligence** build context. Set $RepositoryUri and $Region to the storage output and selected AWS region.

~~~powershell
$registry = $RepositoryUri.Split('/')[0]
$tag = git rev-parse --short=12 HEAD
$image = "${RepositoryUri}:$tag"
aws ecr get-login-password --region $Region | docker login --username AWS --password-stdin $registry
docker build --platform linux/amd64 --tag $image ./agentic-intelligence
docker push $image
~~~

3. Use the existing worker stack's WorkerSecurityGroup output. Provide two private subnets in different availability zones, the database security group, private Route 53 hosted zone, a hostname in that zone and a matching trusted ACM certificate. Ensure DNS and access to ECR, CloudWatch Logs, S3, Secrets Manager and regional Bedrock Runtime through endpoints or NAT. The template adds PostgreSQL ingress on 5432 from the advisor task group. Worker-to-ALB traffic uses HTTPS. TLS terminates at the internal ALB and the restricted target hop uses HTTP on port 8080.
4. In Secrets Manager provision an API JSON secret with ADVISOR_DATABASE_URL for m3_reader and ADVISOR_SIGNING_KEY matching the worker's dedicated advisor key. Use a separate indexer JSON secret containing only ADVISOR_INDEX_DSN for m3_indexer. The worker retains its own central credentials. The template uses [ECS secret injection](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/secrets-envvar-secrets-manager.html) with separate execution roles. A customer-managed key needs a scoped KMS grant. Redeploy tasks after rotating secrets.
5. Deploy [advisor.yaml](advisor.yaml) with CAPABILITY_IAM, the image, bucket, secret ARNs and network parameters above. Select a regional foundation model that supports named tool choice, temperature 0 and Converse. Confirm regional access to both this model and Titan V2. The IAM policies scope access to regional model ARNs. Cross-region profiles need a separate IAM review. Leave AdvisorCount at zero initially.
6. Run the IndexTaskArn once on ClusterName with Fargate, the same private subnets, TaskSecurityGroup and public IP disabled. Its command is `python -m intelligence.ingestion.index --apply`. It verifies S3 version IDs and checksums and embeds the approved passages before committing the batch. Re-indexing repeats paid embedding calls. Verify exit code zero and the expected count in the indexer log stream. Rebuild and redeploy for catalogue changes. Removing a digest from the active rules immediately excludes it after rollout, even if the database retains the old row.
7. Increase AdvisorCount to one for staging. Check the target group's /healthz endpoint and the advisor log stream. Health only checks the HTTP process. Set the worker stack's AdvisorUrl to the advisor output and include its matching signing key. Use an isolated staging farm with current hourly weather and approved data to test guidance, preview, confirmation and publication. The existing demo and simulation probes deliberately never exercise live catalogue entries.
8. Watch the CloudWatch target 5xx alarm and advisor_evidence_unavailable logs. Configure alarm notifications using the team's channel. To disconnect, clear AdvisorUrl on the worker before scaling down the service. Roll back by restoring the previous immutable image and catalogue. The existing monitoring and alert path remains independent of the advisor.
