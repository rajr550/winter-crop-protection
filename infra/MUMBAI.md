# FarmSaathi private Mumbai pilot

Branch `deployment/aws-mumbai` builds on the team's handoff. All application
resources in [mumbai.yaml](mumbai.yaml) target `ap-south-1`. The account-level
Free Tier check still uses the US East control endpoint. No other AWS region,
existing queue, previous deployment role or pre-made bucket is required to build.

## Scope

The sample Lambda handles Jaipur weather, S3 session state, inventory confirmation
and the research-source display. The [local integrated application](../TEAM-START.md)
still runs Central, the workers and the planner separately. No real farmer data,
approved field interventions, Qwen, Bedrock, RDS or continuously running monitor
is included in the Lambda ZIP.

## Build and test without AWS

From this worktree on Windows x64 with Node, uv and Python 3.12 installed, run

~~~powershell
uv venv --python 3.12 .venv-pwa
$py = ".\.venv-pwa\Scripts\python.exe"
uv pip install --python $py -r requirements-mumbai.txt
.\Build-Mumbai.ps1 -Python $py
uvx cfn-lint@1.64.0 -r ap-south-1 -t infra/mumbai.yaml
& $py -B -m pytest tests -q
& $py -B -X utf8 frontend/local.py --smoke
& $py -B -X utf8 frontend/check_hybrid.py
~~~

The build downloads pinned packages, compiles the frontend and writes
`.localdeps/farm-api.zip`. The ZIP contains Linux x86-64 Python 3.12 dependencies,
the selected application modules, static assets and research metadata. It relies
on the Lambda runtime's AWS SDK. The local preview validates package structure,
not execution inside the Lambda runtime. Preserve the exact ZIP with its release ID
and corresponding Git commit in private storage.

~~~powershell
& $py -B mumbai_release.py foundation
& $py -B mumbai_release.py release
& $py -B mumbai_release.py rollback --previous "<earlier-64-character-release-ID>"
~~~

Replace the angle-bracket placeholder before running rollback. These commands
without the submission flag make no AWS requests. A rollback preview only validates
ID syntax. The actual submission verifies the stored ZIP checksum.

## Live operations are outside Phase 1

The deployment owner must separately authorize access, confirm free coverage and
review IAM grants. Stay offline when either billing protection or access is
uncertain. No paid plan upgrade, public URL, public bucket or always-on server.
The Free plan check is a point-in-time safeguard, not an account spending cap.
The template uses a new private bucket with a generated name and a generated IAM
execution role. Its policy and permissions boundary only permit session reads and
writes under sessions/. Logs are not enabled by this role. The bucket is retained
on deletion or replacement. Session objects are eligible for expiration after two
days. Release objects are retained for rollback and require lifecycle review.

1. Use the existing individual `farm-team` CLI login with MFA. Set
   `$env:CROP_AWS_ACCOUNT_ID = Read-Host "Expected shared account number"`.
   The [environment example](team.env.example) contains no actual identifiers.
   Keep tenant-specific files outside Git. No old SQS locator is necessary.
2. The signed-in operator needs the [plan-read grant](iam-templates/TeamPlanRead.json).
   Run `python team_check.py` once authorized. The first stack creation needs an
   owner-approved CloudFormation deployment path that can manage the named stack,
   private bucket, generated role, scoped permissions boundary and Lambda resources.
   The read-only policies here do not provide that authority.
3. Only in a separately authorized live phase, appending `--submit-change-set`
   to foundation sends a CREATE change set to the Mumbai stack `farmsaathi-mumbai`.
   The script never executes a change set. Review and execute separately under the
   owner's permissions. Foundation creates the session bucket, policy and role only.
4. After stack completion, release submission uploads an immutable ZIP under
   releases/ with a SHA-256 checksum and prepares an UPDATE change set. Inspect the
   changes before execution. If the same ZIP already exists after an interrupted
   upload, use the rollback mode with its verified ID to stage that stored artifact.
   Never submit foundation as an update. No stack deletion is needed.
5. Verify the version and alias using `python team_check.py --mumbai` with the
   [Mumbai read grant](iam-templates/TeamExistingRead.json). Replace ACCOUNT_ID in
   policy templates privately. Only after reviewing same-account principals, permit
   approved team members to invoke the [pilot alias](iam-templates/TeamInvokeOnly.json).
   The bridge uses direct IAM-authenticated invocation and loopback browser access.
   It checks local and deployed code hashes before invocation. It is not a public
   website or multi-farmer authentication service.
6. To revert code, stage rollback with the prior release ID, inspect the update,
   then separately authorize execution. Restore the matching local ZIP and rerun
   checks. Rollback does not revert stored session data or infrastructure changes.
   End access with `aws logout --profile farm-team`.

Historical scripts, policies and stack templates for the Virginia account setup
are preserved for reference. Do not use the old deployment, network or web grants
for this pilot. The new read and invoke templates serve the two distinct stages
and do not grant general IAM administration.
