# Private pilot handoff for Shiv

The shared handoff at fb39048 contains two different application paths.

- The integrated PWA starts in frontend/local.py. It runs Central, two workers, PostgreSQL, the simulation advisor and a local router. The optional team connection uses an existing encrypted FIFO pair in Mumbai. This consumes messages and must have a single operator. The offline smoke test uses an emulated queue.
- The packaged PWA uses frontend/pilot_api.py with S3 sample sessions in Northern Virginia. It can display research sources, fetch Jaipur weather and confirm inventory edits. It does not run Central, the worker, Bedrock, monitoring or the approval-gated agricultural planner. There is no approved field intervention in rules.json. Do not rely on it for real farmers.
- The private browser bridge in private_pilot.py serves packaged assets on 127.0.0.1, never at a public URL. It sends only snapshot and action requests via authenticated Lambda Invoke. A new one-use browser link establishes a local session. The S3 session token stays in process memory. Local access ends after 15 minutes or 60 requests, whichever comes first. A session expiration does not remove S3 objects. Confirm retention and cleanup with the owner.

## First permission only

Ask the original account owner to provision the individual FarmSaathi-Shiv console user with MFA, AWS SignInLocalDevelopmentAccess and the [plan read policy](iam-templates/TeamPlanRead.json). No access keys, group write permissions, account upgrades, public URLs, deployment roles, or S3 object access are needed. Ask for the account and pilot locator in FarmSaathi-team.json over a private channel. Store it only at the root of your Windows user profile. The two string fields are account (12 digits) and pilot (32 lowercase hex characters). Never commit it.

In PowerShell from the integration worktree with the project environment active, run

~~~powershell
aws login --profile farm-team --region ap-south-1
python team_check.py
~~~

The default check reads only the signed identity and Free plan. The project refuses missing, mismatched, paid or expired status and requires over an hour left. The check is a point-in-time safeguard. It cannot cap costs across an account. Do not switch plans, enroll in Organizations, or use services that require upgrades. Ask the owner to review the current bill and active resources independently.

## Later stages, only after the prior step passes

1. Ask for the separately scoped [metadata policy](iam-templates/TeamExistingRead.json) rendered by the owner with the actual account and queue identifiers. Run `python team_check.py --existing`. It reads queue configuration, one stack and one function. No messages or S3 objects are read. Configuration responses can contain sensitive values and should stay local.
2. Stop if the function is missing. Have the owner verify the existing boundary, execution role, state bucket, stack, IAM principals and service eligibility. Deployment requires separate authorization. The historical broad deployment and network policies are unnecessary for read checks. Do not create a second stack or a function URL.
3. For an authorized private Lambda trial only, the owner must restrict InvokeFunction to the approved team, review same-account grants and attach [single-function invoke](iam-templates/TeamInvokeOnly.json) only to the designated operator. The bridge refuses an unexpected code hash, a function URL or a resource policy. It requires the exact .localdeps/farm-api.zip used for deployment, not an independently rebuilt archive. Run `python private_pilot.py --allow-private-invoke` only after approval. This is temporary team access, not farmer authentication. No Lambda invocation is needed for offline tests.
4. End the session with `aws logout --profile farm-team`. Remove temporary grants. No automated cleanup operation should delete shared queues or other team data.

## Offline verification

Use the shared Phase 2 dependencies plus awscrt for CLI browser profiles. Build assets using npm ci and npm run build in frontend/design, install the Linux dependencies described in TEAM-AWS.md and run infra/package_pilot.py from the repository root. The build archive and credentials are excluded from version control. Run python -m pytest tests, python frontend/local.py --smoke, and python frontend/check_hybrid.py. Check the central system tests in their own directory. The private bridge tests use a fake Lambda client and a local ephemeral port.

The older TEAM-AWS.md documents the owner's historical spending target. This worktree assumes zero personal spend. Use this staged access procedure instead of broad deployment permissions.
