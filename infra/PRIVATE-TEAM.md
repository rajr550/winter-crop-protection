# Private pilot handoff for Shiv

The shared handoff at fb39048 contains two different application paths.

- The integrated PWA starts in frontend/local.py. It runs Central, two workers, PostgreSQL, the simulation advisor and a local router. The optional team connection uses an existing encrypted FIFO pair in Mumbai. This consumes messages and must have a single operator. The offline smoke test uses an emulated queue.
- The packaged PWA uses frontend/pilot_api.py with S3 sample sessions in Mumbai. It can display research sources, fetch Jaipur weather and confirm inventory edits. It does not run Central, the worker, Bedrock, monitoring or the approval-gated agricultural planner. There is no approved field intervention in rules.json. Do not rely on it for real farmers.
- The private browser bridge in private_pilot.py serves packaged assets on 127.0.0.1, never at a public URL. It sends only snapshot and action requests via authenticated Lambda Invoke. A new one-use browser link establishes a local session. The S3 session token stays in process memory. Local access ends after 15 minutes or 60 requests, whichever comes first. A session expiration does not remove S3 objects. Confirm retention and cleanup with the owner.

## First permission only

Ask the original account owner to provision the individual FarmSaathi-Shiv console user with MFA, AWS SignInLocalDevelopmentAccess and the [plan read policy](iam-templates/TeamPlanRead.json). No access keys, group write permissions, account upgrades, public URLs, deployment roles, or S3 object access are needed. Only for legacy shared SQS tests, ask for the account and pilot locator in FarmSaathi-team.json over a private channel. Store it only at the root of your Windows user profile. The two string fields are account (12 digits) and pilot (32 lowercase hex characters). Never commit it.

The first identity and plan check can run before the queue locator arrives.
In PowerShell set `$env:CROP_AWS_ACCOUNT_ID = Read-Host "Expected shared account number"`
using the owner's sign-in URL if the locator is missing. This does not enable resource
checks. From the integration worktree with the project environment active, run

~~~powershell
aws login --profile farm-team --region ap-south-1
python team_check.py
~~~

The default check reads only the signed identity and Free plan. The project refuses missing, mismatched, paid or expired status and requires over an hour left. The check is a point-in-time safeguard. It cannot cap costs across an account. Do not switch plans, enroll in Organizations, or use services that require upgrades. Ask the owner to review the current bill and active resources independently.

## Mumbai deployment

Follow [the Mumbai setup and rollback guide](MUMBAI.md). The private
pilot uses the farm-team profile and a separate stack. No pre-existing
queue pair or deployment role is required to build the package.
The --existing flag only checks legacy queues. Use --mumbai for deployed
function verification. The account plan API uses its own control endpoint.
