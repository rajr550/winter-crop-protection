# FarmSaathi: lean deployment plan (personal AWS, ap-south-1)

## Deployed (2026-12-20, commit 543423a + pgserver path fix + front-door settings in local.py)

```
Browser ──HTTPS──> API Gateway HTTP API (nua4vmzjp7, $default route, adds X-Origin-Verify)
                     └─HTTP─> EC2 :4174  python frontend/local.py --preview   (systemd, password check in app)
```

| Resource | ID |
| --- | --- |
| Public URL | **https://nua4vmzjp7.execute-api.ap-south-1.amazonaws.com** (user `demo`; password in `~/.ssh/farmsaathi-demo-login.txt`) |
| API Gateway | HTTP API `nua4vmzjp7`, `$default` stage, throttled to 20 req/s (burst 50) |
| EC2 | `i-04a5dce1ece87adef` (t3.small, standard CPU credits, Ubuntu 24.04) |
| Elastic IP | 52.66.38.196 · `eipalloc-0fc473235bf07a465` |
| Security group | `sg-0060b83f060f5d47f`: 22 from 103.21.124.79/32; 4174 open (the app refuses requests without the API Gateway secret header) |
| Key pair | `farmsaathi-key` → `~/.ssh/farmsaathi-key.pem` |
| Server | app in `/opt/farmsaathi`, systemd `farmsaathi.service`, settings in `/etc/farmsaathi.env` (root-only) |
| Origin secret | `~/.ssh/farmsaathi-origin-secret.txt` (also in the API Gateway integration and the env file) |

App settings (all optional; unset = original loopback-only behaviour): `FARMSAATHI_PUBLIC_ORIGIN`,
`FARMSAATHI_ORIGIN_SECRET`, `FARMSAATHI_BIND`, `FARMSAATHI_BASIC_AUTH`.

### Monitoring (CloudWatch) and management (Systems Manager)

| Resource | What it does |
| --- | --- |
| IAM role / instance profile `farmsaathi-ec2` | `CloudWatchAgentServerPolicy` + `AmazonSSMManagedInstanceCore` on the instance |
| CloudWatch agent | ships `/var/log/farmsaathi/app.log` → log group `/farmsaathi/app` (14 days) and syslog → `/farmsaathi/syslog` (7 days); custom metrics `FarmSaathi/mem_used_percent`, `disk_used_percent` |
| API Gateway access logs | JSON per request → `/farmsaathi/apigateway` (14 days) |
| Metric filter `app-errors` | counts `Traceback` lines in the app log → `FarmSaathi/AppErrors` |
| Alarm `farmsaathi-ec2-auto-recover` | system status check fails 2 min → EC2 **recover** action |
| Alarm `farmsaathi-ec2-auto-reboot` | instance status check fails 3 min → EC2 **reboot** action |
| Alarm `farmsaathi-api-5xx` | ≥5 API 5xx in 5 min (dashboard only, no notification) |
| Dashboard `FarmSaathi` | requests, errors, latency, CPU, memory/disk, app errors, alarms, recent requests, app log |
| Systems Manager | instance is managed (`Online`), so Session Manager works without SSH |

Approximate extra cost: under $3/month (custom metrics, a little log ingestion; the dashboard is within the free 3 dashboards).

### Local models (no Bedrock needed)

The account is on the AWS **Free plan**, so Bedrock is not authorised. The pinned local models run on the
same EC2 instance instead, at no extra AWS cost:

| Piece | Where |
| --- | --- |
| Qwen2.5 1.5B Instruct Q4_K_M (`qwen.gguf`) | served by `farmsaathi-llm.service` (llama.cpp b13494 `llama-server`, 127.0.0.1:8081, loaded once) |
| MiniLM (`minilm.onnx`, `tokenizer.json`) | in-process (onnxruntime) for the advisor's evidence embeddings |
| Files | `/opt/farmsaathi/.phase2-models/` (sha256-pinned in `local_models.py`; Linux llama.cpp binary added) |
| App | `local.py --preview --models`, `FARMSAATHI_LLAMA_URL=http://127.0.0.1:8081` in `/etc/farmsaathi.env` |
| Memory | 2 GB swap (`/swapfile`, swappiness 10) as headroom on the 2 GB t3.small |
| Scenario date | `FARMSAATHI_SCENARIO_DATE=today` in `/etc/farmsaathi.env`: the simulated evening (18:00 IST) is the day of the last restart, so the frost warning is for that night |
| Database | embedded PostgreSQL + pgvector (`pgserver`), a fresh throwaway database per run (restart = demo farm reset); `farmsaathi.service.d/cleanup.conf` removes old `central system/tmp*` folders on start |

