# FarmSaathi AWS deployment review

After extracting the ZIP, run `python infra/publish_web.py` for offline asset validation.
Only after billing approval, backend authentication, two-user isolation tests and web stack
deployment, install boto3 and supply `--publish --profile ROLE_PROFILE --account ACCOUNT_ID --region REGION --stack WEB_STACK`.
This uploads only the nine web files and requests cache invalidation. Anonymous GET /snapshot
and POST /action must return HTTP 401 with Cache-Control no-store. This smoke check cannot
verify authenticated access. Retain the prior ZIP for rollback and test sign-in after invalidation.

**Decision — hold provisioning.** These templates describe a hosted pilot. The package contains the static site, infrastructure and cost assumptions. It excludes credentials, database files, model weights and the disposable test server. The Central production image and authenticated browser adapter are missing. Do not deploy the local server.

## Planning cost

USD on demand in us-east-1 (N. Virginia), 730 hours, Linux x86, one environment. This is a region assumption for comparison. The existing laptop trial profile uses Mumbai. Reprice for Mumbai if data location, latency or service availability favours India.

| Component | Assumption | USD per month |
| --- | --- | ---: |
| [Fargate](https://aws.amazon.com/fargate/pricing/) | Central and advisor each 0.5 vCPU and 1 GB, two workers each 0.25 vCPU and 0.5 GB | 54.06 |
| [Load balancing](https://aws.amazon.com/elasticloadbalancing/pricing/) | Public Central and private advisor, two ALBs at $0.0225/hour before LCU usage | 32.85 |
| [NAT gateway](https://aws.amazon.com/vpc/pricing/) | One at $0.045/hour before data | 32.85 |
| [Public IPv4](https://aws.amazon.com/vpc/pricing/) | Three addresses at $0.005/hour | 10.95 |
| [RDS PostgreSQL](https://aws.amazon.com/rds/postgresql/pricing/) | [Single-AZ db.t4g.micro](https://cloud-credits.org/prices/rds/db-t4g-micro) at $0.016/hour plus assumed 20 GB gp3 at $0.115/GB-month | 13.98 |
| Estimated base | About $4.76 per 24 hours while provisioned | **144.69** |
| Illustrative allowance | Replace with measured usage and applicable regional prices | 20.00 |
| Planning figure | Excludes tax, domain registration, existing resources and credits | **164.69** |

The allowance is a placeholder, not a quote or maximum. Include ALB capacity, NAT bytes, cross-zone traffic, DNS, certificates if applicable, secrets, ECR, S3, CloudFront, SQS, monitoring, backups, database CPU credits, indexing jobs and [Bedrock](https://aws.amazon.com/bedrock/pricing/) model input, output and embeddings. Measure token counts per conversation including tool calls. Validate the current plan, service restrictions and credit eligibility in Billing. Never assume credits cover every item. Recheck current rates in [AWS Pricing Calculator](https://calculator.aws/). Scaling tasks to zero leaves network, database and other charges.

From the repository root, rebuild the browser bundle with npm ci and npm run build in frontend/design. Run `python infra/prepare_hosting.py` to package locally. For a short test use `python infra/prepare_hosting.py --hours 4 --allowance 5`. The result assumes immediate teardown and prorates storage. Some fees and retained data may persist.

## Before any paid change

1. Agree on region, account, DNS, maximum run window, spend approval, operator and cleanup time. Use a scoped, non-root principal. Check the free plan's available services. Do not upgrade billing automatically. Set budget alerts and a teardown reminder. Alerts do not stop charges.
2. Build and test a production Central container on port 8080 with /health/ready, HTTPS-aware routing, asynchronous monitoring, queue outbox and authenticated WebSocket gateway. Supply CENTRAL_CONFIG as a Secrets Manager JSON value with separate DB credentials, token verification, worker signing and VAPID configuration. No production process may import Phase 4, use a frozen clock or expose a test token issuer.
3. The PWA requires GET /snapshot and POST /action. Implement these in the authenticated gateway using frontend/local.py as a payload reference only. Replace the single global identity with verified user sessions, ownership checks, per-account history, persisted approvals and idempotent receipts. Enforce CSRF checks and authorize every direct ALB request. Reject unauthenticated internal requests, disable development endpoints and restrict the origin. Handle long-running replies asynchronously. Never cache account responses. The current app lacks sign-in, production subscription registration and background push handling.
4. Verify shared database migrations, pgvector, certificate verification, least-privilege grants, production worker compatibility with Phase 4 publication, signed internal calls, reviewed crop rules, real weather and notification opt-in. Local Qwen inference does not automatically become Bedrock inference.
5. Confirm regional Bedrock model access, ACM certificates for the gateway and advisor names, a public Route 53 zone and an associated private zone for the advisor. Use a trusted certificate for each. Verify all container digests and scan results. This design has a single NAT, a single database instance and one Central task. It is a pilot without high availability.

## Deployment prerequisites

Create the customer-managed FarmSaathiTaskBoundary policy at the root IAM path before creating any task roles. The Central, worker and advisor stacks require it. Use a dedicated project account, the farmsaathi- stack prefix, us-east-1 and farmsaathi/ application secrets. This is separate from the Mumbai trial. DNS writes require separate authorization for the chosen records in the public and private zones.

## Staged deployment after approval

Run `python infra/check_release.py` with PyYAML installed to check nested parameters offline.
Use the parent release.yaml OR individual stacks, never both for one environment.
Only after approval, use `aws cloudformation package --template-file infra/release.yaml --s3-bucket APPROVED_PRIVATE_BUCKET --output-template-file packaged.yaml` with the deployment profile and region. Packaging uploads templates. Review a CloudFormation change set with CAPABILITY_IAM before each stage.

1. Stage storage creates billable networking, RDS, the operations SNS topic, evidence storage and ECR repositories. Subscribe and confirm an operator to OperationsTopic for alarms. No farmer messages go to this topic. Verify the cost of alarms and notifications separately.
2. Build images from the repo, push to the matching repositories, and supply sha256: digests. Prepare secrets and migrations separately. Use the RDS endpoint with sslmode=verify-full and no conflicting connection options. Stage services creates the queue and service infrastructure. Keep counts at zero until readiness checks. Provide WorkerSecretArn, CentralSecretArn, CertificateArn, HostedZoneId and ApiHost. The default worker uses commands without Bedrock permission. Leave AdvisorDigest empty until Bedrock, evidence and advisor secrets are ready. Setting AdvisorDigest enables advisor infrastructure and connects workers to that endpoint. Set ModelProvider to bedrock separately for free-form routing.
3. Follow the startup order below, skipping the advisor when disabled. Stage web adds CloudFront and S3. Pass WebStack to publish_web.py. Preserve all earlier parameter values on updates. Moving backwards or clearing AdvisorDigest can delete stacks. Review the change set first.

## Individual stack dependencies

- **foundation.yaml** creates two public and two private subnets, NAT, private RDS, security group and Central and worker ECR repositories. This starts charges. **advisor-storage.yaml** creates private evidence storage and advisor ECR. Never use the administrator database secret for application tasks.
- Set up separate app secrets, apply migrations from inside the VPC, and publish pinned images. Configure a common region and stable HTTPS hostnames. See [worker](README.md) and [advisor](ADVISOR.md) for exact parameters and IAM boundaries.
- **worker.yaml** uses foundation Vpc and PrivateSubnets, queue ownership create for a new deployment, zero workers and the planned CentralUrl and AdvisorUrl. Record QueueArn, QueueUrl and WorkerSecurityGroup. Do not change queue ownership in place.
- **central.yaml** uses those three outputs, foundation network and database security group outputs, CentralSecretArn, CertificateArn, HostedZoneId, ApiHost and the approved Central image. Count defaults to zero. **advisor.yaml** uses the same private subnets, worker and database groups, private DNS and its separate API and index secrets. Set AdvisorCount to zero first. The two load balancers cost money even at zero tasks.
- Index approved evidence once. Start one advisor, then one Central task, verify readiness, then allow two workers. **web.yaml** uses ApiHost without https://. Upload only the contents of web/ to SiteBucket. Use short cache lifetimes for HTML, service worker and manifest. Invalidate changed paths. Register the resulting HTTPS origin with the identity provider and Central. Verify WebSocket upgrade, private S3 denial and no caching on authenticated responses.
- Check the alert-to-plan journey using synthetic data, account isolation, retries, decline and expiry, task ledger, dead-letter alarms, worker restart and actual phone notification delivery. Record the deployed commit and costs. Stop on a failed gate.

## Cleanup

Disable new actions and scheduled work. Drain the queue and preserve receipts before scaling down. Review any data retention obligations. Empty only approved disposable buckets and image repositories. Retire web, advisor, Central and worker stacks before their dependencies. Review the retained advisor storage, database snapshots, DNS, secrets, ECR, logs and orphaned IP addresses. Remove the foundation last. Confirm deletion events and recheck billing after usage reports arrive. Never delete shared infrastructure or a queue with pending farmer work.