Chat answers flow: exact command parser → quick keyword fast path for common questions (weather, plan,
frost risk, resources; ~0.3 s) → Qwen classification for anything else (~2–3 s, cached per message) →
safe "please clarify" fallback if the model is slow or down. Questions that match none of these get six hand-written general answers (en/hi/mr), a short labelled Qwen answer (English only), or the help menu. The advisor now selects evidence with
MiniLM + Qwen instead of the test selector. If latency or memory becomes a problem, resize to
t3.medium (4 GB, about +$16/month).

### CI (GitHub Actions)

`.github/workflows/ci.yml` runs on every push and on pull requests to `main`: the worker and advisor
unittest suite (108 tests), the Central pytest suite against embedded PostgreSQL (40 tests), and the
frontend bundle build. Deploying is still manual (see "Day 2").

Bedrock (Nova Micro) was tested on 2026-12-20: every model returns `Operation not allowed` / `NOT_AUTHORIZED`
because of the same new-account restriction as CloudFront. Add Bedrock to the support case.

Caddy was removed. CloudFront was blocked because the account needs verification (support case
pending). Once verified, CloudFront can sit in front of the same EC2 port with the same secret header.

```powershell
ssh -i $HOME\.ssh\farmsaathi-key.pem ubuntu@52.66.38.196
```

If your home IP changes, update the SSH rule in the security group.

Teardown additions: `aws apigatewayv2 delete-api --api-id nua4vmzjp7`; delete the three alarms, the
`FarmSaathi` dashboard, the `/farmsaathi/*` log groups, and the `farmsaathi-ec2` instance profile and role.

Budget `farmsaathi-monthly`: $30/month on usage before credits (credits excluded, so alerts reflect real usage), emailing
at 50%, 80% and 100% of actual spend and at 100% of forecast.

Budget alerts go to shivchunilalpatil@gmail.com (changed 2026-12-20).

## What we are deploying

The only part of this repo that runs end to end today is **`frontend/local.py --preview`**.
It runs as one Python process and contains:

- the PWA (static files plus `farm.bundle.js`)
- Central (FastAPI) running in-process
- the conversation worker (`agent/`)
- the advisor (`agentic-intelligence/`)
- an embedded PostgreSQL with pgvector (`pgserver`)

The repo's `infra/*.yaml` stack (ECS Fargate, two ALBs, NAT, RDS, CloudFront) is **skipped**. It
costs about $145+/month. It also needs a production Central image and an authenticated gateway,
and neither exists yet (`infra/HOSTING.md` says so itself). The SQS/Bedrock trials, the
`phase*` / `verify_*` scripts and the Fargate advisor guide are skipped too.

Known limits of what we deploy (it is a demo, not a product):

- **One shared farmer.** Everyone who opens the URL sees and changes the same farm. There is no sign-in.
- **State resets** whenever the process restarts.
- **Synthetic data only.** The Jaipur fixture, a fictional task catalogue, and no reviewed agronomy rules.
- **Chat uses the command parser.** The local Qwen model is skipped: the repo hard-codes the Windows
  `llama-completion.exe`. Bedrock Nova Micro can be added later (see "Optional").

## Architecture

```
Browser ──HTTPS──> Caddy (:443, Let's Encrypt, basic auth)
                     └─> 127.0.0.1:4174  python frontend/local.py --preview   (systemd)
EC2 t3.small · Ubuntu 24.04 · 20 GB gp3 · Elastic IP · ap-south-1
```

- `local.py` only accepts `Host: 127.0.0.1:4174` and `Origin: http://127.0.0.1:4174`. Caddy
  rewrites both headers, so **no code changes** are needed.
- Hostname: `<elastic-ip-with-dashes>.sslip.io` gives a free HTTPS certificate without buying a domain.
  A real domain can replace it later.
- Basic auth keeps strangers out of the single shared session.
- Access: SSH from your IP only (security group: 22 from your /32, plus 80/443 open).

## Cost (ap-south-1, on demand: check current prices in the console)

| Item | ≈ USD / month |
| --- | ---: |
| EC2 t3.small (2 vCPU, 2 GB), 24×7 | ~16.5 |
| EBS gp3 20 GB | ~1.9 |
| Public IPv4 / Elastic IP | ~3.7 |
| Data transfer (light demo traffic) | <1 |
| **Total** | **~22–23** |

$100 covers roughly 4 months running 24×7. If you **stop** the instance between demos, you only
pay for EBS and the IP (~$5.6/month). Check in Billing → Credits which services your credits
apply to; some credit types exclude certain services.

Guard rails: an AWS Budget of **$30/month**, with email alerts at 50%, 80% and 100% actual spend.
Budgets only send alerts; they never stop spending.

## Steps

### 0. CLI access (see the setup section below)
Confirm the account ID and region with `aws sts get-caller-identity`.

### 1. Budget alarm
Create a monthly cost budget of $30 with an alert email (`aws budgets create-budget`).

### 2. Network and instance
1. Key pair `farmsaathi-key`. The private key is saved locally under `~/.ssh/` and never committed.
2. Security group `farmsaathi-web`: 22 from your public IP, 80 and 443 from anywhere.
3. Launch a t3.small with the latest Ubuntu 24.04 AMI (SSM public parameter) in the default VPC,
   with 20 GB gp3 and IMDSv2 required.
4. Allocate an Elastic IP and associate it with the instance.

### 3. Build the package locally
1. `npm ci` and `npm run build` in `frontend/design` (produces `farm.bundle.js`; it is not in git).
2. `git archive HEAD`, plus the built bundle, into one tarball. No `.venv`, `.local` or secrets.

### 4. Provision the server (over SSH)
1. Install `python3.12-venv`, Caddy and `git`.
2. Create user `farmsaathi`, unpack to `/opt/farmsaathi`, and create the venv:
   `pip install -r requirements-phase2.txt`. pgserver ships a manylinux wheel. pytest and moto are
   in that file because `local.py` imports test fixtures.
3. Smoke test: run `python -X utf8 frontend/local.py --preview` and `curl -H 'Host: 127.0.0.1:4174' localhost:4174/snapshot`.
   **Risk:** the repo has only ever run on Windows. Fix any Linux path issues found here.
4. Add a systemd unit `farmsaathi.service`: runs as `farmsaathi`, `Restart=on-failure`, no `-O` flag
   (the app needs assertions enabled).
5. Caddyfile:
   ```
   <ip-dashes>.sslip.io {
       basic_auth { demo <bcrypt-hash> }
       reverse_proxy 127.0.0.1:4174 {
           header_up Host 127.0.0.1:4174
           header_up Origin http://127.0.0.1:4174
       }
   }
   ```

### 5. Verify
Open `https://<ip-dashes>.sslip.io`, sign in with basic auth, and walk through the
frontend README workflow (pump stopped → confirm → plan v4). Check the installable PWA on a phone.

### 6. Day 2
- Redeploy: rebuild the tarball, copy it, then `systemctl restart farmsaathi`. This resets the demo state.
- Pause: `aws ec2 stop-instances`. Resume: `start-instances` (the Elastic IP keeps the URL).
- Tear down: terminate the instance, release the Elastic IP, delete the key pair, security group and budget.

## AWS CLI setup

AWS CLI v2.44.5 is installed. The `farmsaathi` profile already holds a live **`aws login`**
browser session for the root user of account **979375015124** in ap-south-1.

**Option A (recommended): keep using `aws login`.** Its credentials are short-lived and refresh
through the browser, so no long-lived key sits on disk.
```powershell
aws login --profile farmsaathi --region ap-south-1
$env:AWS_PROFILE = "farmsaathi"
aws sts get-caller-identity
```

**Option B: `aws configure` with access keys, using an IAM user rather than root.** AWS strongly
advises against root access keys: a leaked root key cannot be restricted. Create an IAM user
`farmsaathi-deployer` with AdministratorAccess. Then you create its access key in the console and enter it yourself:
```powershell
aws configure --profile farmsaathi-deploy   # paste the key ID and secret, region ap-south-1, output json
aws sts get-caller-identity --profile farmsaathi-deploy
```
Turn on MFA for the root user in either case.

## Optional later
- **Bedrock chat**: attach an instance role with `bedrock:InvokeModel` on Nova Micro. This needs a
  small code change, because `local.py` strips AWS env vars and disables instance metadata, and the
  hybrid mode expects a named IAM user. Each call costs a fraction of a cent.
- A real domain via Route 53 (~$0.50/month per hosted zone plus the domain fee).
